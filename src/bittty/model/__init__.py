"""Terminal models: the emulation profile as data.

A model captures the constants that distinguish one real terminal from
another — starting with the Device Attributes (DA) responses used to identify
the terminal to the host — and its charset repertoire, colour depth, keymap and
modes. Each model's modes are in one place, its `Repertoire`: the mode specs the
host may change (devices/modes.py defines them), those set at power-on, and those
it reports but the host cannot change.

The models are a family to a module (dec, xterm, linux, ...), with what a model is in base.
This module names them all, and resolves a TERM to one.
"""

from __future__ import annotations

from .base import (
    DYNAMIC_COLOURS,
    WINDOW_OPS,
    Iterm2Images,
    KittyGraphics,
    Model,
    OperatingLevels,
    Repertoire,
    SixelGraphics,
    SoftFonts,
    VgaAttributes,
)
from .dec import VT100, VT102, VT220, VT320, VT340, VT420, VT510
from .kitty import KITTY
from .linux import LINUX
from .native import BITTTY
from .screen import SCREEN, TMUX
from .urxvt import URXVT
from .vte import GNOME
from .xterm import XTERM

DEFAULT = BITTTY

# Resolve a $TERM name to a model (see get_model).
MODELS: dict[str, Model] = {
    "bittty": BITTTY,
    "xterm": XTERM,
    "xterm-256color": XTERM,
    "vt100": VT100,
    "vt102": VT102,
    "vt220": VT220,
    "vt320": VT320,
    "vt340": VT340,
    "vt420": VT420,
    "vt510": VT510,
    "linux": LINUX,
    "screen": SCREEN,
    "screen-256color": SCREEN,
    "tmux": TMUX,
    "tmux-256color": TMUX,
    "rxvt": URXVT,
    "rxvt-unicode": URXVT,
    "rxvt-unicode-256color": URXVT,
    "gnome": GNOME,
    "gnome-256color": GNOME,
    "vte": GNOME,
    "vte-256color": GNOME,
    "kitty": KITTY,
    "xterm-kitty": KITTY,
}


def get_model(term_name: str | None, default: Model = DEFAULT) -> Model:
    """Resolve a $TERM name to a model, falling back through shorter prefixes.

    So "xterm-kitty" or "screen.xterm-256color" degrade gracefully to the nearest
    known family, and an unknown or empty TERM yields the native BITTTY model.
    """
    name = term_name or ""
    while name:
        if name in MODELS:
            return MODELS[name]
        if "-" in name:
            name = name.rsplit("-", 1)[0]
        else:
            break
    return default


__all__ = [
    "BITTTY",
    "DEFAULT",
    "DYNAMIC_COLOURS",
    "GNOME",
    "KITTY",
    "LINUX",
    "MODELS",
    "SCREEN",
    "TMUX",
    "URXVT",
    "VT100",
    "VT102",
    "VT220",
    "VT320",
    "VT340",
    "VT420",
    "VT510",
    "WINDOW_OPS",
    "XTERM",
    "Iterm2Images",
    "KittyGraphics",
    "Model",
    "OperatingLevels",
    "Repertoire",
    "SixelGraphics",
    "SoftFonts",
    "VgaAttributes",
    "get_model",
]
