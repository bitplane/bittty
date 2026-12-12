"""The lock keys (VT510 RM 8.4.2): the Lock key's style, and the terminal's own Caps Lock and Num Lock.

DECSLCK sets the style, which keys the terminal's Lock shifts: Caps Lock (1) shifts the letters,
Shift or no; Shift Lock (2) shifts every key; Reverse Lock (3) shifts the letters unless Shift is
down. Unlocked, Shift shifts.

The VT510 keeps its locks itself (DECCAPSLK and DECNUMLK), where a chrome's keys come with its own.
`LockKeys` keeps what the terminal knows of the chrome's: its locks as its last key said, and an
enhanced PC keyboard's lock keys, once the chrome reports them pressed.
"""

from __future__ import annotations

from dataclasses import replace

from .keys import KeyEvent, KeyModifiers

CAPS_LOCK, SHIFT_LOCK, REVERSE_LOCK = 1, 2, 3
M = KeyModifiers
LOCKS = M.CAPS_LOCK | M.NUM_LOCK


def apply_lock(event: KeyEvent, style: int) -> KeyEvent:
    """A main-array key's text by the terminal's Lock and its style, made again from the key's
    unshifted and shifted characters: the chrome's text is its own lock's. A key without text
    (Ctrl's, a named key's), or whose text is neither of its characters (AltGr's, a compose's), is
    left alone."""
    if event.text is None or len(event.key) != 1:
        return event
    shifted = event.shifted_key or event.key.upper()
    if event.text not in (event.key, shifted):
        return event
    shift = bool(event.modifiers & KeyModifiers.SHIFT)
    if not event.modifiers & KeyModifiers.CAPS_LOCK:
        shifts = shift
    elif event.key.isalpha():
        shifts = not shift if style == REVERSE_LOCK else True
    else:
        shifts = shift or style == SHIFT_LOCK
    return replace(event, text=shifted if shifts else event.key)


def with_locks(event: KeyEvent, locks: KeyModifiers) -> KeyEvent:
    """The key with these locks in place of the chrome's."""
    mods = M(int(event.modifiers) & ~int(LOCKS)) | locks
    return event if mods == event.modifiers else replace(event, modifiers=mods)


class LockKeys:
    """The chrome's locks as the terminal follows them, and an enhanced PC keyboard's lock keys."""

    def __init__(self) -> None:
        self.chrome = M.NONE  # the chrome's Caps Lock and Num Lock, as its last key said
        self.keys = M.NONE  # the PC keyboard's lock keys the chrome has reported: those set their lock instead
        self.caps_held = False  # the PC keyboard's Caps Lock is held: the keys it extends are others
        self.extended = False  # and a key was extended while it was

    def saw(self, event: KeyEvent) -> None:
        """A key from a PC keyboard: once the chrome reports a lock key, that key sets the lock."""
        if event.key == "caps_lock":
            self.keys |= M.CAPS_LOCK
        elif event.key == "num_lock":
            self.keys |= M.NUM_LOCK

    def follow(self, event: KeyEvent, pc_keyboard: bool) -> KeyModifiers:
        """The locks the chrome changed with this key that the terminal follows, as it does the host's
        control: every lock, but on a PC keyboard not one whose key the chrome reports."""
        reported = event.modifiers & LOCKS
        follows = M(int(LOCKS) & ~int(self.keys)) if pc_keyboard else LOCKS
        changed = (reported ^ self.chrome) & follows
        self.chrome = reported
        return changed

    def caps_lock_key(self, event: KeyEvent) -> bool:
        """The PC keyboard's Caps Lock key. Held, it extends the keyboard; pressed and released with no
        extension keystroke between, it toggles the terminal's lock: True."""
        if event.event_type == "repeat":
            return False
        if event.event_type == "press":
            self.caps_held, self.extended = True, False
            return False
        toggles = self.caps_held and not self.extended
        self.caps_held = False
        return toggles
