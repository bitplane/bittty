"""Colour palettes: the colours a terminal draws in.

bittty stores colours symbolically (a `Style` holds an indexed or rgb `Color`); the palette
is what an indexed colour resolves *through*. It has two parts. The table is 256 entries:
the 16 ANSI colours, a 6x6x6 cube and 24 greys. The roles are what everything else is drawn
in, text with no colour, the cursor, bold text and the rest (ROLES), each an entry of the
table or a colour of its own. A role that is an entry changes with it: a VT340's text is
entries of its colour map, and a linux console's of its VGA palette. The palette is seeded
from the model, changed by OSC colour sequences and asked about by their `?` forms;
turning colours into pixels is the terminal's (chrome's) business, through
`PaletteDevice.colour()`, `resolve()` and `table()`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

RGB = tuple[int, int, int]

# xterm's canonical default 16 ANSI colours (0-7 normal, 8-15 bright).
XTERM_16: tuple[RGB, ...] = (
    (0, 0, 0),
    (205, 0, 0),
    (0, 205, 0),
    (205, 205, 0),
    (0, 0, 238),
    (205, 0, 205),
    (0, 205, 205),
    (229, 229, 229),
    (127, 127, 127),
    (255, 0, 0),
    (0, 255, 0),
    (255, 255, 0),
    (92, 92, 255),
    (255, 0, 255),
    (0, 255, 255),
    (255, 255, 255),
)

# The linux console's default palette (VGA-derived), distinct from xterm's.
VGA_16: tuple[RGB, ...] = (
    (0, 0, 0),
    (170, 0, 0),
    (0, 170, 0),
    (170, 85, 0),
    (0, 0, 170),
    (170, 0, 170),
    (0, 170, 170),
    (170, 170, 170),
    (85, 85, 85),
    (255, 85, 85),
    (85, 255, 85),
    (255, 255, 85),
    (85, 85, 255),
    (255, 85, 255),
    (85, 255, 255),
    (255, 255, 255),
)

_CUBE_LEVELS = (0, 95, 135, 175, 215, 255)


def build_256(base16: tuple[RGB, ...]) -> list[RGB]:
    """Build the full 256-colour table: 16 base + 216 colour cube + 24 greys."""
    colors: list[RGB] = list(base16)
    for r in _CUBE_LEVELS:
        for g in _CUBE_LEVELS:
            for b in _CUBE_LEVELS:
                colors.append((r, g, b))
    for i in range(24):
        v = 8 + i * 10
        colors.append((v, v, v))
    return colors


def _scale(hexstr: str) -> int | None:
    """Scale a 1-4 digit hex channel to 8 bits (X11 semantics)."""
    n = len(hexstr)
    if n == 0 or n > 4:
        return None
    try:
        value = int(hexstr, 16)
    except ValueError:
        return None
    return round(value * 255 / ((1 << (4 * n)) - 1))


def parse_color_spec(spec: str) -> RGB | None:
    """Parse an X11 colour spec: ``rgb:R/G/B`` or ``#RGB``/``#RRGGBB``/... ."""
    spec = spec.strip()
    if spec.startswith("rgb:"):
        parts = spec[4:].split("/")
    elif spec.startswith("#"):
        body = spec[1:]
        if len(body) == 0 or len(body) % 3 != 0:
            return None
        n = len(body) // 3
        parts = [body[0:n], body[n : 2 * n], body[2 * n : 3 * n]]
    else:
        return None

    if len(parts) != 3:
        return None
    channels = [_scale(p) for p in parts]
    if any(c is None for c in channels):
        return None
    return (channels[0], channels[1], channels[2])


def format_rgb(rgb: RGB) -> str:
    """Format an RGB triple as an X11 ``rgb:rrrr/gggg/bbbb`` reply string."""
    return "rgb:" + "/".join(f"{(c << 8) | c:04x}" for c in rgb)


Role = int | RGB | None
"""What a role is drawn in: an entry of the 256-colour table (so it changes with the entry), a
colour of its own, or nothing, which falls back to another role (see ROLES)."""

# Every colour a terminal draws something in other than the 256-colour table: the role, and the
# role an unset one is drawn in. xterm's dynamic colours (OSC 10-19) come first; then its
# special colours, which draw text with an attribute (OSC 5; colorBD, colorUL, colorBL,
# colorRV, colorIT), and are drawn only while enabled (OSC 6); then kitty's cursor text and links.
ROLES: dict[str, str | None] = {
    "foreground": None,
    "background": None,
    "cursor": None,
    "mouse_foreground": "foreground",
    "mouse_background": "background",
    "tek_foreground": "foreground",
    "tek_background": "background",
    "highlight_background": "foreground",
    "tek_cursor": "cursor",
    "highlight_foreground": "background",
    "bold": None,
    "underline": None,
    "blink": None,
    "reverse": None,
    "italic": None,
    "cursor_text": "background",
    "link": "foreground",
    "border": "background",  # urxvt's, round the text (OSC 708)
}
SPECIAL_ROLES = ("bold", "underline", "blink", "reverse", "italic")  # OSC 5 and 6's 0 to 4
# kitty's indexed colour images (f=8, f=16): 248 to 255 are these roles, the rest the table.
INDEXED_ROLES = (
    "background",
    "foreground",
    "highlight_background",
    "highlight_foreground",
    "cursor",
    "cursor_text",
    "link",
    "foreground",  # reserved
)


@dataclass(frozen=True)
class PaletteDefaults:
    """A terminal's colours at power-on: the 16 ANSI colours, and what the text, the cursor and
    bold text are drawn in, each a colour or an entry of the table (see `Role`).

    A terminal whose text and images are entries in one colour map, as a VT340's are, has
    the map as its first 16 colours and draws its text in entries of it, so the text changes
    with the map. Its `partners` are each entry's partner, which blinking text shows in its
    other phase and the cursor shows of whatever is under it (see `vt340_palette`); a terminal
    without them blinks and draws its cursor its own way.
    """

    base16: tuple[RGB, ...] = XTERM_16
    foreground: int | RGB = (255, 255, 255)
    background: int | RGB = (0, 0, 0)
    cursor: int | RGB = (255, 255, 255)
    bold: Role = None
    partners: tuple[int, ...] | None = None


XTERM_PALETTE = PaletteDefaults()


def vt340_palette(colours: Sequence[RGB]) -> PaletteDefaults:
    """A VT340's colours, which are its colour map's (hackerb9, vt340test colormap.md): text is
    7 on 0, bold text 15, and the cursor 7. Change an entry and all the text in it changes.

    Each entry's partner is the entry with its low three bits flipped. Blinking text shows the
    partners in its other phase: 7 on 0 blinks to 0 on 7, bold 15 on 0 to 8 on 7, reversed
    bold 0 on 15 to 7 on 8. The cursor flashes between each pixel under it and its partner, over
    images (colormap/cursorblink.sh) as over text, which is in the same bitmap.
    """
    return PaletteDefaults(
        base16=tuple(colours),
        foreground=7,
        background=0,
        cursor=7,
        bold=15,
        partners=tuple(entry ^ 7 for entry in range(16)),
    )


# The linux console: VGA text has no colours but its palette's, so default text is attribute
# 7 on 0 (vc_def_color) and changes with those entries (ESC ] P), and the hardware cursor is
# drawn in the text's colour.
VGA_PALETTE = PaletteDefaults(base16=VGA_16, foreground=7, background=0, cursor=7)
