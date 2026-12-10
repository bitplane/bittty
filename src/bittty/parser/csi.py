"""CSI (Control Sequence Introducer) controls: the table from sequence to operation.

A control sequence is CSI, then an optional private marker (``? < = >``), parameters
(digits split by ``;``, sub-parameters by ``:``), optional intermediates (``SP`` to
``/``), and a final byte (``@`` to ``~``). The marker and intermediates together are
the sequence's *prefix*; ``(prefix, final)`` names the control, and each control
decodes its parameters into its operation's arguments.

The table is the reference: one row per control, grouped by prefix. Results are
memoized, so lookups here are off the parser's hot path.
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..operations import Operation, param, param_count
from ..style import parse_sgr_with_reset

# Prefix (private markers, then intermediates), parameters, final. A marker after a
# parameter, or a parameter after an intermediate, does not match: the DEC parser ignores
# such a control whole, so CSI - 1 A is nothing, not CUU -1.
# The introducer: ESC [, or the one character 0x9B (U+DC9B is that byte undecoded, as the linux console reads it).
_CONTROL_SEQUENCE = re.compile(r"(?:\x1b\[|[\x9b\udc9b])([<=>?]*)([^ -/<=>?]*)([ -/]*)(.)", re.DOTALL)


def parse_csi_params(data: str) -> tuple[list[int | None], str, str] | None:
    """Split a control sequence like ``\\x1b[?25h`` into (params, prefix, final), or None if malformed.

    An empty parameter is None; so is one that is not ASCII digits, which every handler
    then reads as absent and replaces with its default — never a string, which
    handlers would do arithmetic on. Sub-parameters after ``:`` are dropped.
    """
    match = _CONTROL_SEQUENCE.fullmatch(data)
    if match is None:
        return None
    markers, body, intermediates, final = match.groups()
    params = [_number(part.partition(":")[0]) for part in body.split(";")] if body else []
    return params, markers + intermediates, final


def _number(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() else None


# --- argument decoders: parameters -> operation arguments ---


def none(params):
    return ()


def count(params):
    """A repeat count: missing or zero is one."""
    return (param_count(params),)


def ps(params):
    """A selective parameter: missing is zero."""
    return (param(params, 0, 0),)


def pair(params):
    """Two selective parameters."""
    return (param(params, 0, 0), param(params, 1, 0))


def absolute(params):
    """A 1-based row or column, as a 0-based one."""
    return (param(params, 0, 1) - 1,)


def listed(params):
    """Every parameter, for a handler that reads the list itself."""
    return (tuple(params),)


def position(params):
    """CUP/HVP: 1-based row ; column, as 0-based (column, row)."""
    return (param(params, 1, 1) - 1, param(params, 0, 1) - 1)


def margins(params):
    """DECSTBM: top ; bottom, 0-based; zero, like a missing parameter, is the default."""
    return (param_count(params) - 1, param(params, 1) - 1 if param(params, 1) else None)


def modes(set_mode: bool, private: bool):
    """SM/RM/DECSET/DECRST: the listed modes, whether to set them, whether they are DEC private."""
    return lambda params: (tuple(params), set_mode, private)


def default(value):
    """A single parameter with its own default."""
    return lambda params: (param(params, 0, value),)


# (prefix, final) -> (operation name, argument decoder).
CSI_CONTROLS = {
    # --- ECMA-48 (no prefix) ---
    ("", "@"): ("ICH", count),  # Insert Characters
    ("", "A"): ("CUU", count),  # Cursor Up
    ("", "B"): ("CUD", count),  # Cursor Down
    ("", "C"): ("CUF", count),  # Cursor Forward
    ("", "D"): ("CUB", count),  # Cursor Backward
    ("", "E"): ("CNL", count),  # Cursor Next Line
    ("", "F"): ("CPL", count),  # Cursor Previous Line
    ("", "G"): ("CHA", absolute),  # Cursor Horizontal Absolute
    ("", "H"): ("CUP", position),  # Cursor Position
    ("", "I"): ("CHT", count),  # Cursor Horizontal (forward) Tab
    ("", "J"): ("ED", ps),  # Erase in Display
    ("", "K"): ("EL", ps),  # Erase in Line
    ("", "L"): ("IL", count),  # Insert Lines
    ("", "M"): ("DL", count),  # Delete Lines
    ("", "P"): ("DCH", count),  # Delete Characters
    ("", "S"): ("SU", count),  # Scroll Up
    ("", "U"): ("NP", count),  # Next Page
    ("", "V"): ("PP", count),  # Preceding Page
    ("", "W"): ("CTC", ps),  # Cursor Tabulation Control
    ("", "X"): ("ECH", count),  # Erase Characters
    ("", "Z"): ("CBT", count),  # Cursor Backward Tab
    ("", "`"): ("HPA", absolute),  # Horizontal Position Absolute
    ("", "a"): ("HPR", count),  # Horizontal Position Relative
    ("", "b"): ("REP", count),  # Repeat the preceding graphic character
    ("", "d"): ("VPA", absolute),  # Vertical Position Absolute
    ("", "e"): ("VPR", count),  # Vertical Position Relative
    ("", "f"): ("HVP", position),  # Horizontal and Vertical Position
    ("", "g"): ("TBC", ps),  # Tab Clear
    ("", "h"): ("SM", modes(True, False)),  # Set Mode
    ("", "i"): ("MC", ps),  # Media Copy
    ("", "j"): ("HPB", count),  # Horizontal Position Backward
    ("", "k"): ("VPB", count),  # Vertical Position Backward
    ("", "l"): ("RM", modes(False, False)),  # Reset Mode
    ("", "p"): ("CURSOR_97801", ps),  # screen: a Siemens 97801's cursor off (6) and on (7)
    ("", "q"): ("DECLL", lambda params: (tuple(params) or (0,),)),  # Load LEDs
    ("", "r"): ("DECSTBM", margins),  # Set Top and Bottom Margins
    ("", "s"): ("DECSLRM", listed),  # Set Left and Right Margins; Save Cursor (SCOSC) without margin mode
    ("", "t"): ("XTWINOPS", listed),  # xterm window manipulation and reports
    ("", "u"): ("RESTORE", none),  # Restore Cursor (SCORC)
    ("", "x"): ("DECREQTPARM", ps),  # Request Terminal Parameters (VT100)
    ("", "y"): ("DECTST", listed),  # Invoke Confidence Test
    ("", "]"): ("LINUX_SETTERM", listed),  # linux console setterm hardware directives
    ("", "^"): ("SD_MISPRINT", count),  # SD as ECMA-48's fifth edition misprinted it; xterm keeps it
    # --- DEC private (?) ---
    ("?", "J"): ("DECSED", ps),  # Selective Erase in Display
    ("?", "K"): ("DECSEL", ps),  # Selective Erase in Line
    ("?", "S"): ("XTSMGRAPHICS", listed),  # xterm: set or request graphics attributes
    ("?", "W"): ("DECST8C", none),  # Set a tab stop every 8 columns
    ("?", "c"): ("LINUX_CURSOR", lambda params: tuple(param(params, i, 0) for i in range(3))),  # linux: cursor type
    ("?", "h"): ("DECSET", modes(True, True)),  # DEC Private Mode Set
    ("?", "i"): ("DECMC", ps),  # Media Copy (DEC)
    ("?", "l"): ("DECRST", modes(False, True)),  # DEC Private Mode Reset
    ("?", "m"): ("XTQMODKEYS", listed),  # query key-modifier options
    ("?", "r"): ("XTRESTORE", listed),  # restore DEC private modes
    ("?", "s"): ("XTSAVE", listed),  # save DEC private modes
    ("?", "u"): ("KITTY_QUERY", none),  # kitty keyboard: query flags
    # --- xterm and kitty (> < =) ---
    (">", "c"): ("DA2", ps),  # Secondary Device Attributes
    (">", "f"): ("XTFMTKEYS", listed),  # set key-format options
    (">", "g"): ("XTQFMTKEYS", listed),  # query key-format options
    (">", "m"): ("XTMODKEYS", listed),  # set key-modifier options
    (">", "n"): ("XTDISABLEMODKEYS", listed),  # disable a key-modifier option
    (">", "p"): ("XTSMPOINTER", listed),  # pointer mode
    (">", "q"): ("XTVERSION", ps),  # report terminal name and version
    (">", "t"): ("XTSMTITLE", listed),  # set title modes
    (">", "T"): ("XTRMTITLE", listed),  # reset title modes
    (">", "u"): ("KITTY_PUSH", ps),  # kitty keyboard: push flags
    ("<", "u"): ("KITTY_POP", default(1)),  # kitty keyboard: pop entries
    ("=", "c"): ("DA3", ps),  # Tertiary Device Attributes
    ("=", "u"): ("KITTY_SET", lambda params: (param(params, 0, 0), param(params, 1, 1))),  # flags ; mode
    # --- SP intermediate ---
    (" ", "@"): ("SL", count),  # Scroll Left
    (" ", "A"): ("SR", count),  # Scroll Right
    (" ", "P"): ("PPA", count),  # Page Position Absolute
    (" ", "Q"): ("PPR", count),  # Page Position Relative
    (" ", "R"): ("PPB", count),  # Page Position Backward
    (" ", "p"): ("DECSSCLS", ps),  # Set Scroll Speed
    (" ", "q"): ("DECSCUSR", ps),  # Set Cursor Style
    (" ", "t"): ("DECSWBV", ps),  # Set Warning Bell Volume
    (" ", "u"): ("DECSMBV", ps),  # Set Margin Bell Volume
    (" ", "v"): ("DECSLCK", ps),  # Set Lock Key Style
    (" ", "}"): ("DECKBD", pair),  # Keyboard Language Selection
    # --- ! " # intermediates ---
    ("!", "p"): ("DECSTR", none),  # Soft Terminal Reset
    ('"', "p"): ("DECSCL", listed),  # Set Conformance Level
    ('"', "q"): ("DECSCA", ps),  # Select Character Protection Attribute
    ('"', "u"): ("DECSTRL", listed),  # Set Transmit Rate Limit
    ('"', "v"): ("DECRQDE", none),  # Request Displayed Extent
    ("#", "P"): ("XTPUSHCOLORS", listed),  # push the colour palette, or put it in slots
    ("#", "Q"): ("XTPOPCOLORS", listed),  # pop the colour palette, or take it from slots
    ("#", "R"): ("XTREPORTCOLORS", listed),  # report the colour stack's depth
    ("#", "S"): ("XTTITLEPOS", listed),  # report the title stack's depth
    ("#", "p"): ("XTPUSHSGR", listed),  # xterm's other names for # { and # }
    ("#", "q"): ("XTPOPSGR", listed),
    ("#", "{"): ("XTPUSHSGR", listed),  # push SGR attributes
    ("#", "|"): ("XTREPORTSGR", listed),  # report the rendition common to a rectangle
    ("#", "}"): ("XTPOPSGR", listed),  # pop SGR attributes
    # --- + intermediate ---
    ("+", "p"): ("DECSR", lambda params: (param(params, 0),)),  # Secure Reset; with Pr, confirmed
    # --- , intermediate ---
    (",", "p"): ("DECLTOD", lambda params: (param(params, 0, 8), param(params, 1, 0))),  # Load Time of Day
    (",", "q"): ("DECTID", lambda params: (param(params, 0),)),  # Select Terminal ID; missing selects none
    ("+", "r"): ("DECSMKR", listed),  # Select Modifier Key Reporting
    (",", "u"): ("DECRQKT", ps),  # Key Type Inquiry
    (",", "w"): ("DECRQKD", pair),  # Request Key Definition
    # --- $ intermediate ---
    ("$", "p"): ("DECRQM_ANSI", lambda params: (param(params, 0, 0), False)),  # Request ANSI Mode
    ("?$", "p"): ("DECRQM", lambda params: (param(params, 0, 0), True)),  # Request DEC Private Mode
    ("$", "r"): ("DECCARA", listed),  # Change Attributes in Rectangular Area
    ("$", "s"): ("DECSPRTT", listed),  # Select Printer Type
    ("$", "t"): ("DECRARA", listed),  # Reverse Attributes in Rectangular Area
    ("$", "u"): ("DECRQTSR", pair),  # Request Terminal State Report, and the colour table's coordinates
    ("$", "v"): ("DECCRA", listed),  # Copy Rectangular Area
    ("$", "w"): ("DECRQPSR", ps),  # Request Presentation State Report
    ("$", "x"): ("DECFRA", listed),  # Fill Rectangular Area
    ("$", "z"): ("DECERA", listed),  # Erase Rectangular Area
    ("$", "{"): ("DECSERA", listed),  # Selective Erase Rectangular Area
    ("$", "|"): ("DECSCPP", default(80)),  # Select Columns Per Page
    ("$", "}"): ("DECSASD", ps),  # Select Active Status Display
    ("$", "~"): ("DECSSDT", ps),  # Select Status Display Type
    # --- & ' ) intermediates ---
    ("&", "u"): ("DECRQUPSS", none),  # Request User-Preferred Supplemental Set
    ("'", "w"): ("DECEFR", listed),  # Enable Filter Rectangle
    ("'", "z"): ("DECELR", pair),  # Enable Locator Reporting
    ("'", "{"): ("DECSLE", listed),  # Select Locator Events
    ("'", "|"): ("DECRQLP", ps),  # Request Locator Position
    ("'", "}"): ("DECIC", count),  # Insert Columns
    ("'", "~"): ("DECDC", count),  # Delete Columns
    (")", "p"): ("DECSDPT", listed),  # Select Digital Printed Data Type
    # --- * + intermediates ---
    ("*", "p"): ("DECSPPCS", listed),  # Select ProPrinter Character Set
    ("*", "r"): ("DECSCS", listed),  # Select Communication Speed
    ("*", "s"): ("DECSFC", listed),  # Select Flow Control
    ("*", "u"): ("DECSCP", listed),  # Select Communication Port
    ("*", "x"): ("DECSACE", ps),  # Select Attribute Change Extent
    ("*", "y"): ("DECRQCRA", listed),  # Request Checksum of Rectangular Area
    ("*", "z"): ("DECINVM", ps),  # Invoke Macro
    ("*", "|"): ("DECSNLS", ps),  # Set Number of Lines per Screen
    ("*", "}"): ("DECLFKC", listed),  # Local Function Key Control
    ("+", "w"): ("DECSPP", listed),  # Set Port Parameter
    ("+", "x"): ("DECRQPKFM", none),  # Program Key Free Memory Inquiry
    ("+", "z"): ("DECPKA", ps),  # Program Key Action
}

# Requests whose operation depends on their first parameter: (prefix, final) -> Ps -> row.
CSI_REQUESTS = {
    ("", "c"): {0: ("DA1", ps)},  # Primary Device Attributes
    ("", "n"): {  # Device Status Report
        5: ("DSR", ps),  # operating status
        6: ("CPR", ps),  # Cursor Position Report
    },
    ("?", "n"): {  # Device Status Report (DEC)
        5: ("DSR_DEC_STATUS", ps),  # the linux console's operating status
        6: ("DECXCPR", ps),  # Extended Cursor Position Report
        15: ("DSR_PRINTER", ps),  # printer status
        25: ("DSR_USER_KEYS", none),  # UDK lock status
        26: ("DSR_KEYBOARD", none),  # keyboard language
        55: ("DSR_LOCATOR_STATUS", none),  # is there a locator
        56: ("DSR_LOCATOR_TYPE", none),  # what kind of locator
        75: ("DSR_DATA_INTEGRITY", none),  # communication errors on the line
        85: ("DSR_SESSIONS", none),  # multiple-session configuration
        62: ("DSR_MACRO_SPACE", none),  # DECMSR: macro space
        63: ("DSR_MEMORY_CHECKSUM", lambda params: (param(params, 1, 0),)),  # DECCKSR: memory checksum
        996: ("DSR_COLOUR_SCHEME", none),  # Contour: are the terminal's colours dark or light
    },
}


def _scroll_down_or_highlight(params):
    """xterm: CSI T with one parameter, not zero, scrolls down; any other is highlight mouse tracking."""
    if len(params) > 1 or params == [0]:
        return ("XTHIMOUSE", listed)  # func ; startx ; starty ; firstrow ; lastrow
    return ("SD", count)  # Scroll Down


# Controls whose operation depends on how many parameters they have: (prefix, final) -> chooser.
CSI_CHOSEN = {("", "T"): _scroll_down_or_highlight}


def _row(prefix: str, final: str, params):
    chooser = CSI_CHOSEN.get((prefix, final))
    if chooser is not None:
        return chooser(params)
    return CSI_CONTROLS.get((prefix, final)) or CSI_REQUESTS.get((prefix, final), {}).get(param(params, 0, 0))


@lru_cache(maxsize=4096)
def parse_csi_operation(raw: str) -> Operation | None:
    """The operation a complete control sequence names, or None when it names none.

    Cached: real terminal traffic repeats a small CSI vocabulary (a full-screen TUI
    session uses a few hundred distinct sequences), and Operation is frozen with
    immutable args, so one instance per distinct sequence is safe to share.
    """
    parsed = parse_csi_params(raw)
    if parsed is None:
        return None
    params, prefix, final = parsed
    if (prefix, final) == ("", "m"):  # SGR reads the raw text itself: colours have sub-parameters
        return Operation("SGR", parse_sgr_with_reset(raw), raw)
    # A control with no row is nothing: xterm 407 acts on no CSI ? but those above, so CSI ? 3 g is not TBC.
    row = _row(prefix, final, params)
    if row is None:
        return None
    name, decode = row
    return Operation(name, decode(params), raw)
