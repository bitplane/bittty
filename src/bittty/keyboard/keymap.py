"""Keyboard encoding as data.

Real terminals diverge most in their non-text keys: a VT100 has only PF1-PF4 and no
modifier encoding, while xterm sends F1-F63 and folds shift/alt/ctrl into a ``;mod``
parameter. A `KeyMap` captures those differences as data. Model keymaps and xterm's
selectable keyboards (see styles) are both KeyMaps, and the keyboard device
has a single encoder for them.

Keys are named as in `KeyEvent`: ``up``, ``home``, ``f13``, plus ``pf1``-``pf4`` for
the DEC keypad function keys and ``backtab`` for Shift-Tab (terminfo kcbt). Keypad tables use the keypad's legends: ``0``-``9``,
``.``, ``Enter`` and so on.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Mapping

from .keys import KeyModifiers

ESC = "\x1b"
CSI = ESC + "["
SS3 = ESC + "O"

ARROWS = {"up": "A", "down": "B", "right": "C", "left": "D"}
# The DEC keypad function keys PF1-PF4. Their modifiers stay inside the SS3 sequence.
PF_KEYS = {f"pf{n}": SS3 + final for n, final in enumerate("PQRS", 1)}
# F1-F4 sent as PF1-PF4 (xterm, the VT100's four keys, the VT220's local keys).
SS3_FUNCTION_KEYS = {f"f{n}": PF_KEYS[f"pf{n}"] for n in range(1, 5)}

# The numeric and application keypad, standard across the terminals modelled here.
KEYPAD_NUMERIC = {str(d): str(d) for d in range(10)} | {
    ".": ".",
    "+": "+",
    "-": "-",
    "*": "*",
    "/": "/",
    "=": "=",
    ",": ",",
    "Enter": "\r",
    "Tab": "\t",
    "Space": " ",
}
KEYPAD_APPLICATION = {str(d): SS3 + final for d, final in enumerate("pqrstuvwxy")} | {
    ".": SS3 + "n",
    "+": SS3 + "k",
    "-": SS3 + "m",
    "*": SS3 + "j",
    "/": SS3 + "o",
    "=": SS3 + "X",
    ",": SS3 + "l",
    "Enter": SS3 + "M",
    "Tab": SS3 + "I",
    "Space": SS3 + " ",
}
# The editing keys printed on a PC keypad, by the keypad key they share.
KEYPAD_POSITIONS = {
    "insert": "0",
    "end": "1",
    "down": "2",
    "pagedown": "3",
    "left": "4",
    "begin": "5",
    "right": "6",
    "home": "7",
    "up": "8",
    "pageup": "9",
    "delete": ".",
}


def arrows(prefix: str) -> dict[str, str]:
    return {key: prefix + final for key, final in ARROWS.items()}


@dataclass(frozen=True)
class KeyMap:
    """How a terminal encodes its keys (and whether it encodes modifiers)."""

    keys: Mapping[str, str]  # key name -> sequence
    # DECCKM replacements; the SS3 cursor keys by default.
    application: Mapping[str, str] = field(default_factory=lambda: arrows(SS3))
    modified: Mapping[str, str] = field(default_factory=dict)  # replacements when modifiers are folded in
    modifiers: bool = True  # whether shift/alt/ctrl are folded into the sequence
    modifiers_with_other_keys: bool = False  # ...or only once modifyOtherKeys is set (xterm legacy/VT220)
    keypad_modifiers: bool = True  # whether keypad keys (PF1-PF4, DECKPAM) carry them too
    keypad: Mapping[str, str] = field(default_factory=lambda: KEYPAD_APPLICATION)  # DECKPAM
    numeric: Mapping[str, str] = field(default_factory=lambda: KEYPAD_NUMERIC)  # DECKPNM
    ctrl_function_offset: int = 0  # xterm ctrlFKeys: Ctrl-Fn sends F(n + offset), unmodified
    user_keys: bool = False  # Shift-F6-F20 send DECUDK strings when defined
    # Delete sends DEL: False honours mode 1037, True also defaults to DEL, None never.
    delete_is_del: bool | None = False
    delete_unmodified: bool = False  # the editing-keypad Delete ignores modifiers (xterm Sun keys)
    # The VT220 keypad: ',' where a PC has '+', Ctrl-',' is '-', and the keypad's
    # editing legends send keypad codes.
    vt220_keypad: bool = False
    keypad_meta_prefix: bool = False  # Alt/Meta ESC-prefix keypad keys too (tmux)
    # The VT510's DECFNK: function, editing and cursor keys code their modifiers as CSI n ; m ~, and
    # its F1-F5 and Ctrl with the up and down arrows, Prev and Next are local function keys.
    decfnk: bool = False
    # Local function keys: (key, modifier as DECPFK numbers it) -> the local function it performs (udk.py).
    local_keys: Mapping[tuple[str, int], int] = field(default_factory=dict)
    # DECLFKC's F1-F4 at power-on: 1 performs the local function, None sends the key's sequence.
    declfkc: Mapping[str, int | None] = field(default_factory=dict)
    # Ctrl-S holds the screen and Ctrl-Q releases it while XOFF support is on (the VT220).
    xoff_keys: bool = False
    # The enhanced PC keyboard's local function keys in PC style, as local_keys; None: the keymap's
    # PC keyboard has VT style alone.
    pc_local_keys: Mapping[tuple[str, int], int] | None = None
    # ...and those it has with Caps Lock held (keyboard extension), as local_keys.
    pc_extension_keys: Mapping[tuple[str, int], int] = field(default_factory=dict)


def apply_modifier(sequence: str, modifier: int, *, keypad: bool = False, placement: int = 2) -> str:
    """Fold an xterm modifier parameter into a key sequence.

    ``placement`` is xterm's modifyCursorKeys/modifyFunctionKeys level. At the
    default, 2, ``ESC O X`` becomes ``ESC [ 1 ; mod X``, ``ESC [ n ~`` becomes
    ``ESC [ n ; mod ~`` and a bare ``ESC X`` becomes ``ESC [ 1 ; mod X``; 3 marks
    that ``ESC [ >``. Level 0 puts a lone modifier first, keeping the prefix
    (``ESC O mod X``); 1 does so behind CSI. Keypad keys keep their SS3 form,
    ``ESC O mod X``, as in xterm.
    """
    if modifier <= 1:
        return sequence
    prefix = sequence[:2] if sequence.startswith((CSI, SS3)) else ESC
    params = sequence[len(prefix) : -1]
    if not keypad and placement:
        prefix = CSI + ">" if placement == 3 else CSI
        params = params or ("1" if placement > 1 else "")
    return f"{prefix}{params + ';' if params else ''}{modifier}{sequence[-1]}"


def vt52_keymap(keymap: KeyMap) -> KeyMap:
    """What a keymap sends in VT52 mode (xterm 407): ESC-letter cursor keys, F1-F4 and PF1-PF4
    as ESC P-S, ESC ? keypad codes, and no modifiers; its other keys are unchanged.
    """
    keys = {key: ESC + final for key, final in ARROWS.items()} | {"home": ESC + "H", "end": ESC + "F"}
    keys |= {f"pf{n}": ESC + final for n, final in enumerate("PQRS", 1)}
    keys |= {f"f{n}": ESC + final for n, final in enumerate("PQRS", 1) if f"f{n}" in keymap.keys}
    return replace(
        keymap,
        keys={**keymap.keys, **keys},
        application=keys,
        modified={},
        modifiers=False,
        modifiers_with_other_keys=False,
        keypad_modifiers=False,
        decfnk=False,
        keypad={key: ESC + "?" + sequence[len(SS3) :] for key, sequence in keymap.keypad.items()},
    )


# DEC's keyboards in VT100 and VT52 modes (VT220 RM table 4-3, EK-VT3XX-TP-002 table 3-4, the VT420
# guide): the editing keys, F6-F20, Help and Do send nothing, except F11, F12 and F13; no UDKs.
_VT100_MODE_KEEPS = frozenset({*ARROWS, *PF_KEYS})
VT100_MODE_KEYS = {"f11": ESC, "f12": "\b", "f13": "\n"}


def vt100_mode_keymap(keymap: KeyMap) -> KeyMap:
    """What a DEC keyboard sends in VT100 or VT52 mode: its arrows, PF keys and keypad, F11-F13 as
    ESC, BS and LF, and nothing for its other function keys or editing keys.
    """
    keep = _VT100_MODE_KEEPS.__contains__
    return replace(
        keymap,
        keys={key: sent for key, sent in keymap.keys.items() if keep(key)} | VT100_MODE_KEYS,
        application={key: sent for key, sent in keymap.application.items() if keep(key)},
        modified={key: sent for key, sent in keymap.modified.items() if keep(key)},
        user_keys=False,
        decfnk=False,
    )


# The VT220 function-key codes for F1-F20; xterm continues from F21 as n + 21.
DEC_FUNCTION_CODES = (11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 23, 24, 25, 26, 28, 29, 31, 32, 33, 34)
DEC_EDITING = {"find": "1~", "insert": "2~", "delete": "3~", "select": "4~", "pageup": "5~", "pagedown": "6~"}
# The VT220's editing keypad, Help and Do (which xterm calls menu).
DEC_KEYS = {key: CSI + body for key, body in DEC_EDITING.items()} | {"help": CSI + "28~", "menu": CSI + "29~"}


def dec_function_keys(first: int = 1, last: int = 63) -> dict[str, str]:
    """CSI n ~ function keys, numbered as on the VT220 and continued by xterm."""
    return {f"f{n}": f"{CSI}{DEC_FUNCTION_CODES[n - 1] if n <= 20 else n + 21}~" for n in range(first, last + 1)}


# xterm's default keyboard: F1-F4 as SS3, the rest CSI-tilde; Home/End/Begin follow DECCKM.
# (xterm input.c; checked against xterm 407)
XTERM_KEYMAP = KeyMap(
    keys={
        **arrows(CSI),
        "home": CSI + "H",
        "end": CSI + "F",
        "begin": CSI + "E",
        **DEC_KEYS,
        "backtab": CSI + "Z",
        **PF_KEYS,
        **SS3_FUNCTION_KEYS,
        **dec_function_keys(5),
    },
    application={**arrows(SS3), "home": SS3 + "H", "end": SS3 + "F", "begin": SS3 + "E"},
)

# bittty: xterm's keyboard, plus DECUDK strings on Shift-F6-F20 without selecting the VT220 keyboard.
BITTTY_KEYMAP = replace(XTERM_KEYMAP, user_keys=True)

# The xterm F1-F12 repertoire, reused by screen/tmux (verified against terminfo).
_XTERM_FUNCTION_KEYS = SS3_FUNCTION_KEYS | dec_function_keys(5, 12)
# The xterm editing keypad (insert/delete/page), shared by screen/tmux/rxvt.
_EDITING_KEYPAD = {key: CSI + DEC_EDITING[key] for key in ("insert", "delete", "pageup", "pagedown")}

# GNU screen / tmux: xterm's function keys, but VT220-style Home/End (1~/4~) (terminfo),
# and keypad keys without modifier parameters (tmux 3.6: Shift-KP0 in DECKPAM is ESC O p).
SCREEN_KEYMAP = KeyMap(
    keys={
        **_XTERM_FUNCTION_KEYS,
        **arrows(CSI),
        "home": CSI + "1~",
        "end": CSI + "4~",
        **_EDITING_KEYPAD,
        "backtab": CSI + "Z",
    },
    keypad_modifiers=False,
)

# tmux 3.6 (checked with send-keys): screen's keys, but modified Home/End take the xterm
# CSI 1;m H/F forms, Alt/Meta is always an ESC prefix on keypad keys as well as text, and the
# numeric keypad's Enter is LF.
TMUX_KEYMAP = replace(
    SCREEN_KEYMAP,
    modified={"home": CSI + "H", "end": CSI + "F"},
    keypad_meta_prefix=True,
    numeric={**KEYPAD_NUMERIC, "Enter": "\n"},
)

# rxvt-unicode: F1-F4 as CSI 11~-14~ (not SS3), Home/End as 7~/8~, no xterm modifier
# folding (rxvt uses its own shifted-key scheme). (terminfo: rxvt-unicode-256color)
URXVT_KEYMAP = KeyMap(
    keys={
        **dec_function_keys(1, 12),
        **arrows(CSI),
        "home": CSI + "7~",
        "end": CSI + "8~",
        **_EDITING_KEYPAD,
        "backtab": CSI + "Z",
    },
    modifiers=False,
)

# VT100: four PF keys, arrow keys, no editing keypad and no modifier encoding.
VT100_KEYMAP = KeyMap(
    keys={**PF_KEYS, **SS3_FUNCTION_KEYS, **arrows(CSI)},
    modifiers=False,
)

# The VT220's local function keys, F1-F5: Hold Screen, Print Screen, Set-Up, Data/Talk and Break (VT220
# RM 3.2.4), with the VT320 and VT420 user guides' Ctrl-Print Screen (Toggle Autoprint), Shift-Break
# (Disconnect) and Ctrl-Break (Send Answerback). Data/Talk is the VT220's alone: on the VT320 F4 "is
# disabled", on the VT420 it is Session.
VT220_LOCAL_KEYS = {
    ("f1", 1): 1, ("f2", 1): 2, ("f2", 5): 8, ("f3", 1): 3, ("f5", 1): 5, ("f5", 2): 9, ("f5", 5): 10,
}  # fmt: skip

# The VT420's (VT420 UU chapter 4): F1 Hold, F2 Print, Ctrl-F2 Toggle Autoprint, F3 Set-Up, F4 Session,
# and the VT220's Break. Ctrl-F1 holds the other session, and bittty has one, so it does nothing (0). F1-F4 perform theirs "either shifted, unshifted, or with the Ctrl key" (DECLFKC),
# and Alt is no modifier until DECSMKR makes it one, so the keys do the same with Alt.
_VT420_LOCAL_KEYS = {
    ("f1", 1): 1, ("f1", 2): 1, ("f1", 5): 0, ("f2", 1): 2, ("f2", 2): 2, ("f2", 5): 8,
    ("f3", 1): 3, ("f3", 2): 3, ("f3", 5): 3, ("f4", 1): 4, ("f4", 2): 4, ("f4", 5): 4,
    ("f5", 1): 5, ("f5", 2): 9, ("f5", 5): 10,
}  # fmt: skip
VT420_LOCAL_KEYS = {**_VT420_LOCAL_KEYS, **{(key, mods + 2): f for (key, mods), f in _VT420_LOCAL_KEYS.items()}}

# The VT510's local function keys (table 8-5, the VT keyboard), by key and modifier as DECPFK
# numbers them (1 none, 2 Shift, 5 Ctrl, 7 Alt+Ctrl), to their local function. F1-F4 perform
# theirs "either shifted, unshifted, or with the Ctrl key" (DECLFKC); F4's, Session, is the VT420's.
VT510_LOCAL_KEYS = {
    ("f1", 1): 1, ("f1", 2): 1, ("f1", 5): 1, ("f1", 7): 47,  # Hold; Primary keyboard language
    ("f2", 1): 2, ("f2", 2): 11, ("f2", 5): 8, ("f2", 7): 48,  # Print, Print Composed, Toggle Autoprint
    ("f3", 1): 3, ("f3", 2): 3, ("f3", 5): 7,  # Set-Up; Hard Reset
    ("f4", 1): 4, ("f4", 2): 4, ("f4", 5): 4,  # Session
    ("f5", 1): 5, ("f5", 2): 9, ("f5", 5): 10,  # Break, Disconnect, Send Answerback
    ("up", 5): 20, ("down", 5): 21, ("pageup", 5): 24, ("pagedown", 5): 25,  # the pans
}  # fmt: skip

# The VT510's enhanced PC keyboard in PC style (table 8-5): Scroll Lock holds, Print Screen prints, and
# Ctrl and Shift with it toggle autoprint and print the composed main display; the pans are the VT
# keyboard's.
VT510_PC_STYLE_LOCAL_KEYS = {
    ("scroll_lock", 1): 1, ("print_screen", 1): 2, ("print_screen", 5): 8, ("print_screen", 2): 11,
    ("up", 5): 20, ("down", 5): 21, ("pageup", 5): 24, ("pagedown", 5): 25,
}  # fmt: skip
# ...and with Caps Lock held: Print Screen is Set-Up and with Ctrl Hard Reset; Pause is Break, with Shift
# Disconnect and with Ctrl Send Answerback.
VT510_PC_STYLE_EXTENSION_KEYS = {
    ("print_screen", 1): 3, ("print_screen", 5): 7, ("pause", 1): 5, ("pause", 2): 9, ("pause", 5): 10,
}  # fmt: skip
# PC style's unmodified Home and Delete (table 8-2); DECFNK codes them modified as in VT style.
PC_STYLE_EDITING = {"home": CSI + "H", "delete": "\x7f"}
# The PC keypad's keys by the chrome's names for them, as the legends of the keypad tables.
PC_KEYPAD = {
    **{f"kp_{legend}": legend for legend in "0123456789"},
    **{f"kp_{name}": position for name, position in KEYPAD_POSITIONS.items()},
    "kp_decimal": ".", "kp_divide": "/", "kp_multiply": "*", "kp_subtract": "-", "kp_add": "+",
    "kp_enter": "Enter", "num_lock": "Num Lock",
}  # fmt: skip
# Table 8-3: the PC keypad's keys that are another on the VT layout's: Num Lock, /, * and - are PF1-PF4,
# and + is the comma, but "+" in numeric mode.
PC_KEYPAD_VT_KEYS = {"Num Lock": "pf1", "/": "pf2", "*": "pf3", "-": "pf4", "+": ","}
# Table 8-4: in PC style's numeric mode, with Num Lock off or Shift with it on, the editing legends; 5 has none.
PC_STYLE_KEYPAD_EDITING = {
    "0": CSI + "2~", "1": CSI + "4~", "2": CSI + "B", "3": CSI + "6~", "4": CSI + "D", "5": "",
    "6": CSI + "C", "7": CSI + "H", "8": CSI + "A", "9": CSI + "5~", ".": "\x7f",
}  # fmt: skip
# 8.3: in VT style, Print Screen, Scroll Lock and Pause are F13, F14 and F15.
PC_VT_STYLE_FUNCTION_KEYS = {"print_screen": "f13", "scroll_lock": "f14", "pause": "f15"}

# VT220: PF1-PF4, F6-F20 (F1-F5 are local function keys; F15 is Help and F16 is Do), the six-key
# editing keypad (Find, Insert Here, Remove, Select, Prev, Next), and no modifier encoding.
VT220_KEYMAP = KeyMap(
    keys={
        **PF_KEYS,
        **dec_function_keys(6, 20),
        **arrows(CSI),
        **DEC_KEYS,
        "home": CSI + "1~",
        "end": CSI + "4~",
    },
    modifiers=False,
    user_keys=True,
    local_keys=VT220_LOCAL_KEYS,
    xoff_keys=True,
)

# The VT320's and VT340's: the VT220's, but Ctrl-S and Ctrl-Q send DC3 and DC1, whatever the XOFF support
# (the VT220 RM table 3-5 footnote is the VT220's alone).
VT320_KEYMAP = replace(VT220_KEYMAP, xoff_keys=False)

# The VT420's: the VT220's keys with F1-F4 as CSI 11-14 ~ (VT420 RM table 3-6), sent when DECLFKC has
# them send, in VT400 mode only.
VT420_KEYMAP = replace(
    VT320_KEYMAP,
    keys={**VT320_KEYMAP.keys, **dec_function_keys(1, 4)},
    local_keys=VT420_LOCAL_KEYS,
    declfkc=dict.fromkeys(("f1", "f2", "f3", "f4"), 1),
)

# The VT510's: the VT220's keys with F1-F5 as CSI 11-15 ~, sent when they are not local function
# keys (DECLFKC), and every key's modifiers as DECFNK codes them. Its enhanced PC keyboard has PC style.
VT510_KEYMAP = replace(
    VT320_KEYMAP,
    keys={**VT320_KEYMAP.keys, **dec_function_keys(1, 5)},
    decfnk=True,
    local_keys=VT510_LOCAL_KEYS,
    declfkc={"f1": 1, "f2": 1, "f3": 1, "f4": None},  # F4 has no local function in table 8-5
    pc_local_keys=VT510_PC_STYLE_LOCAL_KEYS,
    pc_extension_keys=VT510_PC_STYLE_EXTENSION_KEYS,
)

_S, _C, _A = KeyModifiers.SHIFT, KeyModifiers.CTRL, KeyModifiers.ALT
# DECFNK (VT510 RM table 5-5): each key's code and the modifiers it codes; a modifier it does not
# is ignored ("Shift is not distinguished for the editing ... keys"). The PC layout's Home and End
# are Find and Select (table 8-2, VT style); PC style changes only the unmodified keys.
DECFNK_KEYS: dict[str, tuple[int, KeyModifiers]] = {
    **{f"f{n}": (code, _S | _C | _A) for n, code in enumerate(DEC_FUNCTION_CODES, 1)},
    "help": (28, _S | _C | _A), "menu": (29, _S | _C | _A),
    "find": (1, _C | _A), "insert": (2, _C | _A), "delete": (3, _C | _A), "select": (4, _C | _A),
    "home": (1, _C | _A), "end": (4, _C | _A), "pageup": (5, _A), "pagedown": (6, _A),
    "left": (7, _A), "down": (8, _A), "up": (9, _A), "right": (10, _A),
}  # fmt: skip


# Linux console: the distinctive F1-F5 as ESC [ [ A .. E, F6-F12 as CSI-tilde.
LINUX_KEYMAP = KeyMap(
    keys={
        **{f"f{n}": CSI + "[" + final for n, final in enumerate("ABCDE", 1)},
        **dec_function_keys(6, 12),
        **arrows(CSI),
        "home": CSI + "1~",
        "insert": CSI + "2~",
        "delete": CSI + "3~",
        "end": CSI + "4~",
        "pageup": CSI + "5~",
        "pagedown": CSI + "6~",
        "backtab": ESC + "\t",
    },
    modifiers=False,
)
