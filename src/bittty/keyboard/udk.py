"""DEC's programmable keys: DECUDK's strings, and the VT510's DECPFK, DECPAK and DECCKD, in one
memory behind one lock.

A key is held by its KeyEvent name, and a definition by that and a modifier from 1 to 8 (see
keystations.modifier_number). DECUDK's keys are F1-F20 by their VT220 codes; the VT220's are
the shifted F6-F20 only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .keymap import DEC_FUNCTION_CODES
from .keystations import is_graphic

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


def definition(function: str, sequence: str | None, direction: str | None) -> Definition | None:
    """DECPFK's and DECPAK's Function/UDS/Direction, or None if they are not one of Table 8-5's
    local functions, or a sequence of 255 bytes at most with a direction from 0 to 2."""
    function, direction = int(function), int(direction or 0)
    sequence = bytes.fromhex(sequence or "")
    if function not in LOCAL_FUNCTIONS or direction > 2 or len(sequence) > 255:
        return None
    return Definition(function, sequence if function == SEQUENCE else b"", direction)


def udk_definitions(
    entries: list[tuple[int, bytes, int | None]], modifier: int | None, *, vt510: bool, pc_layout: bool
) -> list[tuple[str, int, Definition]] | None:
    """DECUDK's keys, each a key, modifier and sequence. The VT220's defines shifted F6-F20. The
    VT510's defines F1-F20, unshifted (Ps3 1) or shifted (0, 2 or none), and with Alt (3, 4) on the
    PC layout only, each with a direction. None: the whole control is ignored."""
    if vt510:
        modifier = {None: 2, 0: 2, 1: 1, 2: 2, 3: 3, 4: 4}.get(modifier)
        if modifier is None or (modifier > 2 and not pc_layout):
            return None
    elif modifier is not None:
        return None
    definitions = []
    for code, sequence, direction in entries:
        key = UDK_KEYS.get(code)
        if key is None or direction not in (None, 0, 1, 2):
            continue
        if not vt510 and (direction is not None or int(key[1:]) < 6):
            continue
        definitions.append((key, modifier or 2, Definition(SEQUENCE, sequence, direction or 0)))
    return definitions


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

    def program_function_keys(self, text: str, stations: dict[int, str]) -> None:
        """DECPFK — Key/Modifier/Function/UDS/Direction;... A malformed entry is left out."""
        if self.locked:
            return
        for entry in text.split(";"):
            match = re.fullmatch(r"([0-9]+)/([0-9]*)/([0-9]+)(?:/((?:[0-9A-Fa-f]{2})*)(?:/([0-9]*))?)?", entry)
            if match is None:
                continue
            station, modifier, *action = match.groups()
            key = stations.get(int(station))
            programmed = definition(*action)
            modifier = int(modifier or 0) or 1
            if key is not None and not is_graphic(key) and programmed is not None and modifier <= 8:
                self.define(key, modifier, programmed)

    def program_alphanumeric_keys(self, text: str, stations: dict[int, str]) -> None:
        """DECPAK — Key/the seven states' codes/Alt's Function/UDS/Direction;..."""
        if self.locked:
            return
        for entry in text.split(";"):
            match = re.fullmatch(
                r"([0-9]+)/((?:-?[0-9A-Fa-f]{2}|\.)*)(?:/([0-9]*)(?:/((?:[0-9A-Fa-f]{2})*)(?:/([0-9]*))?)?)?", entry
            )
            if match is None:
                continue
            station, codes, function, sequence, direction = match.groups()
            key = stations.get(int(station))
            codes = [code.upper() for code in re.findall(r"-?[0-9A-Fa-f]{2}|\.", codes)]
            alt = definition(function, sequence, direction) if function else None
            if key is None or not is_graphic(key) or len(codes) > 7 or (function and alt is None):
                continue
            self.define_graphic(key, GraphicDefinition((*codes, *"." * (7 - len(codes))), alt))

    def copy_key_defaults(self, text: str, stations: dict[int, str]) -> None:
        """DECCKD — Source/Destination;... : the destination does what the source does by default."""
        if self.locked:
            return
        for entry in text.split(";"):
            match = re.fullmatch(r"([0-9]+)/([0-9]+)", entry)
            if match is not None:
                source, destination = (stations.get(int(station)) for station in match.groups())
                if source is not None and destination is not None:
                    self.copy_default(source, destination)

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
