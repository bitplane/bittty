"""Images in video memory: pixels, where they are placed, and the bands that carry them on rows.

Every graphics protocol decodes into these, and every terminal (chrome) draws from them, so
neither end knows the other's protocol. An image is placed against an anchor cell; each row it
covers holds a band naming the placement and which of its cell rows that is, so the image moves
with its rows as they scroll, into history and out of it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from .palette import RGB

NO_ENTRY = 255  # a pixel of entries that nothing drew: clear


@dataclass(frozen=True, slots=True, eq=False)
class Image:
    """Pixels: `width` x `height`, row-major RGBA, eight bits a channel.

    On a terminal whose pixels are entries in a colour map, as a VT340's are, `entries` holds
    each pixel's entry, a byte, so the image can be painted again when the map changes.
    """

    width: int
    height: int
    rgba: bytes
    entries: bytes | None = None

    @classmethod
    def painted(cls, width: int, height: int, entries: bytes, colours: Sequence[RGB]) -> Image:
        """An image of colour map entries in the map's colours; NO_ENTRY is clear."""
        rgba = bytearray(len(entries) * 4)
        for channel, values in enumerate((*zip(*colours), (255,) * len(colours))):
            rgba[channel::4] = entries.translate(bytes(values).ljust(256, b"\0"))
        return cls(width, height, bytes(rgba), entries)

    def repaint(self, colours: Sequence[RGB]) -> Image:
        """The image in a colour map's new colours; one of plain colours stays as it is."""
        return self if self.entries is None else Image.painted(self.width, self.height, self.entries, colours)

    def below(self, rows: int) -> Image:
        """The image less its top `rows` rows."""
        start = rows * self.width
        entries = None if self.entries is None else self.entries[start:]
        return Image(self.width, max(self.height - rows, 0), self.rgba[start * 4 :], entries)


@dataclass(frozen=True, slots=True, eq=False)
class Placement:
    """An image placed with its top left at the top left of a cell in `column`, laid out on
    cells `cell` pixels (width, height) in size: the cells it reaches are the ones it covers.
    `erased` are the cells of it, (column, row) from its top left, that text has taken back."""

    image: Image
    column: int
    cell: tuple[int, int]
    erased: frozenset[tuple[int, int]] = frozenset()

    @property
    def columns(self) -> int:
        return -(-self.image.width // self.cell[0])

    @property
    def rows(self) -> int:
        return -(-self.image.height // self.cell[1])

    def repaint(self, colours: Sequence[RGB]) -> Placement:
        """The placement with its image in a colour map's new colours."""
        return replace(self, image=self.image.repaint(colours))

    def erase(self, cells: set[tuple[int, int]]) -> Placement | None:
        """The placement with these cells taken out of it, or None when none of it is left."""
        erased = self.erased | cells
        return None if len(erased) >= self.columns * self.rows else replace(self, erased=erased)


@dataclass(frozen=True, slots=True)
class Band:
    """The part of a placement on one row: its cell row `row`, counting from 0 at the top."""

    placement: Placement
    row: int
