"""Grapheme-cluster assembly: writing text that is not finished arriving.

An extended grapheme cluster can straddle a chunk boundary. `👨` arrives and is
painted; the next chunk opens with ZWJ + `👩`, which means what was painted was
never a complete glyph — it has to be retracted and repainted as one wider one.

So writes here are *speculative*. Each one leaves a `_ClusterTail`: where the
glyph went and what it displaced, to put back. The pending prefix is the mirror
case: a chunk ending in something that only joins *forwards* (Prepend, e.g.
U+0600) is parked rather than painted, because where it lands depends on what
comes next.

Both stand only while nothing else touches the screen. Each write ends with a
`_Moment`, a snapshot of the machine state; the next begins by comparing it with
a fresh one — same page, same row object, same cursor, same modes, same width
policy — and forgets the speculation if anything has moved. A tail's cells must
also still hold exactly what was written before anything is undone, rather than
corrupting the screen.

Clusters longer than `_MAX_CLUSTER_CODEPOINTS` are truncated for display, and the
tail keeps `_OVERFLOW_CONTEXT` code points so later marks still join the same
cluster instead of starting a new one.

The board only pays for any of this when mode 2027 is on: `Blitter` swaps its
`write_text` for this object's `write` on the instance, so the default path never
reaches here.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from wcwidth import iter_graphemes

from .style import Style
from .video import CONTINUATION, Cell, Video

if TYPE_CHECKING:
    from .devices.blitter import Blitter
    from .width import WidthPolicy


_MAX_CLUSTER_CODEPOINTS = 256  # display cap for one cluster
_OVERFLOW_CONTEXT = 32  # code points kept so later marks still join an overflowed cluster
_ASCII_KEYCAP_BASES = frozenset("#*0123456789")  # bases that a keycap sequence can widen


@dataclass(slots=True)
class _Moment:
    """The machine state the speculation depends on: if any of it has changed, the speculation is off."""

    page: Video
    row: list = field(compare=False)  # the cursor's row, held by identity: a scroll replaces it
    cursor: tuple[int, int]
    size: tuple[int, int]
    insert_mode: bool
    auto_wrap: bool
    width_policy: WidthPolicy

    def holds(self, now: _Moment) -> bool:
        """Whether nothing has moved between this moment and `now`."""
        return self == now and self.row is now.row


# What a glyph's write displaced, so that taking the glyph back restores the row:
# (restore_start, restore_cells, insert_restore), as _ClusterTail keeps them.
_Displaced = tuple[int, tuple[Cell, ...], tuple[Cell, ...]]


@dataclass(slots=True)
class _ClusterTail:
    """The last glyph written, at (x, y), and what it takes to repaint it as a longer cluster.

    Built fresh for each glyph and never changed: on the write path a frozen one costs four times as much.
    """

    x: int
    y: int
    text: str  # what is shown: at most _MAX_CLUSTER_CODEPOINTS of the cluster
    width: int
    style: Style
    bounds: tuple[int, int]  # the [left, right) columns the write was confined to
    restore_start: int  # where restore_cells go back
    restore_cells: tuple[Cell, ...]  # the cells an overwrite replaced
    insert_restore: tuple[Cell, ...]  # the cells an insert pushed past the right edge
    overflow: bool  # the cluster is longer than `text`
    context: str  # its last code points, for joining what comes next


class ClusterWriter:
    """Assembles grapheme clusters for a Blitter, holding its own speculation state."""

    def __init__(self, blitter: Blitter) -> None:
        self._blitter = blitter
        self.reset()

    def reset(self) -> None:
        """Forget streaming state without changing already-written cells."""
        self._tail: _ClusterTail | None = None
        self._prefix = ""  # a trailing cluster that joins forwards, not yet painted
        self._finished: _Moment | None = None  # the machine state when the last write ended

    def write(self, text: str, style: Style | None = None) -> None:
        """Write text in `style` (the current one by default), assembling clusters across chunk boundaries."""
        if self._finished is not None and not self._finished.holds(self._moment()):
            self.reset()  # something else has moved since: the last write can no longer be extended
        board = self._blitter.board
        self._write_clustered_text(board.charset.translate(text), style or board.style.current)
        self._finished = self._moment()

    def _moment(self) -> _Moment:
        """The machine state now."""
        blitter = self._blitter
        cursor, modes, page = blitter.board.cursor, blitter.board.modes, blitter.current_page
        return _Moment(
            page,
            page.grid[cursor.y],
            (cursor.x, cursor.y),
            (blitter.width, blitter.height),
            modes.insert_mode,
            modes.auto_wrap,
            blitter.width_policy,
        )

    def _tail_stands(self, tail: _ClusterTail) -> bool:
        """Whether the last glyph's cells still hold exactly what was written."""
        page = self._blitter.current_page
        head = page.get_cell(tail.x, tail.y)
        if head[0] != tail.style or str(head[1]) != tail.text:
            return False
        if tail.width == 2:
            return tail.x + 1 < page.width and page.get_cell(tail.x + 1, tail.y) == (tail.style, CONTINUATION)
        return type(head[1]) is str

    @staticmethod
    def _is_prepend_cluster(text: str) -> bool:
        """Whether a trailing cluster joins a following ordinary base."""
        iterator = iter_graphemes(text + "A")
        return next(iterator, "") == text + "A"

    def _snapshot_glyph_target(self, x: int, y: int, right: int) -> _Displaced:
        """What writing a glyph at (x, y), left of `right`, is about to displace."""
        blitter = self._blitter
        page = blitter.current_page
        row = page.grid[y]
        if blitter.board.modes.insert_mode:
            return x, (), tuple(row[max(x, right - 2) : right])

        start = page.owner_x(x, y)
        end = min(right, x + 2)
        if end < right and row[end][1] == CONTINUATION:
            end += 1
        return start, tuple(row[start:end]), ()

    def _remember_tail(
        self,
        x: int,
        y: int,
        text: str,
        width: int,
        style: Style,
        bounds: tuple[int, int],
        displaced: _Displaced,
        *,
        overflow: bool,
        context: str,
    ) -> None:
        """Record the glyph just written as the tail a following chunk may extend."""
        self._tail = _ClusterTail(x, y, text, width, style, bounds, *displaced, overflow, context)
        self._blitter.last_printed_char = text

    def _write_ascii_cluster_run(self, run: str, style: Style) -> None:
        """Write single-character ASCII clusters, keeping the last as a tail that may yet grow."""
        blitter = self._blitter
        board = blitter.board
        cursor = board.cursor
        if board.modes.insert_mode:
            remaining = run[:-1]
            while remaining:
                bounds = cursor.prepare_for_text_write()
                space = bounds[1] - cursor.x
                chunk, remaining = remaining[:space], remaining[space:]
                blitter.current_page.insert(cursor.x, cursor.y, chunk, style, right=bounds[1])
                cursor.advance_after_text_write(len(chunk), bounds)
            self._write_cluster_glyph(run[-1], 1, style, overflow=False, context=run[-1])
            return

        remaining = run
        while remaining:
            bounds = cursor.prepare_for_text_write()
            space = bounds[1] - cursor.x
            chunk, remaining = remaining[:space], remaining[space:]
            start_x, y = cursor.x, cursor.y
            if not remaining:  # the chunk holding the run's last character
                x = start_x + len(chunk) - 1
                if run[-1] in _ASCII_KEYCAP_BASES:
                    restore_start, restore_cells, _ = self._snapshot_glyph_target(x, y, bounds[1])
                else:
                    restore_start, restore_cells = x, ()
                # If this run's prefix overwrites the head of a wide glyph whose
                # continuation is the candidate cell, record the post-prefix
                # state rather than resurrecting that old glyph on relocation.
                if restore_start < x:
                    adjusted = list(restore_cells)
                    for column in range(restore_start, x):
                        offset = column - start_x
                        if 0 <= offset < len(chunk) - 1:
                            adjusted[column - restore_start] = (style, chunk[offset])
                    adjusted[x - restore_start] = (style, " ")
                    restore_cells = tuple(adjusted)
            blitter.current_page.set(start_x, y, chunk, style)
            cursor.advance_after_text_write(len(chunk), bounds)

        displaced = restore_start, restore_cells, ()
        self._remember_tail(x, y, run[-1], 1, style, bounds, displaced, overflow=False, context=run[-1])

    def _write_cluster_glyph(self, text: str, width: int, style: Style, *, overflow: bool, context: str) -> None:
        """Write one glyph at the cursor, wrapping (or pinning to the margin) when it does not fit."""
        blitter = self._blitter
        board = blitter.board
        if width == 0 or width > blitter.width:
            return  # a zero-width cluster is not a glyph, and one wider than the screen cannot be shown
        cursor = board.cursor
        bounds = cursor.prepare_for_text_write()
        if width > bounds[1] - cursor.x:
            if board.modes.auto_wrap:
                cursor.x = bounds[1]
                cursor.mark_pending_wrap(bounds)
                bounds = cursor.prepare_for_text_write()
            else:
                cursor.x = bounds[1] - width
        x, y = cursor.x, cursor.y
        displaced = self._snapshot_glyph_target(x, y, bounds[1])
        blitter.current_page.write_glyph(x, y, text, width, style, insert=board.modes.insert_mode, right=bounds[1])
        cursor.advance_after_text_write(width, bounds)
        self._remember_tail(x, y, text, width, style, bounds, displaced, overflow=overflow, context=context)

    def _extend_tail(self, tail: _ClusterTail, joined: str) -> None:
        """Take back the last glyph and repaint it as `joined`, the longer cluster it turned out to start."""
        shown = tail.text if tail.overflow else joined[:_MAX_CLUSTER_CODEPOINTS]
        overflow = tail.overflow or len(joined) > _MAX_CLUSTER_CODEPOINTS
        context = joined[-_OVERFLOW_CONTEXT:]
        blitter = self._blitter
        new_width = blitter.width_policy.grapheme_width(shown)
        if new_width == 0:
            # Untestable today: every cluster-extending character measures 0 and
            # every base measures >=1, so a joined cluster cannot measure <=0.
            # Kept because grapheme_width's contract includes 0 and its tables
            # are Unicode-version data — a wcwidth upgrade may create the case,
            # and acting on width 0 here would corrupt the row.
            return
        page, cursor, modes = blitter.current_page, blitter.board.cursor, blitter.board.modes
        right = tail.bounds[1]
        page.remove_glyph(
            tail.x,
            tail.y,
            tail.width,
            tail.style,
            inserted=modes.insert_mode,
            right=right,
            restore_start=tail.restore_start,
            restore_cells=tail.restore_cells,
            insert_restore=tail.insert_restore,
        )
        cursor.y = tail.y
        if tail.x + new_width > right:
            # It no longer fits: wrap it to the next line, or under DECAWM reset pin it to the margin.
            if modes.auto_wrap:
                cursor.x = right
                cursor.mark_pending_wrap(tail.bounds)
            else:
                cursor.x = right - new_width
            self._write_cluster_glyph(shown, new_width, tail.style, overflow=overflow, context=context)
            return

        page.write_glyph(tail.x, tail.y, shown, new_width, tail.style, insert=modes.insert_mode, right=right)
        if modes.auto_wrap:
            cursor.x = tail.x + new_width
            if cursor.x == right:
                cursor.mark_pending_wrap(tail.bounds)
            else:
                cursor.cancel_pending_wrap()
        else:
            cursor.x = min(right - 1, tail.x + new_width)
        self._tail = replace(tail, text=shown, width=new_width, overflow=overflow, context=context)
        blitter.last_printed_char = shown

    def _attach_to_tail(self, text: str) -> str:
        """Join the start of `text` to the last glyph's cluster, if it extends it; return the rest."""
        tail = self._tail
        if tail is None or not self._tail_stands(tail):
            self._tail = None
            return text

        base = tail.context if tail.overflow else tail.text
        joined = next(iter_graphemes(base + text), "")
        if not joined.startswith(base) or len(joined) == len(base):
            return text
        self._extend_tail(tail, joined)
        return text[len(joined) - len(base) :]

    def _write_new_clusters(self, text: str, style: Style) -> None:
        """Write text that starts a new cluster: ASCII in runs, other clusters glyph by glyph.

        A cluster past the display cap shows its first code points. A trailing cluster that
        joins forwards is held back for the next chunk.
        """
        width_policy = self._blitter.width_policy
        clusters = list(iter_graphemes(text))
        held = clusters.pop() if self._is_prepend_cluster(clusters[-1]) else None
        run: list[str] = []
        for cluster in clusters:
            if len(cluster) == 1 and cluster.isascii():
                run.append(cluster)
                continue
            if run:
                self._write_ascii_cluster_run("".join(run), style)
                run = []
            if width_policy.grapheme_width(cluster):  # a zero-width cluster is not a glyph
                shown = cluster[:_MAX_CLUSTER_CODEPOINTS]
                self._write_cluster_glyph(
                    shown,
                    width_policy.grapheme_width(shown),
                    style,
                    overflow=len(cluster) > _MAX_CLUSTER_CODEPOINTS,
                    context=cluster[-_OVERFLOW_CONTEXT:],
                )
        if run:
            self._write_ascii_cluster_run("".join(run), style)
        if held is not None:
            self._prefix = held[-_MAX_CLUSTER_CODEPOINTS:]

    def _write_clustered_text(self, text: str, style: Style) -> None:
        if not text:
            return

        prefix, self._prefix = self._prefix, ""
        if not prefix and text.isascii():
            # ASCII always starts a new cluster (the only forward-joining case,
            # Prepend, is held separately), so avoid invoking the segmenter.
            self._write_ascii_cluster_run(text, style)
            return

        if prefix:
            text = prefix + text
        else:
            text = self._attach_to_tail(text)
            if not text:
                return

        if text.isascii():
            self._write_ascii_cluster_run(text, style)
        else:
            self._write_new_clusters(text, style)
