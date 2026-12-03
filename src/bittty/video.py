"""Video memory: the 2D cell grid the blitter writes and terminals render.

A Board has pages of it: page memory for the primary screen, and the alternate screen.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from operator import itemgetter

from wcwidth import iter_graphemes

from . import constants
from .image import Band, Placement, SizedText
from .marks import Mark
from .palette import RGB
from .style import Style
from .width import DEFAULT_WIDTH_POLICY, WidthPolicy

# Type alias for a cell: (Style, character). An empty character is the
# continuation column of a width-2 character stored in the preceding cell.
Cell = tuple[Style, str]
CONTINUATION = ""
PLAIN = Style()  # the default style, which writes and erasures take unless given another
# The blank cell, shared: cells are immutable tuples, replaced and never mutated.
_BLANK: Cell = (PLAIN, " ")


class WideHead(str):
    """A string stored as the head of a width-2 glyph."""


@dataclass(frozen=True, slots=True)
class Line:
    """One row of video memory, detached from its page: what scrollback keeps."""

    cells: tuple[Cell, ...]
    wrapped: bool = False  # the logical line continues in the next row
    attribute: str = constants.LINE_SINGLE  # DECDWL/DECDHL
    bands: tuple[Band, ...] = ()  # the images on the row, the topmost last
    marks: tuple[tuple[int, Mark], ...] = ()  # (column, mark) for each mark made on the row, by column


def _blank(style: Style) -> Cell:
    """A blank cell in `style`: the shared one for PLAIN itself (an identity test, as scrolling is hot)."""
    return _BLANK if style is PLAIN else (style, " ")


class Video:
    """A 2D grid that stores terminal content.

    Two halves with different contracts. The **read** side is a boundary: the
    chrome pulls it on its own cadence and may ask about a cell that resized
    away underneath it, so every coordinate has a defined meaning and reads
    outside the grid come back blank. The **write** side belongs to the blitter
    alone, which addresses it through a clamped cursor and clamped rectangles;
    it takes in-range coordinates and will raise on anything else rather than
    silently dropping the write.
    """

    def __init__(self, width: int, height: int, width_policy: WidthPolicy | None = None) -> None:
        """Initialize the page with given dimensions."""
        self.width = width
        self.height = height
        self.width_policy = width_policy or DEFAULT_WIDTH_POLICY

        self.grid: list[list[Cell]] = [self._blank_row() for _ in range(height)]

        # Per-line DECDHL/DECDWL/DECSWL attribute, kept parallel to grid rows.
        self.line_attributes: list[str] = [constants.LINE_SINGLE] * height
        # Whether the line continued via DECAWM. Reverse-wrap mode 45 follows
        # this metadata; it is deliberately one boolean per row, not per cell.
        self.wrapped_lines: list[bool] = [False] * height
        # The images and sized text on each row, the topmost last; they move with their rows.
        self.bands: list[tuple[Band, ...]] = [()] * height
        # Whether sized text taller than a row has been placed: only then can moving rows tear it.
        self.tall_text = False
        # The marks made on each row, by column (see bittty.marks); they move with their rows too.
        self.marks: list[tuple[tuple[int, Mark], ...]] = [()] * height

        # Dirty tracking: readers own the clock. Writes stamp the CURRENT
        # epoch (one store — no increment on the hot path); a renderer calls
        # observe() to open a new epoch after it snapshots. Targeted writes
        # stamp their row in row_gen; whole-page upheavals (resize) stamp
        # page_gen instead of touching every row. A full-height scroll moves
        # the stamps with their rows and counts the rows it moved up (down is
        # negative) in `scrolled`, so a reader can scroll what it shows.
        self.generation = 1
        self.page_gen = 0
        self.scroll_gen = 0  # when rows last moved in a full-height scroll
        self.scrolled = 0
        self.row_gen: list[int] = [0] * height

    def _touch_row(self, y: int) -> None:
        """Stamp a row as changed in the current epoch."""
        self.row_gen[y] = self.generation

    def _touch_page(self) -> None:
        """Stamp the whole page as changed in the current epoch."""
        self.page_gen = self.generation

    def redraw(self) -> None:
        """Have every row drawn again though no cell changed: what the cells stand for did (a soft font)."""
        self._touch_page()

    def _touch_rows(self, top: int, bottom: int) -> None:
        """Stamp rows top..bottom as changed in the current epoch."""
        g = self.generation
        for y in range(top, bottom + 1):
            self.row_gen[y] = g

    def _touch_scrolled(self, top: int, bottom: int, count: int) -> None:
        """Stamp full rows moved `count` up (negative: down) within a region.

        A full-height scroll moves the rows' stamps with them, stamps only the rows
        it brings in, and counts the move; any other region is stamped whole.
        """
        if top or bottom != self.height - 1:
            self._touch_rows(top, bottom)
            return
        g, kept = self.generation, self.height - abs(count)
        if count > 0:
            self.row_gen[:kept] = self.row_gen[count:]
            self.row_gen[kept:] = [g] * count
        else:
            self.row_gen[-count:] = self.row_gen[:kept]
            self.row_gen[:-count] = [g] * -count
        self.scrolled += count
        self.scroll_gen = g

    def observe(self) -> int:
        """Snapshot for dirty tracking: close the current epoch, open a new one.

        Returns the new epoch; rows stamped at or after it are dirty relative
        to this observation. Each reader keeps its own returned value.
        """
        self.generation += 1
        return self.generation

    def dirty_rows(self, seen: int) -> list[int]:
        """Rows changed since `seen` (a value returned by observe()); all of them after a full-height scroll."""
        if self.scroll_gen >= seen:
            return list(range(self.height))
        return self.changed_rows(seen)

    def changed_rows(self, seen: int) -> list[int]:
        """Rows written since `seen`, leaving out rows a full-height scroll only moved (see `scrolled`)."""
        if self.page_gen >= seen:
            return list(range(self.height))
        return [y for y, g in enumerate(self.row_gen) if g >= seen]

    def _blank_row(self, width: int | None = None, style: Style = PLAIN) -> list[Cell]:
        """A row of blank cells, the page's width unless given another."""
        return [_blank(style)] * (self.width if width is None else width)

    def _text_cells(self, text: str, style: Style, available: int | None = None) -> list[Cell]:
        """Encode code points as cells without splitting a width-2 character."""
        if text.isascii():
            if available is not None:
                text = text[:available]
            return [(style, char) for char in text]

        cells: list[Cell] = []
        for char in text:
            char_width = self.width_policy.width(char)
            if available is not None and len(cells) + char_width > available:
                break
            if char_width == 2:
                cells.append((style, WideHead(char)))
                cells.append((style, CONTINUATION))
            else:
                cells.append((style, char))
        return cells

    @staticmethod
    def _owner_in_row(row: list[Cell], x: int) -> int:
        """Return the head column owning x."""
        if 0 < x < len(row) and row[x][1] == CONTINUATION and isinstance(row[x - 1][1], WideHead):
            return x - 1
        return x

    def owner_x(self, x: int, y: int) -> int:
        """Return the head column of the glyph occupying (x, y)."""
        return self._owner_in_row(self.grid[y], x)

    def _clear_glyph(self, row: list[Cell], x: int, style: Style) -> None:
        """Blank the complete glyph intersecting x."""
        owner = self._owner_in_row(row, x)
        row[owner] = (style, " ")
        if owner + 1 < len(row) and row[owner + 1][1] == CONTINUATION:
            row[owner + 1] = (style, " ")

    def _erase_range(self, row: list[Cell], left: int, right: int, style: Style) -> None:
        """Blank [left, right), expanding across intersected wide glyphs."""
        if right <= left:
            return
        left = max(0, left)
        right = min(len(row), right)
        if left < len(row) and row[left][1] == CONTINUATION:
            left -= 1
        if right < len(row) and row[right][1] == CONTINUATION:
            right += 1
        row[left:right] = [(style, " ")] * (right - left)

    def _prepare_overwrite(self, row: list[Cell], left: int, right: int, style: Style) -> None:
        """Clear old glyphs split by overwriting [left, right)."""
        if not row or right <= left:
            return
        if 0 <= left < len(row) and row[left][1] == CONTINUATION:
            self._clear_glyph(row, left, style)
        if 0 < right < len(row) and row[right][1] == CONTINUATION:
            self._clear_glyph(row, right, style)

    def normalize_row(self, y: int, style: Style = PLAIN) -> None:
        """Repair orphaned heads/continuations after a bulk cell movement, blanking them in `style`."""
        row = self.grid[y]
        x = 0
        while x < len(row):
            char = row[x][1]
            if isinstance(char, WideHead):
                if x + 1 >= len(row) or row[x + 1][1] != CONTINUATION:
                    row[x] = (style, " ")
                    x += 1
                    continue
                # A continuation always carries its head's style.
                row[x + 1] = (row[x][0], CONTINUATION)
                x += 2
                continue
            if char == CONTINUATION:
                row[x] = (style, " ")
            x += 1

    def replace_cells(self, x: int, y: int, cells: list[Cell], style: Style = PLAIN) -> None:
        """Paste raw cells at x, erase split destination glyphs, then normalize."""
        if not cells:  # pasting nothing changes nothing
            return
        right = min(x + len(cells), self.width)
        row = self.grid[y]
        self._prepare_overwrite(row, x, right, style)
        row[x:right] = cells[: right - x]
        self.normalize_row(y, style)
        self._uncover(y, x, right)
        self._touch_row(y)

    def set_style(self, x: int, y: int, style: Style) -> None:
        """Apply a style atomically to the glyph occupying one cell."""
        row = self.grid[y]
        owner = self._owner_in_row(row, x)
        char = row[owner][1]
        row[owner] = (style, char)
        if owner + 1 < self.width and row[owner + 1][1] == CONTINUATION:
            row[owner + 1] = (style, CONTINUATION)
        self._touch_row(y)

    def set_line_attribute(self, y: int, attribute: str) -> None:
        """Set a line's DECDHL/DECDWL/DECSWL attribute."""
        self.line_attributes[y] = attribute
        self._touch_row(y)

    def get_line_attribute(self, y: int) -> str:
        """Return a line's width/height attribute; outside the grid is single."""
        if 0 <= y < self.height:
            return self.line_attributes[y]
        return constants.LINE_SINGLE

    def reset_line_attributes(self) -> None:
        """Return every line to single-width, single-height (RIS)."""
        self.line_attributes = [constants.LINE_SINGLE] * self.height
        self._touch_page()

    def set_line_wrapped(self, y: int, wrapped: bool = True) -> None:
        """Record whether row ``y`` continued through an automatic wrap."""
        self.wrapped_lines[y] = wrapped

    def is_line_wrapped(self, y: int) -> bool:
        """Return the automatic-wrap marker for row ``y``."""
        return 0 <= y < self.height and self.wrapped_lines[y]

    def reset_wrapped_lines(self) -> None:
        """Clear all automatic-wrap metadata."""
        self.wrapped_lines = [False] * self.height

    def place(self, y: int, placement: Placement) -> None:
        """Put an image on top of rows from y down, as far as it reaches or the page goes; y may
        be above the page, where the rows the image would start on have scrolled away."""
        bottom = min(y + placement.rows, self.height) - 1
        for row in range(max(y, 0), bottom + 1):
            bands = (*self.bands[row], Band(placement, row - y))
            self.bands[row] = tuple(sorted(bands, key=lambda band: band.placement.stacking))
        self._touch_rows(max(y, 0), bottom)

    def placements(self) -> dict[Placement, int]:
        """The images on the page, each with the row its top is on (above the page, if it is cut)."""
        return {
            band.placement: y - band.row
            for y, bands in enumerate(self.bands)
            for band in bands
            if isinstance(band.placement, Placement)
        }

    def remove(self, placements: Collection[Placement]) -> None:
        """Take these images off the page."""
        for y, bands in enumerate(self.bands):
            if any(band.placement in placements for band in bands):
                self.bands[y] = tuple(band for band in bands if band.placement not in placements)
                self._touch_row(y)

    def _uncover(self, y: int, left: int, right: int) -> None:
        """Take cells [left, right) of row y out of the images on them: on a VT340 text and
        graphics share one bitmap, so whatever sets a cell replaces its pixels (xterm 407 does
        the same, for text and every erase). An image on a layer of its own is left alone.
        Sized text on any of them goes whole, its other cells blanked (kitty)."""
        for band in self.bands[y]:
            placement = band.placement
            start, end = max(left, placement.column), min(right, placement.column + placement.columns)
            if start >= end:
                continue
            if isinstance(placement, SizedText):
                self._unsize(y - band.row, placement, (y, left, right))
                continue
            if placement.z is not None:
                continue
            cells = {(x - placement.column, band.row) for x in range(start, end)}
            if not cells <= placement.erased:
                self._replace(y - band.row, placement, placement.erase(cells))

    def _unsize(self, top: int, sized: SizedText, kept: tuple[int, int, int] | None = None) -> None:
        """Take sized text off the page, blanking its cells in their styles but for `kept`, the
        cells (row, left, right) being written or erased over it."""
        left, right = sized.column, min(sized.column + sized.columns, self.width)
        for y in range(max(top, 0), min(top + sized.rows, self.height)):
            row = self.grid[y]
            for x in range(left, right):
                if kept is None or y != kept[0] or not kept[1] <= x < kept[2]:
                    row[x] = (row[x][0], " ")
            self._touch_row(y)
        self._replace(top, sized, None)

    def tall_rows(self, y: int) -> list[tuple[int, int]]:
        """The columns [start, end) of row y under the rows after the first of sized text, by start:
        the rows of the whole character, for a part of one. Text goes past them rather than over
        them (kitty)."""
        return sorted(
            (band.placement.column, band.placement.column + band.placement.columns)
            for band in self.bands[y]
            if isinstance(band.placement, SizedText) and band.row + (band.placement.part or (0, 0))[1]
        )

    def put_sized(self, y: int, sized: SizedText, style: Style = PLAIN) -> None:
        """Write sized text into its block (or the part of it drawn), its top left at
        (sized.column, y), over whatever is there. A part drawn again over itself, the same cells
        of the same character, leaves the rest of the character be; one next to the rest of its
        character, as in the whole block, joins it."""
        left, right = sized.column, sized.column + sized.columns
        again = self._same_character(y, sized)
        for dy in range(sized.rows):
            row = self.grid[y + dy]
            if again is None:
                self._prepare_overwrite(row, left, right, style)
            row[left:right] = self._sized_cells(sized, dy, style)
            if again is None:
                self._uncover(y + dy, left, right)
            self._touch_row(y + dy)
        if again is None:
            self.place(y, sized)
            self._join(y, sized)
        self.tall_text = self.tall_text or sized.rows > 1

    def _sized_cells(self, sized: SizedText, dy: int, style: Style) -> list[Cell]:
        """Row dy of what a plain grid shows of sized text: on the block's top row the text at its
        own width, as far as it fits, blanks for the rest; cut to the part drawn."""
        x, y, columns, _ = sized.part or (0, 0, sized.columns, sized.rows)
        width = sized.block[0]
        cells = self._glyph_cells(sized.text, style, width) if y + dy == 0 else []
        cells = (cells + [(style, " ")] * (width - len(cells)))[x : x + columns]
        if cells[0][1] == CONTINUATION:  # half a wide glyph shows as a blank
            cells[0] = (style, " ")
        if isinstance(cells[-1][1], WideHead):
            cells[-1] = (style, " ")
        return cells

    def _sized_on(self, y: int) -> list[tuple[SizedText, int]]:
        """The sized text on rows from y down, each with its top row."""
        found = {
            id(band.placement): (band.placement, row - band.row)
            for row in range(y, self.height)
            for band in self.bands[row]
            if isinstance(band.placement, SizedText)
        }
        return list(found.values())

    @staticmethod
    def _origin(sized: SizedText, top: int) -> tuple[int, int]:
        """Where the whole character's top left is, for sized text whose top row is `top`."""
        x, y, _, _ = sized.part or (0, 0, 0, 0)
        return sized.column - x, top - y

    @staticmethod
    def _rectangle(sized: SizedText) -> tuple[int, int, int, int]:
        return sized.part or (0, 0, *sized.block)

    def _same_character(self, y: int, sized: SizedText) -> SizedText | None:
        """Sized text holding the very cells a part would draw, of the same character at the same
        place, if there is one."""
        if sized.part is None:
            return None
        x, top, columns, rows = sized.part
        for other, other_top in self._sized_on(max(y - sized.block[1], 0)):
            if replace(other, column=0, part=None) != replace(sized, column=0, part=None):
                continue
            if self._origin(other, other_top) != self._origin(sized, y):
                continue
            ox, oy, other_columns, other_rows = self._rectangle(other)
            if ox <= x and x + columns <= ox + other_columns and oy <= top and top + rows <= oy + other_rows:
                return other
        return None

    def _join(self, y: int, sized: SizedText) -> None:
        """Join parts of a character next to each other as in its block into one, while they make
        a rectangle."""
        while True:
            for other, top in self._sized_on(max(y - sized.block[1], 0)):
                if other is sized or replace(other, column=0, part=None) != replace(sized, column=0, part=None):
                    continue
                if self._origin(other, top) != self._origin(sized, y):
                    continue
                (ax, ay, aw, ah), (bx, by, bw, bh) = self._rectangle(sized), self._rectangle(other)
                beside = (ay, ah) == (by, bh) and (ax + aw == bx or bx + bw == ax)
                above = (ax, aw) == (bx, bw) and (ay + ah == by or by + bh == ay)
                if not beside and not above:
                    continue
                x, part_y = min(ax, bx), min(ay, by)
                columns, rows = (aw + bw, ah) if beside else (aw, ah + bh)
                origin = self._origin(sized, y)
                whole = (columns, rows) == sized.block
                joined = replace(sized, column=origin[0] + x, part=None if whole else (x, part_y, columns, rows))
                self._replace(y, sized, None)
                self._replace(top, other, None)
                y, sized = origin[1] + part_y, joined
                self.place(y, sized)
                break
            else:
                return

    def _glyph_cells(self, text: str, style: Style, available: int) -> list[Cell]:
        """Grapheme clusters as cells, as many as fit."""
        cells: list[Cell] = []
        for cluster in iter_graphemes(text):
            width = self.width_policy.grapheme_width(cluster)
            if len(cells) + width > available:
                break
            if width == 2:
                cells += [(style, WideHead(cluster)), (style, CONTINUATION)]
            elif width:
                cells.append((style, cluster))
        return cells

    def _lift_sized(self, y: int, left: int, right: int, count: int) -> list[SizedText]:
        """Before cells [left, right) of row y move `count` columns (right when positive), those
        pushed past either end lost: erase the sized text the move tears, and lift off the one-row
        text that moves whole, moved, to land again after (kitty's ICH and DCH)."""
        lifted = []
        for band in self.bands[y]:
            sized = band.placement
            if not isinstance(sized, SizedText):
                continue
            start, end = sized.column, sized.column + sized.columns
            if end <= left or start >= right:
                continue
            if sized.rows == 1 and left <= min(start, start + count) and max(end, end + count) <= right:
                self._replace(y, sized, None)
                lifted.append(replace(sized, column=start + count))
            else:
                self._unsize(y - band.row, sized)
        return lifted

    def shift(self, y: int, left: int, right: int, columns: int, style: Style = PLAIN) -> None:
        """Shift the cells left..right of row y `columns` places, left when positive; blanks in `style` fill in."""
        span = right - left + 1
        n = min(abs(columns), span)
        lifted = self._lift_sized(y, left, right + 1, -n if columns > 0 else n)
        blank = (style, " ")
        segment = self.grid[y][left : right + 1]
        cells = segment[n:] + [blank] * n if columns > 0 else [blank] * n + segment[: span - n]
        self.replace_cells(left, y, cells, style)
        for sized in lifted:
            self.place(y, sized)

    def _replace(self, top: int, old: Placement, new: Placement | None) -> None:
        """Put `new` in place of `old` on every row of the page it covers; None takes it off."""
        for row in range(max(top, 0), min(top + old.rows, self.height)):
            self.bands[row] = tuple(
                Band(new, band.row) if band.placement is old else band
                for band in self.bands[row]
                if band.placement is not old or new is not None
            )

    def repaint(self, colours: Sequence[RGB]) -> None:
        """Paint the images whose pixels are colour map entries in the map's new colours."""
        placements = {
            band.placement
            for bands in self.bands
            for band in bands
            if isinstance(band.placement, Placement) and band.placement.image.entries is not None
        }
        self.swap({placement: placement.repaint(colours) for placement in placements})

    def swap(self, placements: dict[Placement, Placement]) -> None:
        """Put each new image in place of its old one, wherever the old one is."""
        for y, bands in enumerate(self.bands):
            if any(band.placement in placements for band in bands):
                self.bands[y] = tuple(Band(placements.get(band.placement, band.placement), band.row) for band in bands)
                self._touch_row(y)

    def reset_bands(self) -> None:
        """Take every image and sized text off the page (RIS)."""
        self.bands = [()] * self.height
        self.tall_text = False
        self._touch_page()

    def line(self, y: int) -> Line:
        """A detached copy of row y."""
        return Line(tuple(self.grid[y]), self.wrapped_lines[y], self.line_attributes[y], self.bands[y], self.marks[y])

    def place_mark(self, x: int, y: int, mark: Mark) -> None:
        """Keep a mark at a cell; one of the same kind already there (a prompt drawn again) gives way."""
        kept = [(column, old) for column, old in self.marks[y] if (column, old.kind) != (x, mark.kind)]
        self.marks[y] = tuple(sorted([*kept, (x, mark)], key=itemgetter(0)))
        self._touch_row(y)

    def _unmark(self, y: int, left: int, right: int) -> None:
        """Erasing [left, right) of a row takes away the marks made there."""
        if self.marks[y]:
            self.marks[y] = tuple((x, mark) for x, mark in self.marks[y] if not left <= x < right)

    def get_content(self) -> list[list[Cell]]:
        """Get the page's content as a 2D grid."""
        return [row[:] for row in self.grid]

    def get_cell(self, x: int, y: int) -> Cell:
        """Get the cell at a position; outside the grid reads as blank.

        A read boundary: the chrome pulls this for hover and link arbitration
        and may still be holding coordinates from before a resize.
        """
        if 0 <= y < self.height and 0 <= x < self.width:
            return self.grid[y][x]
        return _BLANK

    def set_cell(self, x: int, y: int, char: str, style: Style = PLAIN) -> None:
        """Set the cell at (x, y) to the first character of `char`."""
        if not char:  # writing nothing writes nothing
            return
        self.set(x, y, char[0], style)

    def set(self, x: int, y: int, text: str, style: Style = PLAIN) -> None:
        """Set text at position, overwriting existing content."""
        if not text:  # writing nothing writes nothing
            return
        cells = self._text_cells(text, style, self.width - x)
        if not cells:
            # A wide character cannot be represented in the final column.
            self._erase_range(self.grid[y], x, x + 1, style)
            self._uncover(y, x, x + 1)
            self._touch_row(y)
            return

        end = x + len(cells)
        row = self.grid[y]
        self._prepare_overwrite(row, x, end, style)
        self.row_gen[y] = self.generation
        if self.bands[y]:
            self._uncover(y, x, end)
        if len(cells) == 1:  # single cell (the common case for TUI repaints)
            row[x] = cells[0]
            return
        row[x:end] = cells

    def write_glyph(
        self,
        x: int,
        y: int,
        text: str,
        cell_width: int,
        style: Style = PLAIN,
        *,
        insert: bool = False,
        right: int | None = None,
    ) -> None:
        """Write one already-segmented glyph, one or two cells wide, as a unit that fits left of `right`."""
        cells = [(style, WideHead(text)), (style, CONTINUATION)] if cell_width == 2 else [(style, text)]
        if insert:
            self._insert_cells(x, y, cells, style, self.width if right is None else min(right, self.width))
            return
        row = self.grid[y]
        end = x + cell_width
        self._prepare_overwrite(row, x, end, style)
        row[x:end] = cells
        self._uncover(y, x, end)
        self._touch_row(y)

    def remove_glyph(
        self,
        x: int,
        y: int,
        cell_width: int,
        style: Style,
        *,
        inserted: bool = False,
        right: int | None = None,
        restore_start: int = 0,
        restore_cells: tuple[Cell, ...] = (),
        insert_restore: tuple[Cell, ...] = (),
    ) -> None:
        """Take back a glyph written speculatively, leaving the row as it was before.

        An inserted glyph closes its gap and gets back the cells it pushed past `right`
        (`insert_restore`); an overwriting one puts back the cells it displaced
        (`restore_cells`, from `restore_start`), or failing those leaves a blank.
        """
        limit = self.width if right is None else min(right, self.width)
        row = self.grid[y]
        if inserted:
            segment = row[x:limit]
            del segment[:cell_width]
            segment.extend(insert_restore[-cell_width:])
            segment.extend([_BLANK] * (limit - x - len(segment)))
            row[x:limit] = segment[: limit - x]
            self.normalize_row(y, style)
        elif restore_cells:
            row[restore_start : restore_start + len(restore_cells)] = restore_cells
            self.normalize_row(y, style)
        else:
            self._erase_range(row, x, x + cell_width, style)
        self._touch_row(y)

    def insert(self, x: int, y: int, text: str, style: Style = PLAIN, *, right: int | None = None) -> None:
        """Insert text at position, shifting existing content right."""
        limit = self.width if right is None else min(right, self.width)
        if x >= limit or not text:  # nothing to insert, or nowhere to insert it
            return
        cells = self._text_cells(text, style, limit - x)
        if cells:
            self._insert_cells(x, y, cells, style, limit)

    def _insert_cells(self, x: int, y: int, cells: list[Cell], style: Style, limit: int) -> None:
        """Insert cells at x, pushing what is there right and off the end at `limit`."""
        lifted = self._lift_sized(y, x, limit, len(cells)) if self.bands[y] else ()
        row = self.grid[y]
        if row[x][1] == CONTINUATION:
            self._clear_glyph(row, x, style)
        row[x:limit] = (cells + row[x:limit])[: limit - x]
        self.normalize_row(y, style)
        self._touch_row(y)
        for sized in lifted:
            self.place(y, sized)

    def delete(self, x: int, y: int, count: int = 1) -> None:
        """Delete characters at position."""
        if x >= self.width or count <= 0:  # deleting nothing, or past the end
            return
        lifted = self._lift_sized(y, x, self.width, -count) if self.bands[y] else ()
        row = self.grid[y]
        end_pos = min(x + count, len(row))
        style = PLAIN
        if row[x][1] == CONTINUATION:
            self._clear_glyph(row, x, style)
        if end_pos < len(row) and row[end_pos][1] == CONTINUATION:
            self._clear_glyph(row, end_pos, style)
        new_row = row[:x] + row[end_pos:]
        new_row.extend([_BLANK] * (self.width - len(new_row)))
        self.grid[y] = new_row
        self.normalize_row(y)
        self._touch_row(y)
        for sized in lifted:
            self.place(y, sized)

    def clear_region(self, x1: int, y1: int, x2: int, y2: int, style: Style = PLAIN) -> None:
        """Clear a rectangular region."""
        left, right = max(0, x1), min(self.width, x2 + 1)
        if right <= left:
            return
        g = self.generation
        for y in range(max(0, y1), min(self.height, y2 + 1)):
            self._erase_range(self.grid[y], left, right, style)
            self._uncover(y, left, right)
            self.row_gen[y] = g

    def clear_line(
        self, y: int, mode: int = constants.ERASE_FROM_CURSOR_TO_END, cursor_x: int = 0, style: Style = PLAIN
    ) -> None:
        """Clear line content."""
        self._touch_row(y)
        if mode == constants.ERASE_FROM_CURSOR_TO_END:
            if cursor_x < self.width:
                self._erase_range(self.grid[y], cursor_x, self.width, style)
                self._uncover(y, cursor_x, self.width)
                self._unmark(y, cursor_x, self.width)
        elif mode == constants.ERASE_FROM_START_TO_CURSOR:
            n = min(cursor_x + 1, self.width)
            self._erase_range(self.grid[y], 0, n, style)
            self._uncover(y, 0, n)
            self._unmark(y, 0, n)
        elif mode == constants.ERASE_ALL:
            self.grid[y] = self._blank_row(style=style)
            self.wrapped_lines[y] = False
            self._uncover(y, 0, self.width)
            self.marks[y] = ()

    def scroll(
        self,
        top: int,
        bottom: int,
        count: int,
        *,
        left: int = 0,
        right: int | None = None,
        style: Style = PLAIN,
    ) -> None:
        """Scroll the rectangle of rows top..bottom, columns left..right, by `count` rows.

        Up when `count` is positive, down when negative; the rows brought in are blank in
        `style`. Across the page's full width whole rows move, taking their line attribute,
        wrap flag and images with them. A narrower rectangle moves only its cells: a
        row-wide DECDWL/DECDHL attribute or image band cannot move without the cells beside
        it, and a wide glyph cut by its edge leaves a blank rather than half of itself.
        """
        right = self.width - 1 if right is None else right
        n = min(abs(count), bottom - top + 1)
        shift = n if count > 0 else -n
        blank = _blank(style)
        if left == 0 and right == self.width - 1:
            if self.tall_text:
                self._tear(top, bottom, shift)
            _scroll_lines(self.grid, top, bottom, shift, [[blank] * self.width for _ in range(n)])
            _scroll_lines(self.line_attributes, top, bottom, shift, [constants.LINE_SINGLE] * n)
            _scroll_lines(self.wrapped_lines, top, bottom, shift, [False] * n)
            _scroll_lines(self.bands, top, bottom, shift, [()] * n)
            _scroll_lines(self.marks, top, bottom, shift, [()] * n)
            self._touch_scrolled(top, bottom, shift)
            return

        end = right + 1
        for y in range(top, bottom + 1):  # sized text cannot move with part of its rows' cells
            for band in self.bands[y]:
                if isinstance(band.placement, SizedText) and band.placement.column < end:
                    if left < band.placement.column + band.placement.columns:
                        self._unsize(y - band.row, band.placement)
        # Copy towards the moving edge first, so each source row is read before it is overwritten.
        targets = range(top, bottom + 1 - n) if shift > 0 else range(bottom, top + n - 1, -1)
        for y in targets:
            cells = self.grid[y + shift][left:end]
            if cells[0][1] == CONTINUATION:
                cells[0] = blank
            if isinstance(cells[-1][1], WideHead):
                cells[-1] = blank
            row = self.grid[y]
            self._prepare_overwrite(row, left, end, style)
            row[left:end] = cells
        for y in range(bottom + 1 - n, bottom + 1) if shift > 0 else range(top, top + n):
            self._erase_range(self.grid[y], left, end, style)
        _scroll_lines(self.wrapped_lines, top, bottom, shift, [False] * n)
        self._touch_rows(top, bottom)

    def _tear(self, top: int, bottom: int, shift: int) -> None:
        """Before rows top..bottom move `shift` up (down when negative): take away the sized text the
        move would tear, rows of it moving and rows not, or rows of it lost while the rest stays, but
        at the page's edge, where it goes partly off the page as it would scroll (kitty)."""
        lost = range(top, top + shift) if shift > 0 else range(bottom + 1 + shift, bottom + 1)
        at_edge = top == 0 if shift > 0 else bottom == self.height - 1
        seen = set()
        for y in range(top, bottom + 1):
            for band in self.bands[y]:
                sized, first = band.placement, y - band.row
                if not isinstance(sized, SizedText) or sized.rows == 1 or id(sized) in seen:
                    continue
                seen.add(id(sized))
                rows = range(max(first, 0), min(first + sized.rows, self.height))
                inside = top <= rows.start and rows.stop - 1 <= bottom and (first >= 0 or shift > 0)
                cut = lost.start < rows.stop and rows.start < lost.stop
                if not inside or (cut and not at_edge and not (lost.start <= rows.start and rows.stop <= lost.stop)):
                    self._unsize(first, sized)

    def take_sized(self, top: int, bottom: int) -> None:
        """Take away the sized text with any of its rows in top..bottom (deleted lines, in kitty)."""
        for y in range(max(top, 0), min(bottom + 1, self.height)):
            for band in self.bands[y]:
                if isinstance(band.placement, SizedText):
                    self._unsize(y - band.row, band.placement)

    def _cut_sized(self, width: int) -> None:
        """Take away the sized text a page `width` wide would cut."""
        for y in range(self.height) if width < self.width else ():
            for band in self.bands[y]:
                sized = band.placement
                if isinstance(sized, SizedText) and sized.column + sized.columns > width:
                    self._unsize(y - band.row, sized)

    def resize(self, width: int, height: int) -> None:
        """Resize the page to new dimensions."""
        self._cut_sized(width)
        # Adjust number of rows
        if len(self.grid) < height:
            # Add new rows
            for _ in range(height - len(self.grid)):
                self.grid.append(self._blank_row(width))
            self.line_attributes.extend([constants.LINE_SINGLE] * (height - len(self.line_attributes)))
            self.wrapped_lines.extend([False] * (height - len(self.wrapped_lines)))
            self.bands.extend([()] * (height - len(self.bands)))
            self.marks.extend([()] * (height - len(self.marks)))
        elif len(self.grid) > height:
            # Remove excess rows
            self.grid = self.grid[:height]
            self.line_attributes = self.line_attributes[:height]
            self.wrapped_lines = self.wrapped_lines[:height]
            self.bands = self.bands[:height]
            self.marks = self.marks[:height]

        # Adjust width of each row
        for y in range(len(self.grid)):
            row = self.grid[y]
            if len(row) < width:
                # Extend row
                row.extend([_BLANK] * (width - len(row)))
            elif len(row) > width:
                # If the first discarded cell is a continuation, its head
                # would otherwise be stranded at the new right edge.
                if width > 0 and row[width][1] == CONTINUATION:
                    row[width - 1] = _BLANK
                # Truncate row
                self.grid[y] = row[:width]

        # Update dimensions
        self.width = width
        self.height = height

        # Every row is suspect after a reshape.
        self.row_gen = [0] * height
        self._touch_page()

    def reflow(self, width: int, height: int, cursor: tuple[int, int]) -> tuple[tuple[int, int], list[Line]]:
        """Re-wrap the page's soft-wrapped lines to a new width; return where the cursor goes,
        and the rows cut from the top to make it fit, oldest first.

        A logical line is a run of rows joined by their wrap flags. Each is cut into rows of the
        new width, never splitting a wide character, and every row but its last wraps. Trailing
        blanks are dropped, except up to the cursor. Rows past the new height go: blank rows below
        the cursor first, then rows at the top (no further than the cursor's), then at the bottom.
        A line with an image on any of its rows keeps its rows as they are, cut at the new width.
        A mark stays on its cell, or as far past the line's end as it was.
        """
        cursor_x, cursor_y = cursor
        self._cut_sized(width)
        blank = _BLANK
        lines: list[list[Cell]] = []
        held: list[range | None] = []  # per logical line, the rows it keeps when it holds an image
        cells: list[Cell] = []
        first = 0  # the logical line's first row
        cursor_at: tuple[int, int] | None = None  # (logical line, cell offset)
        marked: dict[tuple[int, int], list[Mark]] = {}  # (logical line, cell offset) -> its marks
        for y in range(self.height):
            if y == cursor_y:
                cursor_at = (len(lines), len(cells) + cursor_x)
            for x, mark in self.marks[y]:
                marked.setdefault((len(lines), len(cells) + x), []).append(mark)
            cells.extend(self.grid[y])
            if not self.wrapped_lines[y] or y == self.height - 1:
                keep = cursor_at[1] + 1 if cursor_at and cursor_at[0] == len(lines) else 0
                while len(cells) > keep and cells[-1] == blank:
                    cells.pop()
                lines.append(cells)
                held.append(range(first, y + 1) if any(self.bands[first : y + 1]) else None)
                cells, first = [], y + 1

        rows: list[list[Cell]] = []
        wrapped: list[bool] = []
        bands: list[tuple[Band, ...]] = []
        marks: list[list[tuple[int, Mark]]] = []
        new_cursor = (0, 0)  # (row, column)
        for index, line in enumerate(lines):
            start = len(rows)
            if held[index]:
                for y in held[index]:
                    row = self.grid[y][:width]
                    if width < self.width and self.grid[y][width][1] == CONTINUATION:
                        row[-1] = blank  # a wide glyph cut by the new edge
                    rows.append(row + [blank] * (width - len(row)))
                    wrapped.append(self.wrapped_lines[y])
                    bands.append(self.bands[y])
                    marks.append([(min(x, width - 1), mark) for x, mark in self.marks[y]])
                if cursor_at and cursor_at[0] == index:
                    within, column = divmod(cursor_at[1], self.width)
                    new_cursor = (start + within, min(column, width - 1))
                continue
            row: list[Cell] = []
            row_marks: list[tuple[int, Mark]] = []
            for offset, cell in enumerate(line):
                if cell[1] == CONTINUATION and row:  # a wide glyph's tail stays with its head
                    row.append(cell)
                else:
                    size = 2 if line[offset + 1 : offset + 2] and line[offset + 1][1] == CONTINUATION else 1
                    if len(row) + size > width:
                        rows.append(row + [blank] * (width - len(row)))
                        marks.append(row_marks)
                        row, row_marks = [], []
                    row.append(cell)
                if (index, offset) == cursor_at:
                    new_cursor = (len(rows), len(row) - 1)
                row_marks += [(len(row) - 1, mark) for mark in marked.get((index, offset), ())]
            for (at, offset), past in marked.items():  # marks past the line's last cell
                if at == index and offset >= len(line):
                    row_marks += [(min(len(row) + offset - len(line), width - 1), mark) for mark in past]
            rows.append(row + [blank] * (width - len(row)))
            marks.append(row_marks)
            wrapped += [True] * (len(rows) - start - 1) + [False]
            bands += [()] * (len(rows) - start)

        # Too many rows: blank ones below the cursor go first, then rows at the top.
        while (
            len(rows) > height
            and len(rows) - 1 > new_cursor[0]
            and not bands[-1]
            and not marks[-1]
            and all(cell == blank for cell in rows[-1])
        ):
            rows.pop()
            wrapped.pop()
            bands.pop()
            marks.pop()
        top = max(0, min(len(rows) - height, new_cursor[0]))
        kept = [tuple(sorted(row_marks, key=itemgetter(0))) for row_marks in marks]
        cut = [
            Line(tuple(row), wrap, bands=row_bands, marks=row_marks)
            for row, wrap, row_bands, row_marks in zip(rows[:top], wrapped, bands, kept)
        ]
        rows, wrapped, bands = rows[top : top + height], wrapped[top : top + height], bands[top : top + height]
        kept = kept[top : top + height]
        rows += [self._blank_row(width) for _ in range(height - len(rows))]
        wrapped += [False] * (height - len(wrapped))
        bands += [()] * (height - len(bands))
        kept += [()] * (height - len(kept))
        self.grid, self.wrapped_lines, self.bands, self.marks = rows, wrapped, bands, kept
        self.line_attributes = [constants.LINE_SINGLE] * height
        self.width, self.height = width, height
        self.row_gen = [0] * height
        self._touch_page()
        return (min(new_cursor[1], width - 1), min(new_cursor[0] - top, height - 1)), cut

    def link_extent(self, x: int, y: int) -> tuple | None:
        """The contiguous same-link run containing (x, y) on its row.

        Returns (uri, link_id, x0, x1) with an inclusive column span, or None
        if the cell isn't a link. Segments split across rows share a link_id;
        grouping those into one hover is the chrome's job.
        """
        if not (0 <= y < self.height and 0 <= x < self.width):
            return None
        row = self.grid[y]
        style = row[x][0]
        uri = style.hyperlink
        if uri is None:
            return None
        key = (uri, style.hyperlink_id)
        x0 = x
        while x0 > 0 and (row[x0 - 1][0].hyperlink, row[x0 - 1][0].hyperlink_id) == key:
            x0 -= 1
        x1 = x
        while x1 + 1 < self.width and (row[x1 + 1][0].hyperlink, row[x1 + 1][0].hyperlink_id) == key:
            x1 += 1
        return (uri, style.hyperlink_id, x0, x1)

    def get_line_text(self, y: int) -> str:
        """Get logical text, omitting width-2 continuation markers.

        A read boundary: a row outside the grid reads as the empty string.
        """
        if 0 <= y < self.height:
            return "".join(cell[1] for cell in self.grid[y])
        return ""

    def get_line(self, y: int, width: int = None) -> str:
        """Get full ANSI sequence for a line — a pure read of video memory.

        No cursor or pointer is composited in; those are chrome concerns,
        rendered by the terminal from the board's registers.
        """
        if not (0 <= y < self.height):
            return ""
        return render_cells(self.grid[y], self.width if width is None else width)


def _scroll_lines(lines: list, top: int, bottom: int, count: int, fresh: list) -> None:
    """Move lines[top..bottom] by `count` (up when positive), the vacated end taking `fresh`."""
    if count > 0:
        del lines[top : top + count]
        lines[bottom + 1 - count : bottom + 1 - count] = fresh
    else:
        del lines[bottom + 1 + count : bottom + 1]
        lines[top:top] = fresh


def render_cells(row: Sequence[Cell], width: int) -> str:
    """A row of cells as ANSI text exactly `width` columns wide, ending in the default style.

    One style transition per run of a style, not per cell; a continuation is the empty string,
    so joining a run's characters drops it.
    """
    cells = row[:width]
    # An explicit width may cut before a continuation that lies outside the requested
    # pane. Render a blank rather than letting the wide glyph spill over its boundary.
    if width < len(row) and row[width][1] == CONTINUATION:
        cells = [*cells[:-1], (cells[-1][0], " ")]
    parts = []
    current = PLAIN
    for style, run in groupby(cells, itemgetter(0)):
        parts.append(current.diff(style))
        parts.append("".join(map(itemgetter(1), run)))
        current = style
    if len(cells) < width:
        parts.append(current.diff(PLAIN))
        parts.append(" " * (width - len(cells)))
        current = PLAIN
    # Always end with a reset to prevent bleeding to next line
    parts.append(current.diff(PLAIN))
    return "".join(parts)
