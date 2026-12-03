"""Soft character sets: fonts the host downloads into the terminal (DECDLD, the VT220 and up).

A DEC terminal draws text from fonts in ROM. From the VT220 on it also has font RAM, the
dynamically redefinable character set (DRCS) buffer, which the host fills with a DECDLD
control string: a name for the set, where in the code table its characters start, and each
character's pixels, written as sixels:

    DCS Pfn ; Pcn ; Pe ; Pcmw ; Pss ; Pt ; Pcmh ; Pcss { Dscs  Sxbp1 ; Sxbp2 ; ... ST

A character's sixels run left to right, a column of six pixels each with the top pixel the
lowest bit; a slash starts the next six rows down, and a semicolon the next character. The
set's name (Dscs) is then designated into a G-set like any other: `ESC ( SP @` for the
recommended " @". A set named after a set in ROM ("B" for ASCII) is used in its place.

A cell on a soft character holds a code point of Unicode's Supplementary Private Use Area-B
standing for the set as loaded and the character's place in it, which the board's font memory
turns back into pixels (`DisplayPort.glyph`). As text, it is that private code point.
"""

from __future__ import annotations

from dataclasses import dataclass

FIRST = 0x100000  # the first code point of the Supplementary Private Use Area-B
SLOTS = 0xEEEE // 96  # the sets as loaded that the area holds, 96 code points each, below kitty's U+10EEEE
ERROR = "␦"  # an undefined soft character: the reversed question mark DEC terminals show


def is_soft(char: str) -> bool:
    """Whether a cell's character is a soft one (it may also be a private character a program sent)."""
    return FIRST <= ord(char[0]) < FIRST + SLOTS * 96


@dataclass(frozen=True)
class Glyph:
    """A soft character's pixels in its terminal's text cell: `rows` from the top, each `width`
    bits with the leftmost pixel the highest. A chrome scales the cell to its own."""

    width: int
    height: int
    rows: tuple[int, ...]

    def lit(self, x: int, y: int) -> bool:
        """Whether the pixel x across and y down is drawn in the text's colour."""
        return bool(self.rows[y] >> (self.width - 1 - x) & 1)


def sixel_columns(pattern: str) -> list[list[int]]:
    """A character's sixel bit pattern as its rows of six: each a list of columns, six bits from the top."""
    return [[ord(char) - 0x3F for char in group if "?" <= char <= "~"] for group in pattern.split("/")]


def draw(pattern: str, cell: tuple[int, int], box: tuple[int, int, int], stretch: bool) -> Glyph:
    """A character's pixels in a cell of `cell` (width, height): clipped to `box` (left, width,
    height) and moved right by its left; stretched from its height to the cell's when asked."""
    width, height = cell
    left, box_width, box_height = box
    rows = [0] * box_height
    for band, columns in enumerate(sixel_columns(pattern)):
        for x, sixel in enumerate(columns[: min(box_width, width - left)]):
            bit = 1 << (width - 1 - left - x)
            for y in range(band * 6, min(band * 6 + 6, box_height)):
                if sixel >> (y - band * 6) & 1:
                    rows[y] |= bit
    if stretch:
        rows = [rows[y * box_height // height] for y in range(height)]
    return Glyph(width, height, tuple(rows[:height]) + (0,) * (height - len(rows)))
