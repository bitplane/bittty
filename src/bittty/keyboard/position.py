"""Key position mode (DECKPM): the VT510 reports where on the LK401 each key is, not what it means.

DECEKBD's report is an APC string: ":", a key's position (keystations.ISO_POSITIONS), and when it
changed, the eight modifier keys' state as two hex digits. The string stays open, and each keystroke
after it adds "/" and its position, or "." for a repeat of the last; a change of state starts a new
report. DECSMKR says what each modifier key does: modifies (1), changing the state, or reports its
transitions (2), a keystroke itself, or nothing (3). Releases of other keys, and keys the LK401 does
not have, send nothing.
"""

from __future__ import annotations

from .keys import KeyEvent, KeyModifiers
from .keystations import ISO_POSITIONS, MODIFIER_FUNCTIONS, MODIFIER_KEYS, UNSHIFTED
from .kitty import ALIASES

Keystroke = tuple[str, int, bool]  # a position, the modifier state with it, and whether it repeats


class KeyPositionReports:
    """The modifier keys held, what DECSMKR made of each, and what the open report has said."""

    def __init__(self) -> None:
        self.modifier_functions = dict(MODIFIER_FUNCTIONS)  # DECSMKR's, for each modifier key
        self._held: set[str] = set()  # the modifier keys down, as their own key events said, whatever they do
        self._reported_state: int | None = None  # the modifier state the host last heard
        self._last_position: str | None = None  # the open report's last keystroke, for a repeat

    def select_modifier_keys(self, params: list[int | None]) -> None:
        """DECSMKR — Pm;Pf pairs: modifier key Pm (0: all eight) modifies (Pf 1), reports its
        transitions (2), or does nothing (3); 0 restores its default. A pair that is not one is skipped."""
        for key, function in zip(params[::2], params[1::2], strict=False):
            key, function = key or 0, function or 0
            if key > 8 or function > 3:
                continue
            for number in range(1, 9) if key == 0 else (key,):
                self.modifier_functions[number] = function or MODIFIER_FUNCTIONS[number]

    def restore_modifier_keys(self) -> None:
        self.modifier_functions = dict(MODIFIER_FUNCTIONS)

    def end(self) -> None:
        """The report ended: the next starts with the modifier state."""
        self._reported_state = self._last_position = None

    def keystroke(self, event: KeyEvent) -> Keystroke | None:
        """The keystroke a key event makes, if any. A modifier key that modifies makes one only when
        it changes the state; one that reports makes one on each transition."""
        key = ALIASES.get(event.key, event.key)
        key = UNSHIFTED.get(key, key.lower()) if key not in ISO_POSITIONS and len(key) == 1 else key
        repeat = event.event_type == "repeat"
        modifier = MODIFIER_KEYS.get(key)
        if modifier is not None:
            function = self.modifier_functions[modifier.number]
            mods = event.modifiers & ~modifier.flag
            if event.event_type == "release":
                self._held.discard(key)
            else:
                self._held.add(key)
            state = self._modifier_state(mods)
            if function == 1 and not repeat and state != self._reported_state:
                return modifier.position, state, False
            if function == 2:
                return modifier.position, state, repeat
            return None
        position = ISO_POSITIONS.get(key)
        if position is None or event.event_type == "release":
            return None
        return position, self._modifier_state(event.modifiers), repeat

    def encode(self, keystroke: Keystroke, *, report_open: bool) -> tuple[bool, tuple[str, ...]]:
        """What a keystroke sends: (True, the body of a new report), which ends any open one, or
        (False, what it adds to the open one)."""
        position, state, repeat = keystroke
        if report_open and state == self._reported_state:
            body = (".",) if repeat and position == self._last_position else ("/", position)
            new = False
        else:
            body = (":", position, f"{state:02X}" if state != self._reported_state else "")
            new = True
        self._reported_state, self._last_position = state, position
        return new, body

    def _modifier_state(self, mods: KeyModifiers) -> int:
        """DECEKBD's mm: the modifying keys held, as their own events said, and for a modifier the
        chrome gave only as a flag, its left key (its only one, for Lock and Ctrl)."""
        state = 0
        for name, key in MODIFIER_KEYS.items():
            if self.modifier_functions[key.number] != 1:
                continue
            if name in self._held:
                state |= key.bit
            elif mods & key.flag and name.startswith(("left_", "caps")) and not self._held_flag(key.flag):
                state |= key.bit
        return state

    def _held_flag(self, flag: KeyModifiers) -> bool:
        """Whether a key of this flag is down, so the flag is that key's, not the left one's."""
        return any(MODIFIER_KEYS[name].flag == flag for name in self._held)
