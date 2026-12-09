"""The VT510's keystation numbers: how DECPFK, DECPAK, DECCKD and DECRQKD name a key.

Read from the VT510 RM's Figure 8-4 (the VT layout's numbers) with Figure 8-5's North American
legends, and Figure 8-6 (the enhanced PC layout's) with Figure 8-7's. Each number maps to the
key's name in a KeyEvent; a graphic key by its unshifted character. The modifier keys (Shift,
Ctrl, Lock, Compose, Alt) are left out: bittty takes them as modifiers, never as keys to program.
"""

from __future__ import annotations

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

# What Shift makes of each graphic key on the North American keyboards.
SHIFTED = dict(zip("`1234567890-=[];',./\\< ", '~!@#$%^&*()_+{}:"<>?|> ', strict=True))

# A definition's modifier, 1 to 8, as xterm numbers its modifier parameters: 1 + Shift 1, Alt 2, Ctrl 4.
_MODIFIER_BITS = ((KeyModifiers.SHIFT, 1), (KeyModifiers.ALT, 2), (KeyModifiers.CTRL, 4))


def modifier_number(mods: KeyModifiers) -> int:
    return 1 + sum(bit for flag, bit in _MODIFIER_BITS if mods & flag)


def modifiers_of(number: int) -> KeyModifiers:
    return KeyModifiers(sum(int(flag) for flag, bit in _MODIFIER_BITS if (number - 1) & bit))


def is_graphic(key: str) -> bool:
    """An alphanumeric key, which DECPAK programs; the rest are function keys, DECPFK's."""
    return len(key) == 1
