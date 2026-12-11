"""The Lock key's style (DECSLCK, VT510 RM 8.4.2): which keys the terminal's Lock shifts.

Caps Lock (1) shifts the letters, Shift or no; Shift Lock (2) shifts every key; Reverse Lock (3)
shifts the letters unless Shift is down. Unlocked, Shift shifts.
"""

from __future__ import annotations

from dataclasses import replace

from .keys import KeyEvent, KeyModifiers

CAPS_LOCK, SHIFT_LOCK, REVERSE_LOCK = 1, 2, 3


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
