"""A style's colours as a venue shows them.

The board keeps whatever colours the child asked for, symbolically. A terminal (chrome) on a
truecolor venue draws them as the board's palette says (`in_palette`): every colour in RGB,
text without colours in the palette's roles, and blinking and the cursor through the palette's
partners where it has them. On a venue of fewer colours it leaves them symbolic and paints the
nearest it has: an RGB colour becomes the nearest of the 256-colour cube and greys (never 0-15,
whose colours are the venue's own to choose), or of the 16 ANSI colours as xterm draws them by
default; monochrome drops colour and keeps every other attribute.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import TYPE_CHECKING

from ..palette import RGB, XTERM_16, build_256
from ..style import Color, Style
from ..video import Cell

if TYPE_CHECKING:
    from ..devices.palette import PaletteDevice

# The depths a venue may have that are short of truecolor.
REDUCED = frozenset({"256", "16", "monochrome"})
_TABLE = build_256(XTERM_16)


def _nearest(rgb: RGB, indexes: range) -> int:
    r, g, b = rgb
    return min(indexes, key=lambda i: (_TABLE[i][0] - r) ** 2 + (_TABLE[i][1] - g) ** 2 + (_TABLE[i][2] - b) ** 2)


@lru_cache(maxsize=4096)
def _color(color: Color | None, depth: str) -> Color | None:
    """A colour brought within 256 or 16 colours."""
    if color is None or color.mode == "default":
        return color
    if depth == "256":
        return color if color.mode == "indexed" else Color("indexed", _nearest(color.value, range(16, 256)))
    if color.mode == "indexed" and color.value < 16:
        return color
    rgb = _TABLE[color.value] if color.mode == "indexed" else color.value
    return Color("indexed", _nearest(rgb, range(16)))


@lru_cache(maxsize=4096)
def reduce_style(style: Style, depth: str) -> Style:
    """A style with its colours brought within a depth in REDUCED."""
    if depth == "monochrome":
        return style.replace(fg=None, bg=None, underline_color=None)
    underline = None if depth == "16" else _color(style.underline_color, depth)  # SGR 58 has no 16-colour form
    return style.replace(fg=_color(style.fg, depth), bg=_color(style.bg, depth), underline_color=underline)


def reduce_cells(cells: Sequence[Cell], depth: str) -> list[Cell]:
    """A row of cells in colours a depth in REDUCED has."""
    return [(reduce_style(style, depth), char) for style, char in cells]


# xterm's special colours draw text that has no colours of its own, the first that applies
# (xterm.h, MapToColorMode): blink's, bold's, underline's, then italic's.
_ATTRIBUTE_COLOURS = ("blink", "bold", "underline", "italic")


def in_palette(
    style: Style, palette: PaletteDevice, partnered: bool = False, reverse_screen: bool = False, blinks: bool = False
) -> Style:
    """A style with its colours as the palette draws them, in RGB.

    Text with no colours of its own is drawn in the roles: the foreground, or an attribute's
    special colour where it is enabled, on the background, which a reversed screen (DECSCNM)
    swaps. `partnered` draws each entry's partner (see `PaletteDevice.partners`), for
    blinking text's other phase and the cursor. `blinks` says the chrome blinks the text
    itself, so the venue must not. Not yet done: xterm's reverse colour (OSC 5 ; 3, colorRV),
    which it draws as reversed text's background.
    """
    fg, bg = palette.resolve(style.fg, partnered), palette.resolve(style.bg, partnered)
    if fg is None and bg is None:
        for role in _ATTRIBUTE_COLOURS:
            if (
                getattr(style, role)
                and palette.enabled[role]
                and (colour := palette.colour(role, partnered)) is not None
            ):
                fg = colour
                break
    foreground, background = palette.colour("foreground", partnered), palette.colour("background", partnered)
    if reverse_screen:
        foreground, background = background, foreground
    fg, bg = fg or foreground, bg or background
    if style.reverse:
        fg, bg = bg, fg
    underline = palette.resolve(style.underline_color, partnered)
    return style.replace(
        fg=Color("rgb", fg),
        bg=Color("rgb", bg),
        reverse=False,
        blink=False if blinks else style.blink,
        underline_color=None if underline is None else Color("rgb", underline),
    )
