"""The key names XTGETTCAP answers, as xterm 407's xtermcap.c lists them: termcap's two-letter
names and terminfo's, each a key and the modifiers held with it.

xterm answers a key's capability with what the key sends now, by pressing it and keeping what
comes out, so the answer follows DECCKM, DECKPAM and the keyboard selected (modes 1050-1061).
"""

from __future__ import annotations

from .keys import KeyModifiers

_SHIFT, _ALT, _CTRL = KeyModifiers.SHIFT, KeyModifiers.ALT, KeyModifiers.CTRL
_NONE = KeyModifiers.NONE

# xterm's modifier parameter, 2-8, as the extended names (kUP3, kDC5, ...) carry it.
_MODIFIERS = {
    2: _SHIFT,
    3: _ALT,
    4: _SHIFT | _ALT,
    5: _CTRL,
    6: _CTRL | _SHIFT,
    7: _CTRL | _ALT,
    8: _CTRL | _SHIFT | _ALT,
}


def _group(prefix: str, **keys: str) -> list[tuple[str, str, str, KeyModifiers]]:
    """ncurses's extended names for keys with modifiers: kUP is Shift-Up, kUP3 to kUP8 the others."""
    return [
        ("", f"{prefix}{name}{'' if n == 2 else n}", key, modifiers)
        for name, key in keys.items()
        for n, modifiers in _MODIFIERS.items()
    ]


# (termcap name, terminfo name, key, modifiers); an empty termcap name is ncurses's extension.
_TABLE = [
    ("%1", "khlp", "help", _NONE),
    ("#1", "kHLP", "help", _SHIFT),
    ("@0", "kfnd", "find", _NONE),
    ("*0", "kFND", "find", _SHIFT),
    ("*6", "kslt", "select", _NONE),
    ("#6", "kSLT", "select", _SHIFT),
    ("kh", "khome", "home", _NONE),
    ("#2", "kHOM", "home", _SHIFT),
    ("@7", "kend", "end", _NONE),
    ("*7", "kEND", "end", _SHIFT),
    ("kl", "kcub1", "left", _NONE),
    ("kr", "kcuf1", "right", _NONE),
    ("ku", "kcuu1", "up", _NONE),
    ("kd", "kcud1", "down", _NONE),
    ("#4", "kLFT", "left", _SHIFT),
    ("%i", "kRIT", "right", _SHIFT),
    ("kF", "kind", "down", _SHIFT),
    ("kR", "kri", "up", _SHIFT),
    *((f"k{n if n < 10 else ';'}", f"kf{n}", f"f{n}", _NONE) for n in range(1, 11)),
    *(
        (f"F{'123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqr'[n - 11]}", f"kf{n}", f"f{n}", _NONE)
        for n in range(11, 64)
    ),
    ("@8", "kent", "kp_enter", _NONE),
    ("K1", "ka1", "kp_home", _NONE),
    ("K4", "kc1", "kp_end", _NONE),
    ("K3", "ka3", "kp_pageup", _NONE),
    ("K5", "kc3", "kp_pagedown", _NONE),
    ("kB", "kcbt", "tab", _SHIFT),
    ("kC", "kclr", "clear", _NONE),
    ("kD", "kdch1", "delete", _NONE),
    ("kI", "kich1", "insert", _NONE),
    ("kN", "knp", "pagedown", _NONE),
    ("kP", "kpp", "pageup", _NONE),
    ("%c", "kNXT", "pagedown", _SHIFT),
    ("%e", "kPRV", "pageup", _SHIFT),
    ("&8", "kund", "undo", _NONE),
    ("kb", "kbs", "backspace", _NONE),
    *_group(
        "k",
        DN="down",
        LFT="left",
        RIT="right",
        UP="up",
        DC="delete",
        END="end",
        HOM="home",
        IC="insert",
        NXT="pagedown",
        PRV="pageup",
    ),
    *(("", f"kp{n}", f"kp_{n}", _NONE) for n in range(1, 10)),
    *_group(
        "kp",
        ADD="kp_add",
        CMA="kp_separator",
        DIV="kp_divide",
        DOT="kp_decimal",
        MUL="kp_multiply",
        SUB="kp_subtract",
        ZRO="kp_0",
    ),
]

TERMCAP_KEYS: dict[str, tuple[str, KeyModifiers]] = {
    name: (key, modifiers) for termcap, terminfo, key, modifiers in _TABLE for name in (termcap, terminfo) if name
}
