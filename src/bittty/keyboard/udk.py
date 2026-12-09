"""DEC's programmable keys: DECUDK's strings, and the VT510's DECPFK, DECPAK and DECCKD, in one
memory behind one lock.

A key is held by its KeyEvent name, and a definition by that and a modifier from 1 to 8 (see
keystations.modifier_number). DECUDK's keys are F1-F20 by their VT220 codes; the VT220's are
the shifted F6-F20 only.
"""

from __future__ import annotations

from dataclasses import dataclass

from .keymap import DEC_FUNCTION_CODES

# DECUDK numbers the definable keys F1-F20 by their VT220 codes.
UDK_KEYS = {code: f"f{n}" for n, code in enumerate(DEC_FUNCTION_CODES, 1)}
SEQUENCE = 100  # Table 8-5's function number for a user-defined sequence
# Table 8-5's local functions, and SEQUENCE.
LOCAL_FUNCTIONS = frozenset(
    {0, 1, 2, 3, 5, 7, 8, 9, 10, 11, 20, 21, 24, 25, *range(30, 39), *range(41, 50), *range(51, 55), *range(61, 66)}
) | {SEQUENCE}
NORMAL, LOCAL, REMOTE = 0, 1, 2  # where a user-defined sequence goes: as keyboard data, the screen, the host


@dataclass(frozen=True)
class Definition:
    """What a key does with one modifier: a local function, or with SEQUENCE, a sequence it sends."""

    function: int
    sequence: bytes = b""
    direction: int = NORMAL


@dataclass(frozen=True)
class GraphicDefinition:
    """DECPAK's: a code (hex, or "-" and a diacritical's) or "." for each of the seven states, and
    what the key does with Alt."""

    codes: tuple[str, ...]
    alt: Definition | None = None

    @property
    def size(self) -> int:
        return sum(code != "." for code in self.codes) + (len(self.alt.sequence) if self.alt else 0)


class UserKeys:
    """The programmed keys, the memory they share, and the lock that keeps them."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity  # bytes of key memory
        self.definitions: dict[tuple[str, int], Definition] = {}  # DECUDK's and DECPFK's
        self.graphic: dict[str, GraphicDefinition] = {}  # DECPAK's
        self.copies: dict[str, str] = {}  # DECCKD's: the key whose default each key has
        self.locked = False  # the download lock: DECUDK cannot unlock it, Set-Up can

    @property
    def free(self) -> int:
        used = sum(len(definition.sequence) for definition in self.definitions.values())
        return self.capacity - used - sum(definition.size for definition in self.graphic.values())

    def load(self, clear: int, lock: int, definitions: list[tuple[str, int, Definition]]) -> None:
        """DECUDK — clear all its keys first (0) or only the keys redefined; lock afterwards (0) or not."""
        if self.locked:
            return
        if clear == 0:
            for key in [key for key in self.definitions if key[0] in UDK_KEYS.values()]:
                del self.definitions[key]
        for key, modifier, definition in definitions:
            self.definitions.pop((key, modifier), None)
            if definition.sequence and len(definition.sequence) <= self.free:
                self.define(key, modifier, definition)
        self.locked = lock == 0

    def define(self, key: str, modifier: int, definition: Definition) -> None:
        """DECPFK, one key and modifier; a sequence must fit in the memory left."""
        self.definitions.pop((key, modifier), None)
        if len(definition.sequence) <= self.free:
            self.definitions[key, modifier] = definition
            self.copies.pop(key, None)

    def define_graphic(self, key: str, definition: GraphicDefinition) -> None:
        """DECPAK, one key in all its states."""
        self.graphic.pop(key, None)
        if definition.size <= self.free:
            self.graphic[key] = definition
            self.copies.pop(key, None)

    def copy_default(self, source: str, destination: str) -> None:
        """DECCKD — the destination takes the source's default; onto itself, a key gets its own back."""
        self.restore(destination)
        if source != destination:
            self.copies[destination] = source

    def restore(self, key: str) -> None:
        """A key and all its modifiers back to their default."""
        for held in [held for held in self.definitions if held[0] == key]:
            del self.definitions[held]
        self.graphic.pop(key, None)
        self.copies.pop(key, None)

    def program(self, action: int) -> None:
        """DECPKA — 1 locks the keys; 2 (factory defaults) and 3 (the saved definitions: bittty
        has no Set-Up to save any) clear them, unless they are locked."""
        if action == 1:
            self.locked = True
        elif action in (2, 3) and not self.locked:
            self.clear()

    def clear(self) -> None:
        self.definitions.clear()
        self.graphic.clear()
        self.copies.clear()

    def reset(self) -> None:
        self.clear()
        self.locked = False
