"""Mouse facts the chrome reports, and xterm's numbering of the buttons on the wire.

A chrome says what the pointer did with a MouseEvent: where (in cells, and in pixels if
it knows), which button, and which modifiers were held (KeyModifiers, the same as for a
key). The mouse device decides what, if anything, the child is told.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from .keyboard.keys import KeyModifiers


class MouseButton(Enum):
    """A mouse button, numbered as X11 numbers them: the wheel's notches are buttons 4-7."""

    LEFT = 1
    MIDDLE = 2
    RIGHT = 3
    WHEEL_UP = 4
    WHEEL_DOWN = 5
    WHEEL_LEFT = 6
    WHEEL_RIGHT = 7
    BACK = 8
    FORWARD = 9
    BUTTON_10 = 10
    BUTTON_11 = 11

    @property
    def is_wheel(self) -> bool:
        """A wheel notch: pressed, never held or released."""
        return 4 <= self.value <= 7


@dataclass(frozen=True, slots=True)
class MouseEvent:
    """What the pointer did, as the chrome saw it.

    ``x`` and ``y`` are the 1-based cell under the pointer; ``pixel`` is its 0-based
    pixel position in the text area, when the chrome knows it. A move names no button:
    the mouse device remembers which are held.
    """

    x: int
    y: int
    event_type: Literal["press", "release", "move"]
    button: MouseButton | None = None
    modifiers: KeyModifiers = KeyModifiers.NONE
    pixel: tuple[int, int] | None = None

    def __post_init__(self):
        if self.event_type not in ("press", "release", "move"):
            raise ValueError("invalid mouse event type")
        if (self.button is None) != (self.event_type == "move"):
            raise ValueError("a press or release names its button; a move does not")


# xterm's button field: buttons 1-3 are 0-2, the wheel's 4-7 are 64-67, and 8-11 are 128-131.
# The mouse device encodes with it; a chrome decoding its own venue's reports reads it back.


def xterm_button(button: MouseButton) -> int:
    """The button's number in an xterm mouse report's Cb field, before modifiers and motion."""
    n = button.value
    return n - 1 if n < 4 else n + 60 if n < 8 else n + 120


def button_from_xterm(code: int) -> MouseButton | None:
    """The button an xterm Cb code (modifier and motion bits cleared) names; 3 names none."""
    if code == 3:
        return None
    return MouseButton(code + 1 if code < 64 else code - 60 if code < 128 else code - 120)
