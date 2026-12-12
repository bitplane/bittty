"""Selection: the text a human marks on a terminal to copy, whichever venue draws it.

A selection is made over the document: the history laid out at the screen's width, then the
screen, row 0 the oldest row held. A venue that shows history above the screen numbers its
virtual height the same way, and a row keeps its number as the screen scrolls into history.
A point is (row, column), the column a boundary between cells, 0 to the width.

Text comes out as xterm gives it. Rows a line wrapped across join without a newline, a line's
trailing blanks are dropped, and a selection running past the end of a line's text takes its
newline. One starting past the end of a line's text starts on the next row, so a double click
on the blanks after a line selects nothing. A wide glyph comes out once.

A double click selects a word: a run of cells of one class, across wrapped rows. Letters,
digits and `WORD_CHARACTERS` are one class, blanks another, and every other character its
own, so `--` is a word and `-x` is two. A triple click selects a line, every row it wrapped across.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..constants import LINE_SINGLE
from ..video import CONTINUATION, Cell
from .scrollback import content_end, rows_of

if TYPE_CHECKING:
    from ..video import Video
    from .scrollback import Scrollback

Point = tuple[int, int]

CELL, WORD, LINE = "cell", "word", "line"  # what a selection's ends snap to
# The punctuation a word takes in, as Debian and Ubuntu set xterm's charClass, so a double click
# takes a whole path or URL. xterm's own table makes each of these its own class.
WORD_CHARACTERS = "!#%&+,-./:=?@_~"
_BLANK, _WORD = 32, 48  # xterm's class numbers for the two big classes


@dataclass(frozen=True, slots=True)
class Row:
    """A row of the document: its cells, the columns each takes, and whether its line goes on in the next row."""

    cells: Sequence[Cell]
    scale: int = 1
    wrapped: bool = False

    @property
    def end(self) -> int:
        """Cells up to the end of the row's text: all of them on a row its line wraps from."""
        if self.wrapped:
            return len(self.cells)
        return content_end(self.cells, "".join(char for _, char in self.cells))

    def text(self, start: int, stop: int) -> str:
        """The text between two columns, a wide glyph cut by the start whole, no further than the row's text."""
        first = start // self.scale
        if 0 < first < len(self.cells) and self.cells[first][1] == CONTINUATION:
            first -= 1
        last = min(-(-stop // self.scale), self.end)
        return "".join(char for _, char in self.cells[first:last])


class Document:
    """The rows a selection is made over: the history at the screen's width, then the screen."""

    def __init__(
        self, scrollback: Scrollback | None, page: Video, columns: int, word_characters: str = WORD_CHARACTERS
    ) -> None:
        self.scrollback = scrollback
        self.history = scrollback.width(columns) if scrollback is not None else ()
        self.page = page
        self.columns = columns
        self.word_characters = word_characters

    def __len__(self) -> int:
        return len(self.history) + self.page.height

    def __getitem__(self, row: int) -> Row:
        held = len(self.history)
        if row >= held:
            line = self.page.line(row - held)
            return Row(line.cells, 1 if line.attribute == LINE_SINGLE else 2, line.wrapped)
        number, within = self.history.line_at(row)
        line = self.scrollback.line(number)
        last = row == held - 1 and self.scrollback.open  # its tail is on the screen
        return Row(self.history[row], line.scale, last or within + 1 < rows_of(line.width, self.columns))

    # --- what a double and a triple click take --- #

    def word(self, row: int, column: int) -> tuple[Point, Point]:
        """The run of cells of one class around the cell at a column, across wrapped rows."""
        here = self._cell(row, column)
        kind = self._class(*here)
        first = last = here
        while (before := self._before(*first)) is not None and self._class(*before) == kind:
            first = before
        while (after := self._after(*last)) is not None and self._class(*after) == kind:
            last = after
        (top, left), (bottom, right) = first, last
        return (top, left * self[top].scale), (bottom, self._glyph_end(bottom, right) * self[bottom].scale)

    def line(self, row: int) -> tuple[Point, Point]:
        """Every row of the line a row is part of, to the end of its last."""
        top = bottom = row
        while top > 0 and self[top - 1].wrapped:
            top -= 1
        while bottom + 1 < len(self) and self[bottom].wrapped:
            bottom += 1
        return (top, 0), (bottom, self.columns)

    def _cell(self, row: int, column: int) -> Point:
        cells = self[row].cells
        x = min(max(column // self[row].scale, 0), len(cells) - 1)
        return row, x - 1 if x > 0 and cells[x][1] == CONTINUATION else x

    def _class(self, row: int, x: int) -> int:
        char = self[row].cells[x][1]
        if not char.strip():
            return _BLANK
        return _WORD if char[0].isalnum() or char[0] in self.word_characters else ord(char[0])

    def _glyph_end(self, row: int, x: int) -> int:
        """The cell after the glyph at x, past a wide glyph's tail."""
        cells = self[row].cells
        x += 1
        while x < len(cells) and cells[x][1] == CONTINUATION:
            x += 1
        return x

    def _after(self, row: int, x: int) -> Point | None:
        after = self._glyph_end(row, x)
        if after < len(self[row].cells):
            return row, after
        return (row + 1, 0) if row + 1 < len(self) and self[row].wrapped else None

    def _before(self, row: int, x: int) -> Point | None:
        if x == 0:
            if row == 0 or not self[row - 1].wrapped:
                return None
            row, x = row - 1, len(self[row - 1].cells)
        cells = self[row].cells
        x -= 1
        return row, x - 1 if x > 0 and cells[x][1] == CONTINUATION else x


@dataclass(frozen=True, slots=True)
class Selection:
    """The cells between two points in reading order, or the rectangle they are corners of (`block`)."""

    start: Point
    end: Point
    columns: int  # the width it was made at
    block: bool = False

    @classmethod
    def of(cls, document: Document, anchor: Point, head: Point, unit: str = CELL, block: bool = False) -> Selection:
        """From anchor to head, either way round: the cells between two column boundaries, or the
        words or lines the cells at them are in. A block's corners are boundaries, whatever the unit."""
        if block:
            (top, bottom), (left, right) = sorted((anchor[0], head[0])), sorted((anchor[1], head[1]))
            return cls((top, left), (bottom, right), document.columns, True)
        start, end = sorted((anchor, head))
        if unit == WORD:
            start, end = document.word(*start)[0], document.word(*end)[1]
        elif unit == LINE:
            start, end = document.line(start[0])[0], document.line(end[0])[1]
        return cls(start, end, document.columns)

    def span(self, row: int) -> tuple[int, int] | None:
        """The columns selected on a row, to highlight; None for none."""
        (top, left), (bottom, right) = self.start, self.end
        if not top <= row <= bottom:
            return None
        if not self.block:
            left = left if row == top else 0
            right = right if row == bottom else self.columns
        return (left, right) if left < right else None

    def text(self, document: Document) -> str:
        """The text selected, as xterm copies it."""
        (top, left), (bottom, right) = self.start, self.end
        if self.block:
            return "\n".join(document[row].text(left, right).rstrip(" ") for row in range(top, bottom + 1))
        first = document[top]
        if left >= first.end * first.scale:  # past the end of its line's text: start on the next row
            top, left = top + 1, 0
        parts = []
        for y in range(top, bottom + 1):
            row = document[y]
            stop = right if y == bottom else self.columns
            parts.append(row.text(left if y == top else 0, stop))
            if not row.wrapped and (y < bottom or stop > row.end * row.scale):
                parts.append("\n")
        return "".join(parts)

    def moved(self, rows: int) -> Selection | None:
        """The selection once the document's rows are renumbered by `rows`, as history is forgotten
        from the top; None if it all went, and cut at the top if some did."""
        (top, left), (bottom, right) = self.start, self.end
        if bottom + rows < 0:
            return None
        start = (top + rows, left) if top + rows >= 0 else (0, left if self.block else 0)
        return Selection(start, (bottom + rows, right), self.columns, self.block)
