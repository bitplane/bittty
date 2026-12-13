"""The blitter: writes video memory. Screen and editing operation handlers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from wcwidth import iter_graphemes

from .. import constants
from ..text.clusters import ClusterWriter
from ..graphics.image import SizedText
from ..operations import Operation, param
from ..marks import Mark
from ..options import (
    DEC_CHARACTER_EDITING,
    DEC_CONFIDENCE_TEST,
    DEC_LINE_EDITING,
    DEC_SECURE_RESET,
    DEC_STATUS_LINE,
    FRESH_LINE,
    KITTY_SCROLLBACK,
    KITTY_TEXT_SIZING,
    LINUX_CONTROLS,
    SCREEN_CONTROLS,
    SD_CARET,
    URXVT_CONTROLS,
    VT100_CONFIDENCE_TEST,
    XTERM_EXTRAS,
)
from ..present import MarkPlaced, RowsScrolledOff, ScrollbackCleared, StatusLineChanged
from ..style import Style, parse_sgr_sequence
from ..video import PLAIN, Line, Video
from ..text.width import DEFAULT_WIDTH_POLICY, WidthPolicy
from .base import Device
from .modes import tell_mouse_capture

_REVERSE_ATTRS = {1: "bold", 4: "underline", 5: "blink", 7: "reverse"}
_CLEARED_ATTRS = {attribute: False for attribute in _REVERSE_ATTRS.values()}  # what DECCARA's 0 takes away
_STATUS_LINE_KINDS = ("none", "indicator", "host-writable")  # DECSSDT 0-2
_VERTICAL = ("top", "bottom", "centre")  # OSC 66's v
_HORIZONTAL = ("left", "right", "centre")  # and h

if TYPE_CHECKING:
    from .board import Board


@dataclass
class Surface:
    """What the cursor writes on: a page, the rows of it in play, and its margins.

    The main display and the one-row status line are each a surface; DECSASD swaps
    the whole of one for the other. The blitter holds the active one's values as plain
    attributes — they are read on every printed run — so a surface is what is set aside.
    """

    page: Video
    rows: int
    scroll_top: int
    scroll_bottom: int
    left_margin: int
    right_margin: int

    @classmethod
    def whole(cls, page: Video, width: int, rows: int) -> Surface:
        """A surface whose margins take in the whole page."""
        return cls(page, rows, 0, rows - 1, 0, width - 1)

    @classmethod
    def of(cls, blitter: Blitter) -> Surface:
        """The surface the blitter is writing on."""
        b = blitter
        return cls(b.current_page, b.rows, b.scroll_top, b.scroll_bottom, b.left_margin, b.right_margin)

    def apply(self, blitter: Blitter) -> None:
        """Make this the surface the blitter writes on."""
        b = blitter
        b.current_page, b.rows, b.scroll_top, b.scroll_bottom, b.left_margin, b.right_margin = (
            self.page, self.rows, self.scroll_top, self.scroll_bottom, self.left_margin, self.right_margin
        )  # fmt: skip


class Blitter(Device):
    """Owns the video pages and applies screen/editing operations.

    `rows` is the active surface's: the page's lines, or the status line's one.
    """

    def __init__(self, board: Board, width: int, height: int, width_policy: WidthPolicy | None = None) -> None:
        self.board = board
        self.width = width  # the page size: the board reports it as its own
        self.height = height
        # How wide a character is: the constructor's policy, else the chrome's detected
        # ambiguous width, else narrow; mode 8840 overrides it until a hard reset.
        self._width_policy_explicit = width_policy is not None
        self._width_policy_baseline = width_policy or DEFAULT_WIDTH_POLICY
        self._width_policy_overridden = False
        self.width_policy = self._width_policy_baseline
        # Page memory: the primary screen is one of these pages. `page` has the cursor and
        # `shown_page` is on display; they part only while DECPCCM is reset.
        self.pages = [Video(width, height, self.width_policy)]
        self.page = self.shown_page = 0
        self._fit_page_memory()
        self.alt_page = Video(width, height, self.width_policy)
        Surface.whole(self.primary_page, width, height).apply(self)
        self.in_alt_screen = False
        self.attr_change_extent = "stream"  # DECSACE: "stream" (power-on) or "rectangle"
        self.last_printed_char = ""  # REP before any printing repeats nothing
        self._clusters = ClusterWriter(self)
        self.grapheme_clustering = False
        self.right_to_left = False  # DECRLM
        self._rtl_wrap_at: tuple[int, int] | None = None  # where a right-to-left line was filled
        # The status line (DECSSDT/DECSASD) is a one-row display of its own: while it is
        # active, writes go to status_page and the main surface and its cursor wait in _main.
        self.status_type = board.model.status_line_type
        self.status_page = Video(width, 1, self.width_policy)
        self.status_active = False
        self._main: tuple[Surface, tuple[int, int, bool]] | None = None
        self._status_x = 0
        self.fresh_lines = FRESH_LINE in board.model.provides
        self.handlers = {
            "MARK": lambda op: self.mark(*op.args),
            "VSCODE_MARK": lambda op: self.mark(*op.args),
            "DECSLRM": self.apply_left_right_margins,
            "DECSCPP": lambda op: self.board.set_page_columns(op.args[0]),
            "ED": lambda op: self.erase_in_display(op.args[0]),
            "EL": lambda op: self.erase_in_line(op.args[0]),
            "DECSED": lambda op: self.erase_in_display(op.args[0], selective=True),
            "DECSEL": lambda op: self.erase_in_line(op.args[0], selective=True),
            "DECFRA": lambda op: self.fill_rectangle(op.args[0]),
            "DECERA": lambda op: self.erase_rectangle(op.args[0]),
            "DECSERA": lambda op: self.selective_erase_rectangle(op.args[0]),
            "DECCRA": lambda op: self.copy_rectangle(op.args[0]),
            "DECCARA": lambda op: self.change_attributes_rectangle(op.args[0]),
            "DECRARA": lambda op: self.reverse_attributes_rectangle(op.args[0]),
            "DECSACE": lambda op: self.set_attr_change_extent(op.args[0]),
            "SU": lambda op: self.scroll(op.args[0]),
            "SD": lambda op: self.scroll(-op.args[0]),
            "SL": lambda op: self.pan(op.args[0]),
            "SR": lambda op: self.pan(-op.args[0]),
            "DECIC": lambda op: self.shift_columns(op.args[0]),
            "DECDC": lambda op: self.shift_columns(-op.args[0]),
            "REP": lambda op: self.repeat_last_character(op.args[0]),
            "DECSTBM": lambda op: self.set_top_and_bottom_margins(*op.args),
            "RIS": lambda op: self.board.reset(hard=True),
            "DECSTR": lambda op: self.board.reset(hard=False),
            "DECALN": lambda op: self.alignment_test(),
            "DECDHL_TOP": lambda op: self.set_line_attribute(constants.LINE_DOUBLE_TOP),
            "DECDHL_BOTTOM": lambda op: self.set_line_attribute(constants.LINE_DOUBLE_BOTTOM),
            "DECDWL": lambda op: self.set_line_attribute(constants.LINE_DOUBLE_WIDTH),
            "DECSWL": lambda op: self.set_line_attribute(constants.LINE_SINGLE),
        }
        if VT100_CONFIDENCE_TEST in board.model.provides:
            self.handlers["DECTST"] = self.vt100_confidence_test
        if DEC_CONFIDENCE_TEST in board.model.provides:
            self.handlers["DECTST"] = self.confidence_test
        if DEC_SECURE_RESET in board.model.provides:
            self.handlers["DECSR"] = self.secure_reset
        if DEC_LINE_EDITING in board.model.provides:
            self.handlers["IL"] = lambda op: self.insert_lines(op.args[0])
            self.handlers["DL"] = lambda op: self.delete_lines(op.args[0])
            self.handlers["DCH"] = lambda op: self.delete_characters(op.args[0])
        if LINUX_CONTROLS in board.model.provides:
            self.handlers["DECALN"] = lambda op: self.fill_with_e(self.board.style.background())
            self.handlers["IL"] = lambda op: self.linux_scroll_lines(-op.args[0])
            self.handlers["DL"] = lambda op: self.linux_scroll_lines(op.args[0])
        if DEC_CHARACTER_EDITING in board.model.provides:
            self.handlers["ICH"] = lambda op: self.insert_characters(op.args[0], self.board.style.ink)
            self.handlers["ECH"] = lambda op: self.erase_characters(op.args[0])
        if board.model.page_memory:
            self.handlers.update(
                {
                    "NP": lambda op: self.move_to_page(self.page + op.args[0], home=True),
                    "PP": lambda op: self.move_to_page(self.page - op.args[0], home=True),
                    "PPA": lambda op: self.move_to_page(op.args[0] - 1),
                    "PPR": lambda op: self.move_to_page(self.page + op.args[0]),
                    "PPB": lambda op: self.move_to_page(self.page - op.args[0]),
                }
            )
        if SD_CARET in board.model.provides:
            self.handlers["SD_MISPRINT"] = lambda op: self.scroll(-op.args[0])
        if SCREEN_CONTROLS in board.model.provides:
            self.handlers["ED"] = lambda op: self.clear_screen(op.args[0] if op.args[0] <= 2 else 0)
            self.handlers["EL"] = lambda op: self.clear_line(op.args[0] % 3)
        if URXVT_CONTROLS in board.model.provides:
            self.handlers["EL"] = self.urxvt_clear_line
        if XTERM_EXTRAS in board.model.provides:
            self.handlers["HP_MEMORY_LOCK"] = lambda op: self.lock_memory(self.board.cursor.y)
            self.handlers["HP_MEMORY_UNLOCK"] = lambda op: self.lock_memory(0)
        if KITTY_TEXT_SIZING in board.model.provides:
            self.handlers["OSC_TEXT_SIZE"] = lambda op: self.size_text(*op.args)
        if KITTY_SCROLLBACK in board.model.provides:
            self.handlers["ED"] = (
                lambda op: self.erase_into_scrollback() if op.args[0] == 22 else self.erase_in_display(op.args[0])
            )
        if DEC_STATUS_LINE in board.model.provides:
            self.handlers["DECSSDT"] = lambda op: self.select_status_type(op.args[0])
            self.handlers["DECSASD"] = lambda op: self.select_active_display(op.args[0] == 1)

    # --- page memory --- #

    @property
    def primary_page(self) -> Video:
        """The primary screen: the page of page memory the cursor is on."""
        return self.pages[self.page]

    @property
    def videos(self) -> tuple[Video, ...]:
        """Every full-screen page: page memory and the alternate screen."""
        return (*self.pages, self.alt_page)

    def redraw(self) -> None:
        """Have every page drawn again, the status line's too: what their cells stand for changed."""
        for page in (*self.videos, self.status_page):
            page.redraw()

    @property
    def main_page(self) -> Video:
        """The page the main display shows, even while writes go to the status line."""
        return self.alt_page if self.in_alt_screen else self.pages[self.shown_page]

    @property
    def page_number(self) -> int:
        """The one-based page the cursor is on, as reports give it; the alternate screen is page 1."""
        return 1 if self.in_alt_screen else self.page + 1

    @property
    def cursor_on_display(self) -> bool:
        """Whether the cursor is on the displayed page, rather than the status line or another page."""
        return not self.status_active and self.current_page is self.main_page

    def _fit_page_memory(self) -> None:
        """Hold as many pages as the model's memory has at this page size, keeping those that fit."""
        board = self.board
        count = board.model.pages_for(self.height)
        del self.pages[count:]
        self.pages += [Video(self.width, self.height, self.width_policy) for _ in range(count - len(self.pages))]
        self.page = min(self.page, count - 1)
        self.shown_page = min(self.shown_page, count - 1)

    def page_at(self, number: int | None) -> Video:
        """A page of memory by its one-based number (default and minimum 1, clamped to the last).

        On the alternate screen or the status line the page named is the one being written.
        """
        if self.in_alt_screen or self.status_active:
            return self.current_page
        return self.pages[min(max(number or 1, 1), len(self.pages)) - 1]

    def move_to_page(self, index: int, *, home: bool = False) -> None:
        """NP/PP (home) and PPA/PPR/PPB (same row and column): the cursor to another page.

        The index is clamped to page memory; with one page, or off the primary screen, nothing moves.
        """
        if len(self.pages) == 1 or self.in_alt_screen or self.status_active:
            return
        self.reset_grapheme_state()
        self.page = min(max(index, 0), len(self.pages) - 1)
        self.current_page = self.primary_page
        if self.board.modes.page_cursor_coupling:
            self.shown_page = self.page
        if home:
            self.board.cursor.move_to(0, 0)
        else:
            self.board.cursor.cancel_pending_wrap()

    def couple_display(self) -> None:
        """DECPCCM set: the display shows the cursor's page."""
        self.shown_page = self.page

    # --- status line --- #

    def select_status_type(self, kind: int) -> None:
        """DECSSDT — none (0), indicator (1) or host-writable (2); a new host-writable line is empty."""
        if kind not in (0, 1, 2) or kind == self.status_type:
            return
        if kind != 2:
            self.select_active_display(False)
        else:
            self.status_page.clear_line(0, constants.ERASE_ALL)
        self.status_type = kind
        self.board.present(StatusLineChanged(_STATUS_LINE_KINDS[kind]))

    def select_active_display(self, status: bool) -> None:
        """DECSASD — send data to the host-writable status line, or back to the main display.

        The status line is a one-row display: only column positions operate there.
        """
        status = status and self.status_type == 2
        if status == self.status_active:
            return
        cursor = self.board.cursor
        self.reset_grapheme_state()
        here = (cursor.display_x, cursor.y, cursor.wrap_pending)
        if status:
            self._main = (Surface.of(self), here)
            Surface.whole(self.status_page, self.width, 1).apply(self)
            x, y, wrap = self._status_x, 0, False
        else:
            self._status_x = here[0]
            surface, (x, y, wrap) = self._main
            surface.apply(self)
        self.status_active = status
        cursor.set_position(x, y)
        if wrap:
            cursor.arm_pending_wrap()

    def set_line_attribute(self, attribute: str) -> None:
        """DECDHL/DECDWL/DECSWL — set the cursor line's width/height attribute."""
        if self.board.modes.left_right_margin_mode:
            return
        self.current_page.set_line_attribute(self.board.cursor.y, attribute)

    def write_text(self, text: str, style: Style | None = None) -> None:
        """Write printable text at the cursor in `style` (the current one by default), accounting for terminal columns.

        ASCII runs keep the bulk slice path. Non-ASCII code points are measured
        by the board's width policy and width-2 characters are written
        atomically.
        """
        board = self.board
        style = style or board.style.ink
        translated_text = board.charset.translate(text)
        cursor = board.cursor
        width = self.width
        bands = self.current_page.bands

        def write_ascii_run(run: str) -> None:
            remaining = run
            while remaining:
                bounds, space = self.run_bounds()
                chunk, remaining = remaining[:space], remaining[space:]
                if board.modes.insert_mode:
                    self.current_page.insert(cursor.x, cursor.y, chunk, style, right=bounds[1])
                else:
                    self.current_page.set(cursor.x, cursor.y, chunk, style)
                cursor.advance_after_text_write(len(chunk), bounds)

        if translated_text.isascii():
            write_ascii_run(translated_text)
        else:
            start = 0
            for index, char in enumerate(translated_text):
                if char.isascii():
                    continue
                if start < index:
                    write_ascii_run(translated_text[start:index])

                char_width = self.width_policy.width(char)
                if char_width > width:
                    start = index + 1
                    continue

                bounds = cursor.prepare_for_text_write()  # fit(), inline on this hot path
                if char_width > bounds[1] - cursor.x:
                    if board.modes.auto_wrap:
                        cursor.x = bounds[1]
                        cursor.mark_pending_wrap(bounds)
                        bounds = cursor.prepare_for_text_write()
                    else:
                        cursor.x = bounds[1] - char_width
                if bands[cursor.y]:
                    bounds = self._past_tall_text(bounds, char_width)[0]
                if board.modes.insert_mode:
                    self.current_page.insert(cursor.x, cursor.y, char, style, right=bounds[1])
                else:
                    self.current_page.set(cursor.x, cursor.y, char, style)
                cursor.advance_after_text_write(char_width, bounds)
                start = index + 1

            if start < len(translated_text):
                write_ascii_run(translated_text[start:])

        if translated_text:
            self.last_printed_char = translated_text[-1]

    def fit(self, width: int, past_tall_text: bool = True) -> tuple[int, int]:
        """Put the cursor where a glyph `width` columns wide goes, and return the write bounds: on the
        next line (under autowrap) or against the margin when it does not fit, then past the lower
        rows of sized text (unless not)."""
        cursor = self.board.cursor
        bounds = cursor.prepare_for_text_write()
        if width > bounds[1] - cursor.x:
            if self.board.modes.auto_wrap:
                cursor.x = bounds[1]
                cursor.mark_pending_wrap(bounds)
                bounds = cursor.prepare_for_text_write()
            else:
                cursor.x = bounds[1] - width
        if past_tall_text and self.current_page.bands[cursor.y]:
            bounds = self._past_tall_text(bounds, width)[0]
        return bounds

    def run_bounds(self) -> tuple[tuple[int, int], int]:
        """Where a run of one-column characters goes from the cursor: the bounds it is written in,
        and the columns free from the cursor."""
        bounds = self.board.cursor.prepare_for_text_write()
        if self.current_page.bands[self.board.cursor.y]:
            return self._past_tall_text(bounds, 1)
        return bounds, bounds[1] - self.board.cursor.x

    def _past_tall_text(self, bounds: tuple[int, int], width: int) -> tuple[tuple[int, int], int]:
        """kitty's rule for text that would go over the lower rows of sized text: it goes past them,
        to the next line when they leave no room (or, without autowrap, against the margin, taking
        them away). Returns the bounds and the columns free from the cursor."""
        cursor, page = self.board.cursor, self.current_page
        while True:
            spans = page.tall_rows(cursor.y)
            x = cursor.x
            for start, end in spans:
                if start < x + width and x < end:
                    x = end
            if x + width <= bounds[1]:
                cursor.x = x
                return bounds, min(next((start for start, _ in spans if start >= x), bounds[1]), bounds[1]) - x
            row = page.grid[cursor.y]
            if self.board.modes.auto_wrap:
                cursor.x = bounds[1]
                cursor.mark_pending_wrap(bounds)
                bounds = cursor.prepare_for_text_write()
                if page.grid[cursor.y] is not row:  # a new line; else the last, below the margins
                    continue
            cursor.x = bounds[1] - width
            return bounds, width

    def size_text(self, fields: tuple[tuple[str, int], ...], text: str) -> None:
        """kitty's text sizing (OSC 66): text in a block of cells `s` x `w` scaled cells wide and `s`
        high, in a font `s` times the cells' (n/d of it, aligned by v and h). With no `w`, each
        grapheme cluster takes a block of its own, as wide as the cluster. Values past kitty's
        limits are taken down to them; control characters in the text are dropped.

        Only part of the block is drawn when x, y, c or r say which: c columns and r rows from
        column x and row y of it, 0 for to its edge. They need a w, and must be inside the block,
        or the command is ignored. Combining characters after sized text do not join it.
        """
        given = dict(fields)
        text = "".join(char for char in text if char >= " " and not "\x7f" <= char <= "\x9f")
        if not text:
            return
        scale, width = max(1, min(given.get("s", 1), 7)), min(given.get("w", 0), 7)
        numerator, denominator = min(given.get("n", 0), 15), min(given.get("d", 0), 15)
        fraction = (numerator, denominator) if 0 < numerator < denominator else None
        vertical, horizontal = _VERTICAL[min(given.get("v", 0), 2)], _HORIZONTAL[min(given.get("h", 0), 2)]
        part = None
        if any(given.get(key) for key in "xycr"):
            x, y = given.get("x", 0), given.get("y", 0)
            columns, rows = given.get("c", 0) or scale * width - x, given.get("r", 0) or scale - y
            if not width or columns <= 0 or rows <= 0 or x + columns > scale * width or y + rows > scale:
                return
            part = None if (columns, rows) == (scale * width, scale) else (x, y, columns, rows)
        self.reset_grapheme_state()
        if width:
            pieces = [(text, width)]
        else:
            pieces = [(cluster, self.width_policy.grapheme_width(cluster)) for cluster in iter_graphemes(text)]
        for piece, columns in pieces:
            if columns:
                self._place_sized(SizedText(piece, 0, columns, scale, fraction, vertical, horizontal, part))

    def _place_sized(self, sized: SizedText) -> None:
        """Write sized text at the cursor, as kitty does: wrapped or moved as a glyph its block's
        width would be; the region scrolled up (or the cursor moved up, below it) until its rows fit
        below the cursor; inserted, in insert mode, on each of them. The cursor ends past it, on its
        top row. Text too big for the screen, the scroll region or the left and right margins is
        dropped. A part is drawn just where the cursor is, not past the lower rows of other sized
        text, as a whole character is."""
        board, cursor = self.board, self.board.cursor
        columns, rows = sized.columns, sized.rows
        if columns > self.width or rows > self.scroll_bottom - self.scroll_top + 1:
            return
        bounds = self.fit(columns, past_tall_text=sized.part is None)
        if columns > bounds[1] - bounds[0]:
            return
        within = cursor.y <= self.scroll_bottom
        extra = max(rows - ((self.scroll_bottom + 1 if within else self.rows) - cursor.y), 0)
        if within:
            self.scroll(extra)
        cursor.y -= extra
        page, x, y = self.current_page, cursor.x, cursor.y
        if board.modes.insert_mode:
            for row in range(y, y + rows):
                page.shift(row, x, bounds[1] - 1, -columns)
        page.put_sized(y, replace(sized, column=x), board.style.ink)
        cursor.advance_after_text_write(columns, bounds)

    def set_grapheme_clustering(self, enabled: bool) -> None:
        """Switch the write callable so disabled mode has no per-run branch."""
        self.reset_grapheme_state()
        self.grapheme_clustering = enabled
        self._select_writer()

    def set_right_to_left(self, enabled: bool) -> None:
        """DECRLM — text runs right to left, and CR and BS turn round with it."""
        self.reset_grapheme_state()
        self.right_to_left = enabled
        self._rtl_wrap_at = None
        self.board.cursor.set_right_to_left(enabled)
        self._select_writer()

    def _select_writer(self) -> None:
        """The write callable for the current direction and clustering, chosen once rather than per run."""
        self.__dict__.pop("write_text", None)
        if self.right_to_left:
            self.write_text = self._write_right_to_left
        elif self.grapheme_clustering:
            self.write_text = self._clusters.write

    def _write_right_to_left(self, text: str, style: Style | None = None) -> None:
        """DECRLM: each character goes at the cursor, which then moves left (VT510).

        In insert mode the characters from the cursor to the left margin shift left first. A
        character printed at the left margin (or column 1, left of it) leaves the cursor there;
        the next one, under autowrap, starts the next line at the right margin. Characters are
        written one by one: grapheme clustering does not apply.
        """
        board, cursor = self.board, self.board.cursor
        style = style or board.style.ink
        for char in board.charset.translate(text):
            width = self.width_policy.width(char)
            if not 0 < width <= self.width:
                continue
            if self._rtl_wrap_at == (cursor.x, cursor.y) and board.modes.auto_wrap:
                right = self.right_margin if cursor.x >= self.left_margin else self.width - 1
                cursor.line_feed(is_wrapped=True)
                cursor.x = right
            self._rtl_wrap_at = None
            left = self.left_margin if cursor.x >= self.left_margin else 0
            x = max(cursor.x - width + 1, left)
            if board.modes.insert_mode:
                self.current_page.shift(cursor.y, left, cursor.x, width, PLAIN)
            self.current_page.set(x, cursor.y, char, style)
            if x == left:
                cursor.x = left
                self._rtl_wrap_at = (left, cursor.y)
            else:
                cursor.x = x - 1
            self.last_printed_char = char

    def reset_grapheme_state(self) -> None:
        """Forget streaming state without changing already-written cells."""
        self._clusters.reset()

    def repeat_last_character(self, count: int) -> None:
        """Repeat the last printed character count times.

        The count comes off the wire, so it is clamped before it becomes a
        string. Once a screenful of one character has been written the rows
        above are all that character whatever happens next, so only the
        alignment of the final partial row still matters — keeping the clamp
        congruent to the count modulo the width reproduces it exactly.
        """
        if count <= 0 or not self.last_printed_char:
            return
        screenful = self.width * self.rows
        if count > screenful:
            count = screenful + count % self.width
        self.write_text(self.last_printed_char * count)

    def resize(self, width: int, height: int) -> None:
        """Resize terminal dimensions and the video pages (leaving the status line first)."""
        self.select_active_display(False)
        self.reset_grapheme_state()
        board, cursor = self.board, self.board.cursor
        reflow = width != self.width and (board.model.reflows or board.modes.text_reflow)
        grown = height - self.height
        here = (cursor.display_x, cursor.y)  # before the new width clamps it
        self.width = width
        self.height = height
        self.rows = height

        # Page memory re-wraps its soft-wrapped lines on a terminal that reflows; the
        # alternate screen, like every page elsewhere, is cut at the new width.
        for page in self.videos:
            if not reflow or page is self.alt_page:
                if page is self.current_page and here[1] >= height:
                    self._raise_rows(page, here[1] - height + 1)  # the cursor then clamps onto the last row
                page.resize(width, height)
                continue
            at = here if page is self.current_page else (0, 0)
            position, cut = page.reflow(width, height, at, keep_row=not board.model.reflows)
            if page is self.current_page:
                cursor.set_position(*position)
            if page is self.main_page:
                self._to_history(cut)
        self._fit_page_memory()
        self.current_page = self.alt_page if self.in_alt_screen else self.primary_page
        self.status_page.resize(width, 1)
        # A resize restores the full page, both ways: keeping scroll_top while
        # clamping scroll_bottom can invert the region, and an inverted region
        # stops line feed scrolling at all.
        self.set_scroll_region(0, height - 1)
        self.reset_left_right_margins()

        self.board.cursor.clamp_to_terminal()
        if grown > 0:
            self._lower_rows(grown)

    def _lower_rows(self, count: int) -> None:
        """More rows: as xterm does, history comes back down onto the top of the displayed primary
        screen, the cursor's rows moving down, into no more than the blank rows below the cursor."""
        page, cursor = self.current_page, self.board.cursor
        if self.in_alt_screen or page is not self.main_page:
            return
        free = 0
        while free < page.height - 1 - cursor.y and page.is_blank(page.height - 1 - free):
            free += 1
        rows = self.board.display.recall_rows(min(count, free))
        if not rows:
            return
        page.scroll(0, page.height - 1, -len(rows))
        for y, line in enumerate(rows):
            page.put_line(y, line)
        cursor.y += len(rows)  # its column and any wrap pending stay

    def _raise_rows(self, page: Video, count: int) -> None:
        """Fewer rows than reach the cursor: as xterm does, the top rows leave (into history from the
        displayed primary screen) to keep the cursor's row on the screen; the rows below it are cut after."""
        if self.board.display.keeps_scrollback and not self.in_alt_screen and page is self.main_page:
            self._to_history([page.line(y) for y in range(count)])
        page.scroll(0, page.height - 1, count)

    def set_page_columns(self, columns: int) -> None:
        """DECSCPP — change page width without clearing or resetting regions."""
        if columns not in (80, 132) or columns == self.width:
            return

        old_width = self.width
        old_left = self.left_margin
        old_right = self.right_margin
        full_width_region = old_left == 0 and old_right == old_width - 1

        self.select_active_display(False)
        self.reset_grapheme_state()
        self.width = columns
        for page in self.videos:
            page.resize(columns, self.height)
        self.status_page.resize(columns, 1)

        if full_width_region:
            self.left_margin = 0
            self.right_margin = columns - 1
        else:
            self.left_margin = min(old_left, columns - 2)
            self.right_margin = max(self.left_margin + 1, min(old_right, columns - 1))
        self.board.cursor.clamp_to_terminal()

    def _install_width_policy(self, policy: WidthPolicy) -> None:
        """Use a new policy for future writes on every page, without reinterpreting stored cells."""
        self.reset_grapheme_state()
        self.width_policy = policy
        for page in (*self.videos, self.status_page):
            page.width_policy = policy

    def set_ambiguous_width(self, width: int) -> None:
        """Mode 8840: override the ambiguous width until a hard reset."""
        self._width_policy_overridden = True
        self._install_width_policy(WidthPolicy(ambiguous_width=width))

    def detect_ambiguous_width(self, width: int) -> None:
        """The chrome measured its ambiguous width: the new baseline, unless the constructor chose one."""
        if self._width_policy_explicit:
            return
        self._width_policy_baseline = WidthPolicy(ambiguous_width=width)
        if not self._width_policy_overridden:
            self._install_width_policy(self._width_policy_baseline)

    def restore_width_policy(self) -> None:
        """Clear a mode 8840 override and restore the baseline."""
        self._width_policy_overridden = False
        self._install_width_policy(self._width_policy_baseline)

    def clear_screen(self, mode: int = constants.ERASE_FROM_CURSOR_TO_END) -> None:
        """Clear screen."""
        self.board.cursor.cancel_pending_wrap()
        background = self.board.style.background()

        if mode == constants.ERASE_FROM_CURSOR_TO_END:
            self.current_page.clear_line(
                self.board.cursor.y,
                constants.ERASE_FROM_CURSOR_TO_END,
                self.board.cursor.x,
                background,
            )
            for y in range(self.board.cursor.y + 1, self.rows):
                self.current_page.clear_line(y, constants.ERASE_ALL, 0, background)
        elif mode == constants.ERASE_FROM_START_TO_CURSOR:
            for y in range(self.board.cursor.y):
                self.current_page.clear_line(y, constants.ERASE_ALL, 0, background)
            self.clear_line(constants.ERASE_FROM_START_TO_CURSOR)
        elif mode == constants.ERASE_ALL:
            self.current_page.reset_bands()  # images on layers of their own too, so clear clears them (kitty)
            for y in range(self.rows):
                self.current_page.clear_line(y, constants.ERASE_ALL, 0, background)
        elif mode == constants.ERASE_SAVED_LINES and self.board.display.keeps_scrollback:
            self.board.present(ScrollbackCleared())

    def erase_into_scrollback(self) -> None:
        """kitty's CSI 22 J: the lines down to the last holding text go into the scrollback, then the
        screen is erased as ED 2 erases it, the cursor staying. Only from the main screen with no
        margins; otherwise the screen is only erased (screen.c, screen_move_into_scrollback). kitty
        counts a space written as text; here a space is blank, written or not."""
        if self._scrolls_into_history() and self.scroll_bottom == self.rows - 1:
            page = self.current_page
            used = next((y + 1 for y in reversed(range(self.rows)) if any(c.strip() for _, c in page.grid[y])), 0)
            self._to_history([page.line(y) for y in range(used)])
        self.clear_screen(constants.ERASE_ALL)

    def clear_keeping_prompt(self) -> None:
        """iTerm2's Clear Buffer (OSC 1337 ; ClearScrollback): the saved lines and the screen go, but
        for the command being typed. With the shell's marks saying one is (its input mark the last
        made, at or above the cursor), its rows from its prompt to the cursor's move to the top, and
        the cursor with them; otherwise the cursor's row does."""
        cursor, page = self.board.cursor, self.current_page
        y = cursor.y
        made = [(row, mark.kind) for row in range(y + 1) for _, mark in page.marks[row]]
        top = y
        if made and made[-1][1] == "input":
            top = next((row for row, kind in reversed(made) if kind == "prompt"), y)
        if top:
            page.scroll(0, self.rows - 1, top)
        for row in range(y - top + 1, self.rows):
            page.clear_line(row, constants.ERASE_ALL)
        cursor.y = y - top
        if self.board.display.keeps_scrollback:
            self.board.present(ScrollbackCleared())

    def clear_line(self, mode: int = constants.ERASE_FROM_CURSOR_TO_END) -> None:
        """Clear line."""
        self.board.cursor.cancel_pending_wrap()
        background = self.board.style.background()
        self.current_page.clear_line(self.board.cursor.y, mode, self.board.cursor.x, background)

    def urxvt_clear_line(self, operation: Operation) -> None:
        """urxvt's EL: 3 erases to the right as 0 does, but not while a wrap is pending (scr_erase_line)."""
        mode = operation.args[0]
        if mode == 3:
            if self.board.cursor.wrap_pending:
                return
            mode = 0
        self.clear_line(mode)

    def clear_rect(self, x1: int, y1: int, x2: int, y2: int, style: Style = PLAIN) -> None:
        """Clear a rectangular region."""
        self.current_page.clear_region(x1, y1, x2, y2, style)

    def _erase_unprotected(self, cells, style: Style) -> bool:
        """Erase each (x, y) but the protected characters; whether any were left."""
        page = self.current_page
        kept = False
        for x, y in cells:
            owner = page.owner_x(x, y)
            if page.get_cell(owner, y)[0].protected:
                kept = True
            else:
                page.set_cell(owner, y, " ", style)
        return kept

    def _keeps_protected(self, selective: bool) -> bool:
        """Whether an erase leaves protected characters: after SPA every erase does; after DECSCA,
        only the selective ones (xterm 407's do_erase_display and do_erase_line)."""
        protection = self.board.style.protection
        return protection == "iso" or (selective and protection == "dec")

    def mark(self, mark: Mark | None, fresh_line: bool = False) -> None:
        """A shell's mark (bittty.marks), kept at the cursor's cell. First, if asked and the model
        makes them, a fresh line: CR LF unless the cursor is at the first column (the spec's L)."""
        cursor = self.board.cursor
        if fresh_line and self.fresh_lines and cursor.x != 0:
            cursor.carriage_return()
            cursor.line_feed(print_trigger="\n")
        if mark is not None:
            self.current_page.place_mark(cursor.x, cursor.y, mark)
            self.board.present(MarkPlaced(mark, cursor.y, cursor.x))

    def erase_in_display(self, mode: int, selective: bool = False) -> None:
        """ED, or with selective DECSED, leaving protected characters as _keeps_protected says.
        3 erases the saved lines. When an erase of the whole screen leaves no protected
        character, nothing is protected any more (xterm 407's do_erase_display)."""
        if mode > constants.ERASE_ALL or not self._keeps_protected(selective):
            self.clear_screen(mode)
            return
        self.board.cursor.cancel_pending_wrap()
        cx, cy, w, h = self.board.cursor.x, self.board.cursor.y, self.width, self.rows
        if mode == constants.ERASE_FROM_CURSOR_TO_END:
            cells = [(x, cy) for x in range(cx, w)] + [(x, y) for y in range(cy + 1, h) for x in range(w)]
        elif mode == constants.ERASE_FROM_START_TO_CURSOR:
            cells = [(x, y) for y in range(cy) for x in range(w)] + [(x, cy) for x in range(cx + 1)]
        else:
            cells = [(x, y) for y in range(h) for x in range(w)]
        if not self._erase_unprotected(cells, self.board.style.background()) and len(cells) == w * h:
            self.board.style.protection = None

    def erase_in_line(self, mode: int, selective: bool = False) -> None:
        """EL, or with selective DECSEL, leaving protected characters as _keeps_protected says."""
        if not self._keeps_protected(selective):
            self.clear_line(mode)
            return
        self.board.cursor.cancel_pending_wrap()
        cx, cy, w = self.board.cursor.x, self.board.cursor.y, self.width
        if mode == constants.ERASE_FROM_CURSOR_TO_END:
            span = range(cx, w)
        elif mode == constants.ERASE_FROM_START_TO_CURSOR:
            span = range(cx + 1)
        else:  # ERASE_ALL
            span = range(w)
        self._erase_unprotected(((x, cy) for x in span), self.board.style.background())

    # --- rectangular-area functions --- #

    def _rectangle(self, params, start=0) -> tuple[int, int, int, int] | None:
        """The 0-based inclusive top, left, bottom and right of a Pt;Pl;Pb;Pr rectangle, or None if
        it is empty. In origin mode the corners count from the margins and are held within them;
        otherwise within the screen. A missing or 0 corner is the nearest edge, and in origin mode
        xterm 407 counts that from the margins too, so it lands one row or column in
        (xtermParseRect, limitedParseRow and limitedParseCol)."""
        if self.board.modes.origin_mode:
            first_row, last_row, first_col, last_col = (
                self.scroll_top,
                self.scroll_bottom,
                self.left_margin,
                self.right_margin,
            )
        else:
            first_row, last_row, first_col, last_col = 0, self.rows - 1, 0, self.width - 1
        top, left, bottom, right = self._four(params, start)

        def corner(value, edge, first, last):
            return max(first, min((value - 1 if value else edge) + first, last))

        top = corner(top, first_row, first_row, last_row)
        left = corner(left, first_col, first_col, last_col)
        bottom = corner(bottom, last_row, first_row, last_row)
        right = corner(right, last_col, first_col, last_col)
        return None if top > bottom or left > right else (top, left, bottom, right)

    def rectangle_cells(self, params, start=0):
        """Each (x, y) of a rectangle, row by row."""
        rectangle = self._rectangle(params, start)
        if rectangle:
            top, left, bottom, right = rectangle
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    yield x, y

    def rectangle_styles(self, params) -> set[Style]:
        """The styles in a Pt;Pl;Pb;Pr rectangle of the current page (XTREPORTSGR)."""
        page = self.current_page
        return {page.get_cell(x, y)[0] for x, y in self.rectangle_cells(params)}

    @staticmethod
    def _four(params, start=0):
        p = list(params) + [None] * (start + 4)
        return p[start], p[start + 1], p[start + 2], p[start + 3]

    def fill_rectangle(self, params) -> None:
        """DECFRA — fill a rectangle with a character (Pch;Pt;Pl;Pb;Pr).

        Pch is a character code, and DEC restricts it to the printable ranges
        32-126 and 160-255; a value outside them is not a character and the
        whole operation is ignored. Pinning that is what keeps `CSI 999999999$x`
        from reaching chr() and raising ValueError out of the parser feed.
        """
        if params and params[0] and not (32 <= params[0] <= 126 or 160 <= params[0] <= 255):
            return
        rectangle = self._rectangle(params, 1)
        if rectangle is None:
            return
        t, left, b, r = rectangle
        char = chr(params[0]) if params and params[0] else " "
        char_width = self.width_policy.width(char)
        for y in range(t, b + 1):
            x = left
            while x + char_width - 1 <= r:
                self.current_page.set_cell(x, y, char, self.board.style.ink)
                x += char_width
            if x <= r:
                self.current_page.set_cell(x, y, " ", self.board.style.ink)

    def erase_rectangle(self, params) -> None:
        """DECERA — erase a rectangle (Pt;Pl;Pb;Pr)."""
        bg = self.board.style.background()
        for x, y in self.rectangle_cells(params):
            self.current_page.set_cell(x, y, " ", bg)

    def selective_erase_rectangle(self, params) -> None:
        """DECSERA — erase a rectangle, leaving characters DECSCA protected. After SPA, nothing is
        protected from it (xterm 407's ScrnWipeRectangle)."""
        if self.board.style.protection == "dec":
            self._erase_unprotected(self.rectangle_cells(params), self.board.style.background())
        else:
            self.erase_rectangle(params)

    def copy_rectangle(self, params) -> None:
        """DECCRA — copy a rectangle to another origin (Pts;Pls;Pbs;Prs;Pps;Ptd;Pld;Ppd), between pages.
        The destination's corner is read as a rectangle's top-left is, and what lands outside the
        margins in origin mode, or the screen otherwise, is lost (xterm 407's ScrnCopyRectangle)."""
        source_rectangle = self._rectangle(params)
        p = list(params) + [None] * 8
        destination = self._rectangle((p[5], p[6]))
        if source_rectangle is None or destination is None:
            return
        t, left, b, r = source_rectangle
        dt, dl, last_row, last_col = destination
        source, target = self.page_at(p[4]), self.page_at(p[7])
        cells = []
        for y in range(t, b + 1):
            row = [source.get_cell(x, y) for x in range(left, r + 1)]
            # A rectangle containing only half of a wide glyph copies blanks
            # at that edge, never an orphaned fragment.
            if row and row[0][1] == "":
                row[0] = (row[0][0], " ")
            if row and r + 1 < self.width and source.get_cell(r + 1, y)[1] == "":
                row[-1] = (row[-1][0], " ")
            cells.append(row[: last_col - dl + 1])
        for ty, row in zip(range(dt, last_row + 1), cells):
            target.replace_cells(dl, ty, row)

    def set_attr_change_extent(self, ps: int) -> None:
        """DECSACE — 2 = rectangle, else stream (a wrapping run; the power-on default)."""
        self.attr_change_extent = "rectangle" if ps == 2 else "stream"

    def _extent_cells(self, params):
        """Yield (x, y) cells for DECCARA/DECRARA per DECSACE: the rectangle, or a stream from its
        top-left to its bottom-right, the rows between whole (xterm 407's ScrnMarkRectangle)."""
        if self.attr_change_extent == "rectangle":
            yield from self.rectangle_cells(params)
            return
        rectangle = self._rectangle(params)
        if rectangle:
            top, left, bottom, right = rectangle
            for y in range(top, bottom + 1):
                for x in range(left if y == top else 0, (right if y == bottom else self.width - 1) + 1):
                    yield x, y

    def _restyle_area(self, params, restyle) -> None:
        """Restyle each glyph of the DECSACE area once, though a wide one covers two of its cells."""
        page = self.current_page
        done = set()
        for x, y in self._extent_cells(params):
            owner = page.owner_x(x, y)
            if (owner, y) not in done:
                done.add((owner, y))
                page.set_style(owner, y, restyle(page.get_cell(owner, y)[0]))

    def change_attributes_rectangle(self, params) -> None:
        """DECCARA — set SGR attributes across the area (rectangle or stream). A 0 takes away bold,
        underline, blink and reverse, and what follows it is added (xterm 407's ScrnMarkRectangle)."""
        sgr = [x for x in params[4:] if x is not None]
        if not sgr:
            return
        cleared = _CLEARED_ATTRS if 0 in sgr else {}
        added = sgr[len(sgr) - sgr[::-1].index(0) :] if cleared else sgr
        delta = parse_sgr_sequence("\x1b[" + ";".join(map(str, added)) + "m") if added else PLAIN
        self._restyle_area(params, lambda style: style.replace(**cleared).merge(delta))

    def reverse_attributes_rectangle(self, params) -> None:
        """DECRARA — toggle the given attributes (1/4/5/7) across the area (rectangle or stream)."""
        requested = [p for p in params[4:] if p in _REVERSE_ATTRS] or list(_REVERSE_ATTRS)
        attrs = [_REVERSE_ATTRS[p] for p in requested]
        self._restyle_area(params, lambda style: style.replace(**{attr: not getattr(style, attr) for attr in attrs}))

    def switch_screen(self, alt: bool) -> None:
        """Switch between primary and alternate screen."""
        self.reset_grapheme_state()
        changed = alt != self.in_alt_screen
        if alt and not self.in_alt_screen:
            self.current_page = self.alt_page
            self.in_alt_screen = True
        elif not alt and self.in_alt_screen:
            self.current_page = self.primary_page
            self.in_alt_screen = False
        if changed:
            self.board.modes.reconcile(tell_mouse_capture)
            self.board.console.show_pointer()

    def alignment_test(self) -> None:
        """DECALN — reset the margins, origin mode, the rendition and the line sizes, home the cursor,
        and fill the screen with E (xterm 407)."""
        board = self.board
        board.modes.origin_mode = False
        board.style.reset_rendition()
        self.set_scroll_region(0, self.rows - 1)
        self.reset_left_right_margins()
        self.current_page.reset_line_attributes()
        board.cursor.set_position(0, 0)
        self.fill_with_e()

    def fill_with_e(self, style: Style = PLAIN) -> None:
        """Fill the screen with E: the linux console's DECALN, which erases with E and changes nothing else."""
        text = "E" * self.width
        for y in range(self.rows):
            self.current_page.set(0, y, text, style)

    def set_scroll_region(self, top: int, bottom: int) -> None:
        """Set scroll region."""
        self.scroll_top = max(0, min(top, self.rows - 1))
        self.scroll_bottom = max(self.scroll_top, min(bottom, self.rows - 1))

    def lock_memory(self, top: int) -> None:
        """HP's memory lock, as xterm 407 has it: the lines above `top` stop scrolling, so the top
        margin moves there, if it leaves a region. The cursor stays where it is."""
        if self.scroll_bottom > top:
            self.scroll_top = top

    def set_top_and_bottom_margins(self, top: int, bottom: int | None) -> None:
        """DECSTBM — set the scroll region and home the cursor (origin-aware).

        A region of fewer than two lines is ignored, cursor and all (xterm 407).
        """
        bottom = self.rows - 1 if bottom is None else min(bottom, self.rows - 1)
        if top >= bottom:
            return
        self.set_scroll_region(top, bottom)
        self.board.cursor.move_to(0, 0)

    def _cursor_in_margins(self) -> bool:
        """Cancel a pending wrap; whether the cursor is inside the scroll region and the left/right margins."""
        cursor = self.board.cursor
        cursor.cancel_pending_wrap()
        return self.scroll_top <= cursor.y <= self.scroll_bottom and self.left_margin <= cursor.x <= self.right_margin

    def insert_lines(self, count: int) -> None:
        """IL — insert blank lines at the cursor's row, then return to the left margin (as xterm does)."""
        if self._cursor_in_margins():
            self.board.cursor.x = self.left_margin
            self._scroll_rows(self.board.cursor.y, -count)

    def delete_lines(self, count: int) -> None:
        """DL — delete lines at the cursor's row, then return to the left margin (as xterm does).
        Sized text on them goes, even at the top of the screen, where scrolling would leave the rest."""
        if self._cursor_in_margins():
            self.board.cursor.x = self.left_margin
            y = self.board.cursor.y
            self.current_page.take_sized(y, min(y + count, self.scroll_bottom + 1) - 1)
            self._scroll_rows(y, count)

    def linux_scroll_lines(self, lines: int) -> None:
        """The linux console's IL (lines < 0) and DL: the rows from the cursor's to the bottom margin,
        even above the top one, scroll; a count reaching the bottom keeps one line (vt.c csi_L, csi_M
        and con_scroll). The cursor stays in its column."""
        cursor = self.board.cursor
        y, bottom = cursor.y, self.scroll_bottom + 1
        cursor.cancel_pending_wrap()
        if y >= bottom:
            return
        count = min(abs(lines), self.rows - y)
        if y + count >= bottom:
            count = bottom - y - 1
        if count:
            self.current_page.scroll(
                y, self.scroll_bottom, count if lines > 0 else -count, style=self.board.style.background()
            )

    def _cursor_in_columns(self) -> bool:
        """Cancel a pending wrap; whether the cursor is inside the left and right margins, on any row."""
        cursor = self.board.cursor
        cursor.cancel_pending_wrap()
        return self.left_margin <= cursor.x <= self.right_margin

    def insert_characters(self, count: int, style: Style = PLAIN) -> None:
        """ICH — insert blank characters at the cursor, pushing the rest of the line right (xterm 407:
        the top and bottom margins don't matter)."""
        if self._cursor_in_columns():
            self.current_page.shift(self.board.cursor.y, self.board.cursor.x, self.right_margin, -count, style)

    def delete_characters(self, count: int) -> None:
        """DCH — delete characters at the cursor, pulling the rest of the line left, on any row."""
        if self._cursor_in_columns():
            self.current_page.shift(self.board.cursor.y, self.board.cursor.x, self.right_margin, count, PLAIN)

    def _scrolls_into_history(self) -> bool:
        """Whether rows scrolled off the top are kept: a full-width region at the top of the
        displayed primary screen, as in xterm, and a terminal that keeps scrollback."""
        return (
            self.board.display.keeps_scrollback
            and self.scroll_top == 0
            and self.left_margin == 0
            and self.right_margin == self.width - 1
            and not self.in_alt_screen
            and self.current_page is self.main_page
        )

    def _to_history(self, lines: list[Line]) -> None:
        # Sent at once, never gathered: a line that is sent and dropped dies young, where a
        # chunk's worth held back would outlive garbage collections and cost more than it saves.
        if lines:
            self.board.present(RowsScrolledOff(tuple(lines)))

    def scroll(self, lines: int) -> None:
        """Scroll content within the active scroll region; the status line never scrolls."""
        if lines == 0 or self.status_active:
            return
        if lines > 0 and self._scrolls_into_history():
            count = min(lines, self.scroll_bottom + 1)
            self._to_history([self.current_page.line(y) for y in range(count)])
        self._scroll_rows(self.scroll_top, lines)

    def _scroll_rows(self, top: int, lines: int) -> None:
        """Scroll the margins' rows from `top` to the bottom of the region up `lines` (down if negative)."""
        self.current_page.scroll(
            top,
            self.scroll_bottom,
            lines,
            left=self.left_margin,
            right=self.right_margin,
            style=self.board.style.background(),
        )

    def _shift_rows(self, x0: int, columns: int, top: int, bottom: int, style: Style) -> None:
        """Shift the cells from x0 to the right margin of rows top..bottom `columns` places, left when positive."""
        for y in range(top, bottom + 1):
            self.current_page.shift(y, x0, self.right_margin, columns, style)

    def pan(self, columns: int) -> None:
        """SL/SR, DECFI/DECBI: pan the scroll region's rows within the left/right margins, left when positive."""
        self._shift_rows(self.left_margin, columns, self.scroll_top, self.scroll_bottom, self.board.style.background())

    def shift_columns(self, count: int) -> None:
        """DECIC (count > 0) / DECDC (count < 0) — insert/delete columns at the cursor.

        Confined to the left/right margin box; a cursor outside it is a no-op. DECIC pushes the
        columns from the cursor right, DECDC pulls them left.
        """
        x0 = self.board.cursor.display_x  # a pending wrap stays pending, as in xterm
        if self.left_margin <= x0 <= self.right_margin:
            self._shift_rows(x0, -count, self.scroll_top, self.scroll_bottom, self.board.style.background())

    def set_left_right_margins(self, left: int | None, right: int | None) -> None:
        """DECSLRM — set the left/right margins (1-based; None/0 = extremes) and home the cursor."""
        width = self.width
        left1 = left or 1
        right1 = min(right or width, width)  # clamped to the screen, as in xterm 407
        if not left1 < right1:
            return
        left0 = left1 - 1
        right0 = right1 - 1
        self.left_margin = left0
        self.right_margin = right0
        self.board.cursor.move_to(0, 0)

    def reset_left_right_margins(self) -> None:
        """Restore the margins to the full screen width."""
        self.left_margin = 0
        self.right_margin = self.width - 1
        self.board.cursor.cancel_pending_wrap()

    def apply_left_right_margins(self, operation: Operation) -> None:
        """CSI Pl ; Pr s — DECSLRM when margin mode is on, else SCOSC (save cursor)."""
        if not self.board.modes.left_right_margin_mode:
            self.board.cursor.save()
            return
        params = operation.args[0]
        left = param(params, 0)
        right = param(params, 1)
        self.set_left_right_margins(left, right)

    def secure_reset(self, operation: Operation) -> None:
        """DECSR — the power-up state, as RIS, and with a number, DECSRC to confirm it (VT510 RM). It "is
        similar to RIS, but does not perform a disconnect from the host" (VT420 RM), so it sends no XOFF."""
        self.board.reset(hard=True, disconnect=False)
        number = operation.args[0]
        if number is not None:
            self.board.reply(f"\033[{number}*q")

    def vt100_confidence_test(self, operation: Operation) -> None:
        """DECTST, ESC [ 2 ; Ps y: Ps sums the tests' weights. The power-up self-test (1) resets the
        terminal, and so does Ps 0, which runs none. The loopback tests (2, 4, 16) need connectors."""
        params = operation.args[0]
        tests = param(params, 1, 0)
        if param(params, 0) == 2 and (tests == 0 or tests & 1):
            self.board.reset(hard=True)

    def confidence_test(self, operation: Operation) -> None:
        """DECTST, CSI 4 ; Ps ; ... y: each Ps a test. The power-up self-test (1, and 0, all of them)
        resets the terminal; the loopback tests need connectors."""
        params = operation.args[0]
        if param(params, 0) == 4 and {0, 1} & set(params[1:]):
            self.board.reset(hard=True)

    def reset(self, hard: bool = True) -> None:
        """Restore the full scroll region; a hard reset also clears both pages to primary."""
        self.reset_grapheme_state()
        self.set_scroll_region(0, self.rows - 1)
        self.left_margin, self.right_margin = 0, self.width - 1  # a pending wrap survives DECSTR
        if self.right_to_left:  # DECSTR too, "regardless of NVR setting" (VT510 table 5-9)
            self.set_right_to_left(False)
        if not hard:
            return
        self.restore_width_policy()
        self.in_alt_screen = False
        self.page = self.shown_page = 0
        self.current_page = self.primary_page
        self.attr_change_extent = "stream"
        self.status_page.clear_line(0, constants.ERASE_ALL)  # RIS erases the status line
        self.select_status_type(self.board.model.status_line_type)
        for buf in self.videos:
            buf.reset_line_attributes()
            buf.reset_wrapped_lines()
            buf.reset_bands()
            for y in range(self.rows):
                buf.clear_line(y, constants.ERASE_ALL)
        self.last_printed_char = ""

    def set_column_mode(self, columns: int) -> None:
        """DECCOLM — switch 80/132 columns; always clears the screen and homes the cursor."""
        if columns not in (80, 132):
            return
        if self.width != columns:
            self.resize(columns, self.height)
        self.set_scroll_region(0, self.rows - 1)
        self.reset_left_right_margins()
        if not self.board.modes.no_clear_column_mode:
            self.clear_screen(constants.ERASE_ALL)
        self.board.cursor.set_position(0, 0)

    def erase_characters(self, count: int) -> None:
        """Erase `count` characters from the cursor with the current style; the cursor stays (ECH).
        After SPA, protected characters stay."""
        self.board.cursor.cancel_pending_wrap()
        y = self.board.cursor.y
        style = self.board.style.ink
        span = range(self.board.cursor.x, min(self.board.cursor.x + count, self.width))
        if self._keeps_protected(selective=False):
            self._erase_unprotected(((x, y) for x in span), style)
            return
        for x in span:
            self.current_page.set_cell(x, y, " ", style)
