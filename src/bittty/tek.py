"""The Tektronix 4014: a terminal that draws with a beam on a storage tube.

A storage tube keeps whatever the beam writes on it glowing until the whole screen is erased
(PAGE), so a 4014 needed no display memory and could draw detail no raster terminal of 1974
could hold. Plots were sent as vectors between addresses on a 4096 x 3072 grid, its origin at
the bottom left; text was written where the beam was, in four sizes. xterm emulates one in a
window of its own (mode 38), and gnuplot still drives it (``set terminal tek40xx``).

What the tube holds is a list of what was drawn on it, in order: `Vector` and `Lettering`, in
the tube's own units. A terminal (chrome) scales them to whatever it shows them on.
"""

from __future__ import annotations

from dataclasses import dataclass

WIDTH, HEIGHT = 4096, 3072  # the addressable screen, in tube units; y counts up from the bottom


@dataclass(frozen=True)
class CharacterSize:
    """One of the 4014's character sizes, in tube units, and how many fit across and down."""

    width: int
    height: int
    per_line: int
    lines: int

    @property
    def home(self) -> int:
        """The baseline of the top line: where the cursor goes after PAGE."""
        return (self.lines - 1) * self.height


# ESC 8, 9, : and ; select them (xterm's Tekproc.c, TekChar).
SIZES = (CharacterSize(56, 88, 74, 35), CharacterSize(51, 82, 81, 38), CharacterSize(34, 53, 121, 58),
         CharacterSize(31, 48, 133, 64))  # fmt: skip

# The line types ESC ` a b c d select: solid, then each pattern's runs, on and off, as xterm draws
# them in pixels (Tekproc.c, dashes).
SOLID, DOTTED, DOT_DASHED, SHORT_DASHED, LONG_DASHED = range(5)
DASHES = {DOTTED: (3, 1), DOT_DASHED: (3, 4, 3, 1), SHORT_DASHED: (4, 4), LONG_DASHED: (4, 7)}


@dataclass(frozen=True)
class Vector:
    """A line the beam drew from (x0, y0) to (x1, y1); a point is a vector of no length."""

    x0: int
    y0: int
    x1: int
    y1: int
    line_type: int = SOLID


@dataclass(frozen=True)
class Lettering:
    """Text written in alpha mode, its first character's bottom left at (x, y), in one of SIZES."""

    x: int
    y: int
    size: int
    text: str
