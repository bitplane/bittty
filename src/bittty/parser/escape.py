"""Escape sequences: ESC and one final character, or ESC, an intermediate and a final."""

from __future__ import annotations

from ..operations import Operation

# ESC final -> operation name. ESC N and ESC O (SS2, SS3) have scanner patterns of their own.
ESCAPE_OPERATION_NAMES = {
    "c": "RIS",  # Reset to Initial State
    "D": "IND",  # Index
    "M": "RI",  # Reverse Index
    "6": "DECBI",  # Back Index
    "7": "SAVE",  # DECSC: Save Cursor
    "8": "RESTORE",  # DECRC: Restore Cursor
    "9": "DECFI",  # Forward Index
    "=": "DECKPAM",  # application keypad
    ">": "DECKPNM",  # numeric keypad
    "\\": "ST",  # String Terminator, with no string to end
    "E": "NEL",  # Next Line
    "H": "HTS",  # Horizontal Tab Set
    "V": "SPA",  # Start of Protected Area
    "W": "EPA",  # End of Protected Area
    "Z": "DA1",  # DECID — obsolete "identify", answered like primary DA
    "l": "HP_MEMORY_LOCK",  # HP: lock the lines above the cursor
    "m": "HP_MEMORY_UNLOCK",
    "g": "VISUAL_BELL",  # GNU screen's
    # Locking shifts (ISO 2022): invoke a G-set into GL (n/o) or GR (~/}/|) persistently.
    "n": "LS2",  # G2 -> GL
    "o": "LS3",  # G3 -> GL
    "~": "LS1R",  # G1 -> GR
    "}": "LS2R",  # G2 -> GR
    "|": "LS3R",  # G3 -> GR
}


def parse_escape_operation(data: str) -> Operation | None:
    """The operation ESC x names, or None."""
    name = ESCAPE_OPERATION_NAMES.get(data[1])
    return Operation(name, (), data) if name is not None else None


_HASH_OPERATION_NAMES = {
    "3": "DECDHL_TOP",  # double-height line, top half
    "4": "DECDHL_BOTTOM",  # double-height line, bottom half
    "5": "DECSWL",  # single-width line (the reset)
    "6": "DECDWL",  # double-width line
    "8": "DECALN",  # screen alignment test
}


def parse_hash_operation(data: str) -> Operation | None:
    """The operation an ESC # n line-size / alignment sequence names, or None."""
    name = _HASH_OPERATION_NAMES.get(data[2])
    return Operation(name, (), data) if name is not None else None


# ESC intermediate -> (the G-set it designates, the prefix stored on 96-character set designators).
CHARSET_OPERATION_NAMES = {
    "(": ("SCS_G0", ""),
    ")": ("SCS_G1", ""),
    "*": ("SCS_G2", ""),
    "+": ("SCS_G3", ""),
    "-": ("SCS_G1", "96"),
    ".": ("SCS_G2", "96"),
    "/": ("SCS_G3", "96"),
}


def parse_charset_operation(data: str) -> Operation:
    """A charset designation: ESC, the G-set's intermediate, and the set's designator."""
    name, size = CHARSET_OPERATION_NAMES[data[1]]
    return Operation(name, (size + data[2:],), data)
