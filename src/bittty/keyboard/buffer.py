"""The keyboard buffer: what a terminal keeps of the keys typed while the host's XOFF stops its line.

Each terminal's is its own hardware. The VT100 keeps the bytes its keys encode, in a 9-byte transmit
buffer, and since any key may be three bytes, it locks "with only seven places filled" (VT100 TM
4.4.9.4). The VT220 and the VT3xx keep none: XOFF locks their keyboard (KeyboardBufferSpec(0)). The
VT420 keeps keystrokes, three bytes of key and modifier state each in a ring of 64, encoded only as
they leave; its firmware (23-068E9-00) locks the keyboard on the 32nd and unlocks it below 30. bittty
sends a buffer's whole content at XON, so where it unlocks never shows.

A locked keyboard drops the keys it would send. Keys that act locally (Hold, Print, Set-Up) never
reach the buffer, as they never reach the line.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .keys import KeyEvent


@dataclass(frozen=True)
class KeyboardBufferSpec:
    """A model's keyboard buffer: what it holds, and how full it locks the keyboard."""

    locks_at: int  # in what it holds: the keyboard locks with this much kept
    holds: Literal["bytes", "keystrokes"] = "bytes"


# The VT100: a 9-byte buffer with three places kept free (VT100 TM 4.4.9.4).
VT100_KEYBOARD_BUFFER = KeyboardBufferSpec(locks_at=7)
# The VT220 and the VT3xx: no buffer; XOFF locks the keyboard.
XOFF_LOCKED_KEYBOARD = KeyboardBufferSpec(locks_at=0)
# The VT420: keystrokes, the 32nd locking (firmware 23-068E9-00, bank 1 0x6C00).
VT420_KEYBOARD_BUFFER = KeyboardBufferSpec(locks_at=32, holds="keystrokes")

Kept = KeyEvent | tuple[str | bytes, ...]  # a keystroke to encode as it leaves, or what it sent


class KeyboardBuffer:
    """One keyboard's buffer: the keys kept while the line is stopped, in order."""

    def __init__(self, spec: KeyboardBufferSpec) -> None:
        self.spec = spec
        self._kept: list[Kept] = []
        self._size = 0

    @property
    def full(self) -> bool:
        """Whether it holds enough to lock the keyboard."""
        return self._size >= self.spec.locks_at

    def keep(self, event: KeyEvent | None, parts: tuple[str | bytes, ...]) -> bool:
        """Keep a key: the keystroke (True), for a buffer of keystrokes, else what it sent. Data no
        keystroke sent (the chrome's text, a pasted string) is kept as sent."""
        if self.spec.holds == "keystrokes":
            self._kept.append(parts if event is None else event)
            self._size += 1
            return event is not None
        self._kept.append(parts)
        self._size += sum(len(part.encode() if isinstance(part, str) else part) for part in parts)
        return False

    def take(self) -> list[Kept]:
        """Everything kept, emptying the buffer."""
        kept, self._kept, self._size = self._kept, [], 0
        return kept

    def clear(self) -> None:
        """Clear Comm: what was kept is gone."""
        self.take()
