"""The linux console's character attributes, as drivers/tty/vt/vt.c keeps them.

A cell of VGA text is a character and an attribute byte: four bits of foreground (three of
hue and one of intensity), three of background and a blink bit. vt.c keeps a state for the
host to change (csi_m reads SGR into it) and folds it into that byte as it writes
(build_attr), so all the state can show is 16 foreground colours, 8 background ones and
blink. Bold is the intensity bit, and the state has no room for more than 8 hues.

Colours here are SGR's colour numbers. vt.c's color_table turns them into VGA's by
permuting the three hue bits and leaving bit 3 alone. Every step below either flips bit 3
or moves whole hues, so it comes out the same in either numbering.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from .linux_charsets import FONT, PLACES
from ..style import Color, Style

if TYPE_CHECKING:
    from ..model import VgaAttributes

_NPAR = 16  # vt.c's parameter buffer: a seventeenth parameter sends the control to csi-ignore
_SUBPARAMETER_HEADS = (38, 48, 58)  # after one of these, ':' separates (ESgetsubpars)
_DEFAULT_FG, _DEFAULT_BG = 7, 0  # the power-on vc_def_color: written as no colour at all
# The cursor type's bits (console_struct.h) that turn on the software cursor and qualify it.
CUR_SW, CUR_ALWAYS_BG, CUR_INVERT_FG_BG = 0x10, 0x20, 0x40


def _rgb_from_256(index: int) -> tuple[int, int, int]:
    """vt.c rgb_from_256: an xterm colour number as the RGB it stands for."""
    if index < 8:
        return tuple(0xAA if index & bit else 0 for bit in (1, 2, 4))
    if index < 16:
        return tuple(0xFF if index & bit else 0x55 for bit in (1, 2, 4))
    if index < 232:
        index -= 16
        return (index // 36 * 255 // 6, index // 6 % 6 * 255 // 6, index % 6 * 255 // 6)
    grey = (index * 10 - 2312) & 0xFF  # the grey ramp, truncated to a byte past 255 as in C
    return (grey, grey, grey)


def _foreground(rgb: tuple[int, int, int]) -> tuple[int, bool]:
    """vt.c rgb_foreground: the hue of the channels past half the brightest, and whether it is bold."""
    top = max(rgb)
    hue = sum(bit for channel, bit in zip(rgb, (1, 2, 4)) if channel > top // 2)
    if hue == 7 and top <= 0x55:
        return 0, True  # a dark grey is black made bright
    return hue, top > 0xAA


def _background(rgb: tuple[int, int, int]) -> int:
    """vt.c rgb_background: each channel's top bit, erring on the dark side."""
    return sum(bit for channel, bit in zip(rgb, (1, 2, 4)) if channel & 0x80)


def _parameters(raw: str) -> list[int] | None:
    """The parameters as vt.c's ESgetpars reads them, or None for a control it ignores."""
    body = raw[2:-1] if raw.startswith("\x1b[") else raw[1:-1]
    parameters, subparameters = [0], False
    for char in body:
        if "0" <= char <= "9":
            parameters[-1] = parameters[-1] * 10 + ord(char) - 48
        elif char == ";" or (char == ":" and (subparameters or parameters[-1] in _SUBPARAMETER_HEADS)):
            subparameters |= char == ":"
            if len(parameters) == _NPAR:
                return None
            parameters.append(0)
        else:
            return None  # ':' anywhere else is in the csi-ignore range
    return parameters


def _extended(parameters: list[int], i: int) -> tuple[tuple[int, int, int] | None, int]:
    """vt.c vc_t416_color: the colour after a 38 or 48 at i, and the index of its last parameter."""
    i += 1
    if i >= len(parameters):
        return None, i
    if parameters[i] == 5 and i + 1 < len(parameters):
        return _rgb_from_256(parameters[i + 1]), i + 1
    if parameters[i] == 2 and i + 3 < len(parameters):
        return tuple(value & 0xFF for value in parameters[i + 1 : i + 4]), i + 3
    return None, i


@lru_cache(maxsize=1000)
def parse_sgr(raw: str) -> tuple[Style | None, bool, int | None]:
    """vt.c csi_m: SGR as the linux console reads it, as (change, reset) like the board's SGR, and
    the last of 10, 11 and 12, which choose the map the console reads bytes through (the charset
    device's select_font), or None.

    reset means "back to the default first". Bold and half-bright are one setting, the last
    wins; an extended colour sets it too. A control vt.c ignores is (None, False, None).
    """
    parameters = _parameters(raw)
    if parameters is None:
        return None, False, None
    change: dict = {}
    reset = False
    font = None
    i = 0
    while i < len(parameters):
        p = parameters[i]
        if p == 0:
            change, reset = {}, True
        elif p == 1:
            change.update(bold=True, dim=False)
        elif p == 2:
            change.update(bold=False, dim=True)
        elif p == 22:
            change.update(bold=False, dim=False)
        elif p in (3, 23):
            change["italic"] = p == 3
        elif p in (4, 21, 24):  # no console draws a double underline, so 21 is a single one
            change["underline"] = p != 24
        elif p in (5, 25):
            change["blink"] = p == 5
        elif p in (7, 27):
            change["reverse"] = p == 7
        elif p in (38, 48):
            rgb, i = _extended(parameters, i)
            if rgb and p == 38:
                hue, bold = _foreground(rgb)
                change.update(fg=Color("indexed", hue), bold=bold, dim=False)
            elif rgb:
                change["bg"] = Color("indexed", _background(rgb))
        elif p in (39, 49):
            change["fg" if p == 39 else "bg"] = Color("default")
        elif 30 <= p <= 37:
            change["fg"] = Color("indexed", p - 30)
        elif 90 <= p <= 97:
            change.update(fg=Color("indexed", p - 90), bold=True, dim=False)
        elif 40 <= p <= 47 or 100 <= p <= 107:  # a background has no intensity bit
            change["bg"] = Color("indexed", p % 10)
        elif p in (10, 11, 12):
            font = p
        i += 1
    return (Style(**change) if change else None), reset, font


def _index(color: Color | None, default: Color | None) -> int | None:
    """A colour as an index, the default's when unset or SGR 39/49; None for the power-on one."""
    if color is None or color.mode == "default":
        color = default
    return None if color is None else color.value


def build_attr(state: Style, default: Style, colors: VgaAttributes) -> Style:
    """vt.c build_attr, for a colour console: the state as the attribute byte, written as a Style.

    Italic, underline and half-bright swap in a colour of their own (the first that applies);
    reverse swaps the hues but not the intensity bit; blink flips the background's top bit,
    which is the blink bit; bold flips the foreground's. Nothing else reaches the screen.
    """
    fg, bg = _index(state.fg, default.fg), _index(state.bg, default.bg)
    if state.italic:
        fg = colors.italic
    elif state.underline:
        fg = colors.underline
    elif state.dim:
        fg = colors.half_bright
    fg = _DEFAULT_FG if fg is None else fg
    bg = _DEFAULT_BG if bg is None else bg
    if state.reverse:
        fg, bg = (fg & 8) | (bg & 7), (bg & 8) | (fg & 7)
    if state.blink:
        bg ^= 8
    if state.bold:
        fg ^= 8
    return _written(fg, bg, state)


def _written(fg: int, bg: int, state: Style) -> Style:
    """An attribute byte's colours as a cell's Style, the blink bit being the background's top bit,
    with what else of the state goes with the character."""
    return Style(
        fg=None if fg == _DEFAULT_FG else Color("indexed", fg),
        bg=None if bg & 7 == _DEFAULT_BG else Color("indexed", bg & 7),
        blink=True if bg & 8 else None,
        hyperlink=state.hyperlink,
        hyperlink_id=state.hyperlink_id,
        protected=state.protected,
    )


def _vga(color: int) -> int:
    """A colour number from SGR's order of hue bits (red, green, blue) to VGA's (blue, green, red), or back."""
    return (color & 0b1010) | (color & 1) << 2 | (color & 4) >> 2


def _attribute(cell: Style) -> int:
    """A cell's attribute byte, as build_attr wrote it, in VGA's numbering of the hues."""
    fg = _DEFAULT_FG if cell.fg is None else cell.fg.value
    bg = (_DEFAULT_BG if cell.bg is None else cell.bg.value) | (8 if cell.blink else 0)
    return _vga(fg) | _vga(bg) << 4


def soft_cursor(cell: Style, cursor_type: int) -> Style:
    """vt.c add_softcursor: how the software cursor draws the cell under it, a cell as build_attr wrote it.

    The cell's attribute byte is ORed with the type's third byte, then XORed with its second. Then
    CUR_ALWAYS_BG flips the background if that left it alone, and CUR_INVERT_FG_BG the foreground's
    hue if it is the background's. The bytes are in VGA's numbering of the hues.
    """
    original = _attribute(cell)
    attribute = (original | cursor_type >> 16 & 0xFF) ^ (cursor_type >> 8 & 0xFF)
    if cursor_type & CUR_ALWAYS_BG and not (original ^ attribute) & 0x70:
        attribute ^= 0x70
    if cursor_type & CUR_INVERT_FG_BG and attribute & 7 == attribute >> 4 & 7:
        attribute ^= 7
    return _written(_vga(attribute & 15), _vga(attribute >> 4), cell)


def complemented(char: str, cell: Style, mask: int) -> tuple[str, Style]:
    """vt.c complement_pos: how gpm's mouse pointer draws a cell, its screen word XORed with mask. The
    high byte XORs the attribute byte, in VGA's numbering of the hues, and the low byte the glyph's
    place in the font: a character past the font's first 256 places keeps its glyph."""
    attribute = _attribute(cell) ^ mask >> 8
    place = PLACES.get(char)
    if place is not None:
        char = FONT[place ^ mask & 0xFF]
    return char, _written(_vga(attribute & 15), _vga(attribute >> 4), cell)


def default_of(ink: Style) -> Style:
    """setterm 8: vc_def_color is the attribute byte as written, so the default is its colours,
    the blink bit kept as the background's top bit."""
    bg = (ink.bg.value if ink.bg else _DEFAULT_BG) | (8 if ink.blink else 0)
    return Style(fg=ink.fg, bg=None if bg == _DEFAULT_BG else Color("indexed", bg))


def erase_style(state: Style, default: Style) -> Style | None:
    """What erasing paints: vt.c's erase character has the background and nothing else."""
    bg = _index(state.bg, default.bg)
    return None if bg is None or bg & 7 == _DEFAULT_BG else Style(bg=Color("indexed", bg & 7))
