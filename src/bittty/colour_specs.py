"""Colour specs: how each terminal reads the colour a control names.

OSC 4, 10 to 19 and their kin take a colour spec, which xterm hands to Xlib's XParseColor: #rgb in
hex, rgb:r/g/b, or a name the X server looks up in rgb.txt (colour_names). Terminals not built on
Xlib copied it, each a little differently, so a spec one reads may be another's nothing, or another
colour: #abc is a0/b0/c0 to xterm and aa/bb/cc to VTE, and rgb:f/80/0 orange to xterm and nothing
to VTE or tmux. A model says which reader is its own (Model.colour_specs, READERS).

Each reader answers in 8 bits a channel, what the terminal draws: Xlib's 16 come to the screen as
their top 8, which is what xterm reports back.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from string import hexdigits

from .colour_names import X11_COLOURS
from .palette import RGB


def _hex(text: str) -> bool:
    return bool(text) and all(c in hexdigits for c in text)


def _name(spec: str) -> str | None:
    """A name as C's tolower and strcasecmp see it: ASCII, so no other character is ever a match."""
    return spec.lower() if spec.isascii() else None


# --- Xlib: XParseColor, which xterm and urxvt read with --- #


def parse_color_spec(spec: str) -> RGB | None:
    """XParseColor (libX11's ParseCol.c and LRGB.c), as xterm 407 reads it.

    #rgb, #rrggbb, #rrrgggbbb or #rrrrggggbbbb: each channel's digits are its most significant bits,
    so #abc is a0/b0/c0. rgb:r/g/b with one to four digits a channel, any case: each is scaled, so
    rgb:a/b/c is aa/bb/cc, and after the third channel's / anything goes. Otherwise a name, which the
    X server matches in any case but with its spaces as they are. Nothing is stripped: " red" is no
    colour. Not done: Xcms's other forms, rgbi: and the CIE spaces, which come out through the
    screen's colour profile (rgbi:0.5/0.5/0.5 is c1/bb/bb under Xvfb); they read as nothing.
    """
    if spec.startswith("#"):
        digits = spec[1:]
        if len(digits) not in (3, 6, 9, 12) or not _hex(digits):
            return None
        n = len(digits) // 3
        return tuple(int(digits[i * n : i * n + n], 16) << 16 - 4 * n >> 8 for i in range(3))
    prefix, colon, value = spec.partition(":")
    if colon:
        fields = value.split("/")[:3]
        if prefix.lower() != "rgb" or len(fields) < 3 or not all(len(f) <= 4 and _hex(f) for f in fields):
            return None
        return tuple(int(f, 16) * 0xFFFF // ((1 << 4 * len(f)) - 1) >> 8 for f in fields)
    name = _name(spec)
    return None if name is None else X11_COLOURS.get(name)


# --- rxvt-unicode: rxvt_color::set --- #

_URXVT_ALPHA = re.compile(r"\[\s*[+-]?[0-9]+\]")
_URXVT_RGBA = re.compile(r"rgba:([0-9a-fA-F]{4})/([0-9a-fA-F]{4})/([0-9a-fA-F]{4})/[0-9a-fA-F]{4}")
URXVT_PINK = (0xFF, 0x69, 0xB4)


def urxvt_color_spec(spec: str) -> RGB | None:
    """rxvt_color::set (rxvttoolkit.C): an [alpha] percentage first, then rgba:rrrr/gggg/bbbb/aaaa or
    what XParseColor reads, and what it cannot read is pink, ff/69/b4. An empty spec is nothing
    (set_window_color). Not done: the alpha, which bittty's colours have none of, so such a colour
    is opaque and answers as rgb: rather than urxvt's rgba:."""
    if not spec:
        return None
    if alpha := _URXVT_ALPHA.match(spec):
        spec = spec[alpha.end() :]
    if len(spec) == 24 and (rgba := _URXVT_RGBA.fullmatch(spec)):
        return tuple(int(channel, 16) >> 8 for channel in rgba.groups())
    return parse_color_spec(spec) or URXVT_PINK


# --- VTE: Pango for OSC 4 and 10 to 19, its own parse_any for termprops --- #


def _squeezed(name: str) -> str:
    return name.replace(" ", "")


_SQUEEZED = {_squeezed(name): rgb for name, rgb in X11_COLOURS.items()}
# Pango's names (pango-color-table.h): CSS's where CSS and X11 disagree, so no web or x11 forms.
_PANGO = {name: rgb for name, rgb in _SQUEEZED.items() if not name.startswith(("web", "x11"))} | {
    name: _SQUEEZED["web" + name] for name in ("gray", "grey", "green", "maroon", "purple")
}


def _inexact(spec: str, table: dict[str, RGB]) -> RGB | None:
    """Pango's compare_xcolor_entries and VTE's color_name_index_compare_inexact: any case, the spaces
    skipped, but not after the last letter, where the name has ended first."""
    name = _name(spec)
    return None if name is None or name.endswith(" ") else table.get(_squeezed(name))


def vte_color_spec(spec: str) -> RGB | None:
    """vte::color::rgb::parse (vtetypes.cc), for OSC 4 and 10 to 19: rgb: in any case becomes # with
    its slashes dropped, so rgb:ff/00/80 is #ff0080 and rgb:f/80/0 the #f800 Pango has no form of;
    then pango_color_parse. Its #rgb, #rrggbb, #rrrgggbbb and #rrrrggggbbbb repeat each channel's
    bits to fill 16, so #abc is aa/bb/cc; a name is any case, the spaces skipped."""
    if spec[:4].lower() == "rgb:":
        spec = "#" + spec[4:].replace("/", "")
    if not spec.startswith("#"):
        return _inexact(spec, _PANGO)
    digits = spec[1:]
    if len(digits) not in (3, 6, 9, 12) or not _hex(digits):
        return None
    n = len(digits) // 3
    return tuple(_repeated(int(digits[i * n : i * n + n], 16), 4 * n) >> 8 for i in range(3))


def _repeated(value: int, bits: int) -> int:
    """A channel of bits widened to 16 by repeating its own (Pango's, and VTE's color.hh from_bits)."""
    value <<= 16 - bits
    while bits < 16:
        value |= value >> bits
        bits *= 2
    return value


_HEX = re.compile(r"#([0-9a-fA-F]+)")
_X11_RGB = re.compile(r"rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)")
_FLOAT = r" *([+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?) *"
_CHANNEL = _FLOAT + "(%?) *"
_CSS_FUNCTION = re.compile(rf"(rgba?|hsla?) *\({_CHANNEL},{_CHANNEL},{_CHANNEL}(?:,{_FLOAT})?\) *")


def _from_bits(value: int, bits: int, alpha: bool) -> tuple[float, float, float]:
    """color.hh from_bits: channels of bits each, the last alpha's if alpha, each widened to 16
    bits by repeating its own, as fractions."""
    if alpha:
        value >>= bits
    return tuple(_repeated(value >> shift & (1 << bits) - 1, bits) / 0xFFFF for shift in (2 * bits, bits, 0))


def _from_hex(digits: str, sizes: dict[int, tuple[int, bool]]) -> tuple[float, float, float] | None:
    size = sizes.get(len(digits))
    return None if size is None else _from_bits(int(digits, 16), *size)


def _hsl(hue: float, saturation: float, lightness: float) -> tuple[float, float, float] | None:
    """rgba_from_hsla, gtk's."""
    if saturation == 0:
        return (lightness, lightness, lightness)
    m2 = lightness * (1 + saturation) if lightness <= 0.5 else lightness + saturation - lightness * saturation
    m1 = 2 * lightness - m2
    if hue < -240 or hue > 360:
        hue = math.fmod(hue, 360)

    def channel(h: float) -> float:
        h = (h + 360) % 360 if not 0 <= h <= 360 else h
        if h < 60:
            return m1 + (m2 - m1) * h / 60
        if h < 180:
            return m2
        if h < 240:
            return m1 + (m2 - m1) * (240 - h) / 60
        return m1

    return (channel(hue + 120), channel(hue), channel(hue - 120))


def _css_function(match: re.Match) -> tuple[float, float, float] | None:
    """gtk's rgb(), rgba(), hsl() and hsla(): numbers, or percentages; alpha only in the a forms."""
    name, *fields = match.groups()
    if (fields[6] is not None) != name.endswith("a"):
        return None
    hsl = name.startswith("hsl")
    values = []
    for i in range(3):
        number, percent = float(fields[2 * i]), fields[2 * i + 1]
        if percent:
            values.append(min(max(number / 100, 0.0), 1.0))
        elif hsl and i == 0:
            values.append(min(max(math.fmod(number, 360) % 360 / 360, 0.0), 1.0))
        else:
            values.append(min(max(number / (100 if hsl else 255), 0.0), 1.0))
    return _hsl(values[0] * 360, values[1], values[2]) if hsl else tuple(values)


def vte_parse_any(text: str) -> RGB | None:
    """vte::color::parse_any (color-parser.cc), for termprops: CSS's #rgb, #rgba, #rrggbb, #rrggbbaa
    and functions; then X11's #rrrgggbbb, #rrrrggggbbbb and rgb:r/g/b, each channel as many digits;
    or a name, in any case, the spaces skipped. Alpha is dropped."""
    channels = None
    if hexadecimal := _HEX.fullmatch(text):
        sizes = {3: (4, False), 4: (4, True), 6: (8, False), 8: (8, True), 9: (12, False), 12: (16, False)}
        channels = _from_hex(hexadecimal[1], sizes)
    elif function := _CSS_FUNCTION.fullmatch(text):
        channels = _css_function(function)
    elif (x11 := _X11_RGB.fullmatch(text)) and len(text) in (9, 12, 15, 18):
        bits = (len(text) - 6) // 3 * 4  # by the length alone: rgb:f/80/0 is none, rgb:f/fff/ff mangled
        red, green, blue = (int(part, 16) for part in x11.groups())
        channels = _from_bits(red << 2 * bits | green << bits | blue, bits, False)
    elif not text.startswith("rgb:"):  # parse_x11like's names, which take in parse_csslike's exact ones
        return _inexact(text, _SQUEEZED)
    return None if channels is None else tuple(round(channel * 255) for channel in channels)


# --- kitty: rgb.py's to_color --- #

# kitty's color_names: rgb.txt before xorg added CSS's names, and Debian's red.
_NOT_KITTYS = frozenset({"aqua", "crimson", "fuchsia", "indigo", "lime", "olive", "rebeccapurple", "silver", "teal"})
_KITTY = {
    name: rgb
    for name, rgb in X11_COLOURS.items()
    if _squeezed(name) not in _NOT_KITTYS and not name.startswith(("web", "x11"))
} | {"debianred": (215, 7, 81)}


def _kitty_channel(text: str) -> int:
    """parse_single_color: one digit doubled, more than two cut to the first two, and Color()'s
    unchecked unsigned char (PyArg's B) keeps the low 8 bits of what int() makes of them."""
    return int((text * 2 if len(text) == 1 else text)[:2], 16) & 0xFF


def kitty_color_spec(spec: str) -> RGB | None:
    """to_color (kitty/rgb.py, 0.40): a name stripped and lowercased; then #rgb to #rrrrggggbbbb,
    each channel its first two digits, one doubled, where Color() makes black of the channels that
    are not hex (#zzz is black); rgb:r/g/b, lowercase, likewise, but each must be a number to
    int(); rgbi:r/g/b, fractions as float() reads them."""
    if (rgb := _KITTY.get(spec.strip().lower())) is not None:
        return rgb
    if spec.startswith("#"):
        digits = spec[1:]
        if len(digits) not in (3, 6, 9, 12):
            return None
        channels = re.findall(f"[0-9a-fA-F]{{{len(digits) // 3}}}", digits)
        return tuple(_kitty_channel(channel) for channel in channels) + (0,) * (3 - len(channels))
    kind, _, value = spec.partition(":")
    fields = value.split("/")
    try:
        if len(fields) == 3 and kind == "rgb":
            return tuple(_kitty_channel(field) for field in fields)
        if len(fields) == 3 and kind == "rgbi":
            return tuple(int(max(0, min(abs(float(field)), 1)) * 255) for field in fields)
    except ValueError:
        pass
    return None


# --- tmux: colour.c's colour_parseX11 --- #

_C_SPACE = " \t\n\v\f\r"
# What glibc's scanf takes for a conversion before it knows whether it is a number: it does not give
# back what it took, so 1e is no %lf and 0x no %x, where a longer look would have read 1 and 0.
_SCANNED = {
    "x": re.compile(r"[+-]?(?:0[xX])?[0-9a-fA-F]*"),
    "d": re.compile(r"[+-]?[0-9]*"),
    "lf": re.compile(
        r"[+-]?(?:0[xX][0-9a-fA-F]*\.?[0-9a-fA-F]*(?:[pP][+-]?[0-9]*)?"
        r"|(?i:infinity|inf|nan(?:\([0-9A-Za-z_]*\))?)|[0-9]*\.?[0-9]*(?:[eE][+-]?[0-9]*)?)"
    ),
}


def _strtod(token: str) -> float:
    if re.match(r"[+-]?0[xX]", token):
        return float.fromhex(token)
    return float(token.partition("(")[0])


def _sscanf(text: str, form: str) -> list | None:
    """glibc's sscanf, for the forms colour_parseX11 has: their literal characters, and %0Nx, %d and %lf,
    each after C's spaces, its width counting a sign and 0x. Every value, or None if one is missing."""
    values, at = [], 0
    for literal, width, kind in re.findall(r"([^%]*)%0?([0-9]*)(x|d|lf)", form):
        if not text.startswith(literal, at):
            return None
        at += len(literal)
        while at < len(text) and text[at] in _C_SPACE:
            at += 1
        token = _SCANNED[kind].match(text, at, at + int(width) if width else len(text))[0]
        try:
            values.append(int(token, 16) if kind == "x" else int(token) if kind == "d" else _strtod(token))
        except ValueError:
            return None
        at += len(token)
    return values


# colour_parseX11's forms: those it needs a length for, the form, and the shift to 8 bits.
_TMUX_FORMS = (
    (12, "rgb:%02x/%02x/%02x", 0),
    (7, "#%02x%02x%02x", 0),
    (None, "%d,%d,%d", 0),
    (18, "rgb:%04x/%04x/%04x", 8),
    (13, "#%04x%04x%04x", 8),
)


def tmux_color_spec(spec: str) -> RGB | None:
    """colour_parseX11 (tmux 3.6a's colour.c), as glibc's sscanf reads it: rgb:rr/gg/bb and #rrggbb
    at those lengths, r,g,b in decimal, rgb:rrrr/gggg/bbbb and #rrrrggggbbbb, each to the low 8 bits of
    an unsigned int (so -1 is ff); cmyk:c/m/y/k and cmy:c/m/y fractions; then a name, spaces trimmed,
    in any case. grayN and greyN are worked out, N percent rounded, as rgb.txt has them, but strtonum
    also reads "grey 50" and "gray+5"."""
    for length, form, shift in _TMUX_FORMS:
        if (length is None or len(spec) == length) and (values := _sscanf(spec, form)):
            return tuple((value & 0xFFFFFFFF) >> shift & 0xFF for value in values)
    inks = _sscanf(spec, "cmyk:%lf/%lf/%lf/%lf") or (cmy := _sscanf(spec, "cmy:%lf/%lf/%lf")) and [*cmy, 0.0]
    if inks and all(0 <= ink <= 1 for ink in inks):
        cyan, magenta, yellow, black = inks
        return tuple(int((1 - ink) * (1 - black) * 255) for ink in (cyan, magenta, yellow))
    name = _name(spec.strip(" "))
    if name is None:
        return None
    if name.startswith(("grey", "gray")):  # colour_byname
        if not name[4:]:
            return (0xBE, 0xBE, 0xBE)
        if not re.fullmatch(r"[ \t\n\v\f\r]*[+-]?[0-9]+", name[4:]) or not 0 <= int(name[4:]) <= 100:
            return None
        grey = math.floor(2.55 * int(name[4:]) + 0.5)
        return (grey, grey, grey)
    return X11_COLOURS.get(name)


READERS: dict[str, Callable[[str], RGB | None]] = {
    "xlib": parse_color_spec,
    "urxvt": urxvt_color_spec,
    "vte": vte_color_spec,
    "kitty": kitty_color_spec,
    "tmux": tmux_color_spec,
}
"""Each terminal's reader, by the name its Model.colour_specs gives."""
