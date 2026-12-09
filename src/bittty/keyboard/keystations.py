"""The VT510's keystation numbers: how DECPFK, DECPAK, DECCKD and DECRQKD name a key.

Read from the VT510 RM's Figure 8-4 (the VT layout's numbers) with Figure 8-5's North American
legends, and Figure 8-6 (the enhanced PC layout's) with Figure 8-7's. Each number maps to the
key's name in a KeyEvent; a graphic key by its unshifted character. The modifier keys (Shift,
Ctrl, Lock, Compose, Alt) are left out: bittty takes them as modifiers, never as keys to program.
"""

from __future__ import annotations

from dataclasses import dataclass

from .keys import KeyModifiers

_MAIN = {
    1: "`", 2: "1", 3: "2", 4: "3", 5: "4", 6: "5", 7: "6", 8: "7", 9: "8", 10: "9", 11: "0", 12: "-",
    13: "=", 15: "backspace", 16: "tab", 17: "q", 18: "w", 19: "e", 20: "r", 21: "t", 22: "y", 23: "u",
    24: "i", 25: "o", 26: "p", 27: "[", 28: "]", 31: "a", 32: "s", 33: "d", 34: "f", 35: "g", 36: "h",
    37: "j", 38: "k", 39: "l", 40: ";", 41: "'", 43: "enter", 46: "z", 47: "x", 48: "c", 49: "v",
    50: "b", 51: "n", 52: "m", 53: ",", 54: ".", 55: "/", 61: " ",
}  # fmt: skip
_ARROWS = {83: "up", 79: "left", 84: "down", 89: "right"}

VT_STATIONS = _MAIN | _ARROWS | {
    42: "\\", 45: "<",
    **{112 + n: f"f{n + 1}" for n in range(14)}, 126: "help", 127: "menu",
    **{130 + n: f"f{n + 17}" for n in range(4)},
    75: "find", 80: "insert", 85: "delete", 76: "select", 81: "pageup", 86: "pagedown",
    90: "pf1", 95: "pf2", 100: "pf3", 105: "pf4", 91: "kp_7", 96: "kp_8", 101: "kp_9", 106: "kp_subtract",
    92: "kp_4", 97: "kp_5", 102: "kp_6", 107: "kp_separator", 93: "kp_1", 98: "kp_2", 103: "kp_3",
    108: "kp_enter", 99: "kp_0", 104: "kp_decimal",
}  # fmt: skip

PC_STATIONS = _MAIN | _ARROWS | {
    29: "\\", 110: "escape", **{112 + n: f"f{n + 1}" for n in range(12)},
    124: "print_screen", 125: "scroll_lock", 126: "pause",
    75: "insert", 80: "home", 85: "pageup", 76: "delete", 81: "end", 86: "pagedown",
    95: "kp_divide", 100: "kp_multiply", 105: "kp_subtract", 91: "kp_7", 96: "kp_8", 101: "kp_9", 106: "kp_add",
    92: "kp_4", 97: "kp_5", 102: "kp_6", 93: "kp_1", 98: "kp_2", 103: "kp_3", 108: "kp_enter", 99: "kp_0",
    104: "kp_decimal",
}  # fmt: skip

# The LK401's key positions, which DECEKBD reports: Figure 3.2 of its specification (EK-LK401,
# PS 3032041), numbered after ISO 4169. A key over two positions is at its lower left: Return is
# C13. The PC layout has no positions of its own here: its keys the LK401 has report where the
# LK401 has them, and the rest report nothing.
ISO_POSITIONS = {
    **{f"f{n + 1}": f"G{p}" for n, p in enumerate(("99", "00", "01", "02", "03", "05", "06", "07", "08", "09"))},
    **{f"f{n + 11}": f"G{n + 11}" for n in range(4)}, "help": "G15", "menu": "G16",
    **{f"f{n + 17}": f"G{n + 20}" for n in range(4)},
    **{key: f"E{n:02}" for n, key in enumerate("`1234567890-=")}, "backspace": "E13",
    "tab": "D00", **{key: f"D{n:02}" for n, key in enumerate("qwertyuiop[]", 1)},
    **{key: f"C{n:02}" for n, key in enumerate("asdfghjkl;'\\", 1)}, "enter": "C13",
    **{key: f"B{n:02}" for n, key in enumerate("<zxcvbnm,./")}, " ": "A02",
    "find": "E16", "insert": "E17", "delete": "E18", "select": "D16", "pageup": "D17", "pagedown": "D18",
    "up": "C17", "left": "B16", "down": "B17", "right": "B18",
    "pf1": "E20", "pf2": "E21", "pf3": "E22", "pf4": "E23", "kp_7": "D20", "kp_8": "D21", "kp_9": "D22",
    "kp_subtract": "D23", "kp_4": "C20", "kp_5": "C21", "kp_6": "C22", "kp_separator": "C23", "kp_1": "B20",
    "kp_2": "B21", "kp_3": "B22", "kp_0": "A20", "kp_decimal": "A22", "kp_enter": "A23",
}  # fmt: skip


@dataclass(frozen=True)
class ModifierKey:
    """A modifier key as DECSMKR numbers it, its bit in DECEKBD's state, its position, and the
    KeyEvent modifier it gives."""

    number: int
    bit: int
    position: str
    flag: KeyModifiers


# The Compose Character keys (7 and 8, bits 40 and 80, at A00 and A10) have no KeyEvent name.
MODIFIER_KEYS = {
    "left_shift": ModifierKey(1, 0x01, "B99", KeyModifiers.SHIFT),
    "right_shift": ModifierKey(2, 0x02, "B11", KeyModifiers.SHIFT),
    "caps_lock": ModifierKey(3, 0x04, "C00", KeyModifiers.CAPS_LOCK),
    "left_control": ModifierKey(4, 0x08, "C99", KeyModifiers.CTRL),
    "right_control": ModifierKey(4, 0x08, "C99", KeyModifiers.CTRL),  # the LK401 has one Ctrl
    "left_alt": ModifierKey(5, 0x10, "A01", KeyModifiers.ALT),
    "right_alt": ModifierKey(6, 0x20, "A09", KeyModifiers.ALT),
}
# DECSMKR's defaults: the Alt Function keys report their transitions (2), the rest modify (1).
MODIFIER_FUNCTIONS = {1: 1, 2: 1, 3: 1, 4: 1, 5: 2, 6: 2, 7: 1, 8: 1}

# What Shift makes of each graphic key on the North American keyboards.
SHIFTED = dict(zip("`1234567890-=[];',./\\< ", '~!@#$%^&*()_+{}:"<>?|> ', strict=True))
UNSHIFTED = {shifted: key for key, shifted in SHIFTED.items() if shifted != key and key != "<"}

# A definition's modifier, 1 to 8, as xterm numbers its modifier parameters: 1 + Shift 1, Alt 2, Ctrl 4.
_MODIFIER_BITS = ((KeyModifiers.SHIFT, 1), (KeyModifiers.ALT, 2), (KeyModifiers.CTRL, 4))


def modifier_number(mods: KeyModifiers) -> int:
    return 1 + sum(bit for flag, bit in _MODIFIER_BITS if mods & flag)


def modifiers_of(number: int) -> KeyModifiers:
    return KeyModifiers(sum(int(flag) for flag, bit in _MODIFIER_BITS if (number - 1) & bit))


def is_graphic(key: str) -> bool:
    """An alphanumeric key, which DECPAK programs; the rest are function keys, DECPFK's."""
    return len(key) == 1
