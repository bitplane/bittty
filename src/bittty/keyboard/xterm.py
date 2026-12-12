"""xterm's key modifier resources (XTMODKEYS) and formats (XTFMTKEYS), the keys they govern, and
modifyOtherKeys: which modified characters it reports as CSI 27 ; mod ; code ~.

Reference: xterm 407, ctlseqs and input.c.
"""

from __future__ import annotations

from ..operations import param
from .keys import KeyModifiers

M = KeyModifiers
BS, DEL = "\x08", "\x7f"

# Xlib's Control translation (XLookupString) beyond '@'-'~': the digit and punctuation aliases.
_X_CONTROL_ALIASES = {
    " ": "\0",
    "2": "\0",
    "3": "\x1b",
    "4": "\x1c",
    "5": "\x1d",
    "6": "\x1e",
    "7": "\x1f",
    "8": "\x7f",
    "/": "\x1f",
}

# The resources at their initial values: modifyKeyboard, modifyCursorKeys, modifyFunctionKeys,
# modifyKeypadKeys, modifyOtherKeys, modifyStringKeys (reserved), modifyModifierKeys and
# modifySpecialKeys. Each may be disabled, -1 (CSI > Ps n).
# modifyKeyboard (the legacy/VT220 keyboards) and resources 3, 6 and 7 are stored and
# reported but change no encoding.
MODIFY_KEYS_INITIAL = (0, 2, 2, 0, 0, 0, 0, 0)
# The formats start at 0: CSI 27 ; mod ; code ~. Format 1 is CSI code ; mod u.
FORMAT_KEYS_INITIAL = (0,) * 8
MODIFY_CURSOR_KEYS, MODIFY_FUNCTION_KEYS, MODIFY_OTHER_KEYS = 1, 2, 4
DISABLED = -1
# xterm's ctrlFKeys: with modifyFunctionKeys disabled, shift picks the function key this many
# further on, and control twice as many.
CTRL_FKEYS = 10

# Named keys governed by modifyCursorKeys (the cursor and editing keypads) and
# modifyFunctionKeys (F1-F35). At level 4 they report CSI 27 ; mod ; code ~, where the
# code is the key's X keysym moved into the private-use area; Delete reports DEL.
EXTENDED_KEYS = {
    **{
        name: (MODIFY_CURSOR_KEYS, keysym - 0x1D00)
        for name, keysym in (
            ("home", 0xFF50), ("left", 0xFF51), ("up", 0xFF52), ("right", 0xFF53), ("down", 0xFF54),
            ("pageup", 0xFF55), ("pagedown", 0xFF56), ("end", 0xFF57), ("begin", 0xFF58),
            ("select", 0xFF60), ("insert", 0xFF63), ("find", 0xFF68),
        )
    },
    "delete": (MODIFY_CURSOR_KEYS, 0x7F),
    **{f"f{n}": (MODIFY_FUNCTION_KEYS, 0xFFBE + n - 1 - 0x1D00) for n in range(1, 36)},
}  # fmt: skip
# Below level 4, xterm leaves the editing keypad's modifier placement alone.
EDITING_KEYPAD = frozenset({"insert", "delete", "pageup", "pagedown", "find", "select"})


class KeyResources:
    """Eight XTMODKEYS resources (or XTFMTKEYS formats), of which a model may let the host set some."""

    def __init__(self, initial: tuple[int, ...], settable: range | tuple[int, ...]) -> None:
        self.initial = initial
        self.settable = settable
        self.values = list(initial)

    def __getitem__(self, resource: int) -> int:
        return self.values[resource]

    def set(self, params: tuple[int | None, ...]) -> None:
        """CSI > Pp ; Pv m (or f): set a resource, or restore it without Pv. A bare CSI > m restores nothing."""
        resource = param(params, 0)
        if resource in self.settable:
            value = param(params, 1)
            self.values[resource] = self.initial[resource] if value is None else value

    def disable(self, resource: int | None) -> None:
        """CSI > Ps n: disable a resource, or modifyFunctionKeys without Ps."""
        resource = MODIFY_FUNCTION_KEYS if resource is None else resource
        if resource in self.settable:
            self.values[resource] = DISABLED

    def reset(self) -> None:
        self.values[:] = self.initial


def extended_key(code: int, modifier: int, format_: int) -> str:
    """xterm's CSI 27 ; mod ; code ~, or CSI code ; mod u when the resource's format is 1."""
    if format_:
        return f"\x1b[{code};{modifier}u"
    return f"\x1b[27;{modifier};{code}~"


def x_control(char: str) -> str:
    """What Ctrl makes of a character in X: '@'-'~' become C0, a few aliases too, the rest are unchanged."""
    code = ord(char)
    return chr(code & 0x1F) if 0x40 <= code <= 0x7E else _X_CONTROL_ALIASES.get(char, char)


def _is_control(char: str) -> bool:
    code = ord(char)
    return code < 0x20 or 0x7F <= code <= 0x9F


def filter_alt_meta(mods: KeyModifiers, char: str, *, meta_escapes: bool, alt_escapes: bool) -> KeyModifiers:
    """Leave Alt/Meta to the legacy encodings at level 1 (xterm filterAltMeta).

    Escape-prefix modes claim them, a bare Alt/Meta stays legacy, and
    Ctrl-Alt on a control character keeps its emacs meaning.
    """
    control = char not in "\t\r\x1b\x7f" and (0x40 <= ord(char) <= 0x7F or _is_control(char))
    for mask, escapes in ((M.META, meta_escapes), (M.ALT, alt_escapes)):
        if mods & mask:
            if escapes or not mods & ~mask:
                mods &= ~mask
            if control and mods & M.CTRL:
                mods &= ~(mask | M.CTRL)
    return mods


def modify_other_keys(
    char: str, mods: KeyModifiers, level: int, *, backarrow_sends_bs: bool, meta_escapes: bool, alt_escapes: bool
) -> tuple[int, KeyModifiers] | None:
    """The code and modifiers modifyOtherKeys reports a modified character key with, or None for
    the key's legacy encoding.

    Ported from xterm input.c (ModifyOtherKeys, allowedCharModifiers). Level 1
    leaves keys whose modified form already means something alone (Ctrl-letter,
    Shift-printable, Ctrl-2 as NUL, Escape, Backspace); level 2 reports those
    too, except Shift on characters below '@'. The code is the shifted
    character: what the key types without Ctrl.
    """
    if char == BS:
        # xterm's backarrow toggle: a Backspace that sends DEL is reported as DEL, without Ctrl.
        if backarrow_sends_bs == bool(mods & M.CTRL):
            char, mods = DEL, mods & ~M.CTRL
            encode = level >= 2 and bool(mods)
        else:
            encode = level >= 2 and bool(mods & ~M.CTRL)
    elif level >= 2:
        if char == "\t" and mods & M.SHIFT:  # backtab (ISO_Left_Tab)
            encode = bool(mods & ~M.SHIFT)
        elif char in "\t\r\x1b\x7f":
            encode = True
        else:
            char = char.upper() if mods & M.SHIFT and len(char.upper()) == 1 else char
            encode = 0x40 <= ord(char) <= 0x7F or (mods == M.SHIFT and char == " ") or bool(mods & ~M.SHIFT)
    else:
        if not (char == "\t" and mods & M.SHIFT):
            char = char.upper() if mods & M.SHIFT and len(char.upper()) == 1 else char
        mods = filter_alt_meta(mods, char, meta_escapes=meta_escapes, alt_escapes=alt_escapes)
        if char in "\t\r" and not (char == "\t" and mods & M.SHIFT):
            encode = bool(mods)
        elif char in "\t\x1b":  # backtab and Escape are control aliases already
            encode = bool(mods & ~(M.CTRL | M.SHIFT))
        elif char == "\x7f":
            encode = False
        else:
            control_input = 0x40 <= ord(char) <= 0x7F
            alias = _is_control(x_control(char) if mods & M.CTRL else char)
            if control_input and not mods & ~M.CTRL:
                pass
            elif alias:
                mods = mods if mods & ~(M.CTRL | M.SHIFT) else M.NONE
            elif not mods & M.CTRL:
                mods &= ~M.SHIFT
            if control_input:
                encode = mods not in (M.NONE, M.CTRL, M.SHIFT)
            elif alias:
                encode = bool(mods & ~M.CTRL) and mods != M.SHIFT
            else:
                encode = bool(mods)
    return (ord(char), mods) if encode else None
