"""DEC's terminals: the VT100 and VT102, the VT220, the VT320 and VT340, the VT420 and the VT510.

Each from its manuals, which the comments cite: its modes, character sets, renditions and the levels
DECSCL selects, and the hardware behind them (fonts, page memory, the keyboard and host line)."""

from __future__ import annotations

from ..colour.palette import vt340_palette
from ..connections.buffers import VT420_TRANSMIT_BUFFER
from ..connections.serial_line import FlowControl, SerialLine
from ..console.speaker import VT510_BELL_VOLUMES
from ..devices.modes import (
    DECAAM,
    DECANM,
    DECARM,
    DECAWM,
    DECBKM,
    DECCANSM,
    DECCAPSLK,
    DECCKM,
    DECCOLM,
    DECCRTSM,
    DECHCCM,
    DECINLM,
    DECKLHIM,
    DECKPM,
    DECLRMM,
    DECNCSM,
    DECNKM,
    DECNRCM,
    DECNULM,
    DECNUMLK,
    DECOM,
    DECOSCNM,
    DECPCCM,
    DECRLM,
    DECSCLM,
    DECSCNM,
    DECSDM,
    DECTCEM,
    HEM,
    IRM,
    KAM,
    LNM,
    SRM,
)
from ..graphics.sixel import VT340_REGISTERS, eight_bit
from ..keyboard.buffer import VT100_KEYBOARD_BUFFER, VT420_KEYBOARD_BUFFER, XOFF_LOCKED_KEYBOARD
from ..keyboard.keymap import VT100_KEYMAP, VT220_KEYMAP, VT320_KEYMAP, VT420_KEYMAP, VT510_KEYMAP
from ..options import (
    DEC_ANSWERBACK,
    DEC_CLOCK,
    DEC_COMM_REPORTS,
    DEC_DISPLAYED_EXTENT,
    DEC_EXTENDED_CPR,
    DEC_KEY_MEMORY,
    DEC_KEY_POSITION,
    DEC_KEY_PROGRAMMING,
    DEC_KEYBOARD_DIALECT,
    DEC_KEYBOARD_LEDS,
    DEC_LOCAL_FUNCTION_KEYS,
    DEC_LOCK_KEY_STYLE,
    DEC_PRINTER_PORT,
    DEC_SCREEN_LINES,
    DEC_SCROLL_SPEED,
    DEC_STATUS_LINE,
    DEC_TERMINAL_STATE,
    DEC_UPSS,
    DEC_USER_KEYS,
    ECMA_PROTECTION,
    ECMA_SCROLL,
    ECMA_SHIFT,
    LOCATOR_PORT,
    VT100_CONTROLS,
    VT100_LINE_REPORT,
    VT102_CONTROLS,
    VT220_CONTROLS,
    VT320_CONTROLS,
    VT420_CONTROLS,
    VT510_COMM_PORTS,
    VT510_CONTROLS,
    VT510_PRINTER_PORT,
)
from ..text.charsets import CHARSETS, NATIONAL_SETS
from .base import (
    SET_UP_CRM,
    UNIMPLEMENTED_ANSI_MODES,
    Model,
    OperatingLevels,
    Repertoire,
    SixelGraphics,
    SoftFonts,
    fixed_at,
    from_level,
)

# Each model's repertoire: the modes its documentation lists that bittty implements.
# What the VT100 and its successors share.
_DEC_BASE_MODES = frozenset({LNM, DECCKM, DECANM, DECCOLM, DECSCLM, DECSCNM, DECOM, DECAWM, DECARM})
VT100_MODES = _DEC_BASE_MODES | {DECINLM}  # its successors never list interlace
VT102_MODES = _DEC_BASE_MODES | {IRM}
VT220_MODES = VT102_MODES | {KAM, SRM, DECTCEM, DECNRCM}
VT320_MODES = VT220_MODES | {DECNKM}
VT420_MODES = VT320_MODES | {DECBKM, DECKPM, DECLRMM, DECPCCM}
VT510_MODES = VT420_MODES | {
    DECRLM, DECNCSM, DECCRTSM, DECAAM, DECCANSM, DECNULM, DECOSCNM, DECNUMLK, DECCAPSLK, DECKLHIM,
}  # fmt: skip

# One buffer of 94 characters; the 7 x 10 matrix is its default (VT220 RM 4.16). 132 columns
# is the VT240's cell, as Windows Terminal's FontBuffer.cpp has it.
VT220_FONTS = SoftFonts(cells={1: (10, 10), 2: (6, 10)}, sizes=(94,), default_matrix=4)
VT320_FONTS = SoftFonts(cells={1: (15, 12), 2: (9, 12)})  # FontBuffer.cpp's
# "The control string does not affect the characters currently on the screen" (EK-VT3XX-TP-002),
# and VT220 fonts are drawn twice as tall (hackerb9's vt340test, apl/aplfontb9).
VT340_FONTS = SoftFonts(cells={1: (10, 20), 2: (6, 20)}, stretches_vt200=True, keeps_shown=True)
_VT500_CELLS = {1: (10, 16), 2: (6, 16), 11: (10, 10), 12: (6, 10), 21: (10, 8), 22: (6, 8)}  # VT510 RM table 5-4
VT420_FONTS = SoftFonts(cells=_VT500_CELLS, stretches_vt200=True)
VT510_FONTS = SoftFonts(cells=_VT500_CELLS, buffers=2, stretches_vt200=True)

# DEC's terminals have VT100 mode, level 1, and their own level, which includes those between. What
# VT100 mode ignores is from each manual; that it has no soft character sets is fonts.py's, and it
# has "only ASCII, national replacement characters, and DEC special graphics" (VT220 RM table 4-3,
# EK-VT3XX-TP-002 "Level 1"). DECSCL soft-resets, but on the VT510 "the terminal performs a hard
# reset (RIS)".
_VT100_MODE_LOCKING_SHIFTS = ("LS1R", "LS2", "LS2R", "LS3", "LS3R")
_BEYOND_VT100_MODE = ("<", *sorted(CHARSETS.keys() - NATIONAL_SETS.keys() - {"B", "0"}))
VT220_LEVELS = OperatingLevels(  # VT220 RM ch. 4: "(VT200 mode only)", and no G2 or G3 in VT100 mode
    steps=(61, 62),
    controls=from_level(
        62, "ICH", "ECH", "DECSED", "DECSEL", "DECSCA", "SCS_G2", "SCS_G3", *_VT100_MODE_LOCKING_SHIFTS
    ),
    charsets=from_level(62, *_BEYOND_VT100_MODE),
    # Table 4-3: "The 8th bit of all received characters is set to zero"; the keyboard "Sends ASCII only";
    # and the special function keys and six editing keys "do not operate (except F11, F12, and F13)".
    features=from_level(62, "EIGHT_BIT_CHARACTERS", "FUNCTION_KEYS"),
)
VT300_LEVELS = OperatingLevels(  # EK-VT3XX-TP-002, table 4-1, "Control Functions Ignored in Level 1"
    steps=(61, 63),
    controls=from_level(63, "DECRQPSR", "DECRSPS_CIR", "DECRSPS_TABS", "DECRQTSR", "DECRSTS", "DECRSTS_CTR", "DECRQDE")
    | from_level(63, "DECRQM", "DECRQM_ANSI", "DECRQSS", "DECSASD", "DECSSDT", "DECSCA", "DECSED", "DECSEL", "DECSTR")
    | from_level(63, "DECUDK", "DSR_LOCATOR_STATUS", "DSR_LOCATOR_TYPE", "DSR_USER_KEYS", "DSR_KEYBOARD", "ECH", "ICH")
    | from_level(63, "S7C1T", "S8C1T", *_VT100_MODE_LOCKING_SHIFTS),
    controls_until=from_level(61, "DECID"),  # "In VT300 mode, the terminal ignores DECID."
    charsets=from_level(63, *_BEYOND_VT100_MODE),
    renditions=from_level(63, 22, 24, 25, 27, 28),  # table 7-1
    # Level 1: "sets the eighth bit of all received characters to 0", "The keyboard only sends 7-bit ASCII
    # characters", and the special-function keys (but F11-F13), six editing keys and UDKs "do not operate".
    features=from_level(63, "EIGHT_BIT_CHARACTERS", "FUNCTION_KEYS"),
)
VT420_LEVELS = OperatingLevels(  # the VT420 user guide, ch. 9: "VT400 mode only"
    steps=(61, 64),
    controls=from_level(64, "ECH", "DECSCA", "DECSED", "DECSEL", "DECCRA", "DECERA", "DECFRA", "DECSERA", "DECSACE")
    | from_level(64, "DECCARA", "DECRARA", "DECRQCRA", "DECBI", "DECFI", "DECSASD", "DECSSDT", "DA3", "DSR_USER_KEYS")
    | from_level(64, "DECRQTSR", "DECRSTS", "DECRQPSR", "DECRSPS_CIR", "DECRSPS_TABS", "DECRQM", "DECRQM_ANSI")
    | from_level(64, "DECRQSS", "DECRQDE", "DECSTR", "S7C1T", "S8C1T", *_VT100_MODE_LOCKING_SHIFTS),
    controls_until=from_level(61, "DECID"),  # the VT420 RM: "In VT400 mode, the terminal ignores DECID."
    charsets=from_level(64, *_BEYOND_VT100_MODE),
    renditions=from_level(64, 22, 24, 25, 27),
    features=from_level(
        64, "FUNCTION_KEYS"
    ),  # "The editing keys do not send codes" in VT100 mode, nor F6-F20 but F11-F13
)
VT510_LEVELS = OperatingLevels(  # the VT510 RM: "Available in: VT Level 4 mode only"; LS, DSR-UDK, S7C1T, S8C1T
    steps=(61, 64),
    controls=from_level(64, "DECBI", "DECFI", "DECCARA", "DECCRA", "DECERA", "DECFRA", "DECRARA", "DECSERA", "DECSACE")
    | from_level(64, "DECDC", "DECIC", "DECDMAC", "DECINVM", "DECSASD", "DECSSDT", "DECSCA", "DECSED", "DECSEL")
    | from_level(64, "DECSLRM", "ECH", "ICH", "DA3", "DSR_USER_KEYS", "S7C1T", "S8C1T", *_VT100_MODE_LOCKING_SHIFTS),
    modes=from_level(64, DECLRMM, DECNKM),
    charsets=from_level(64, *_BEYOND_VT100_MODE),
    # DSR-KBD: "The terminal only sends Pst in VT level 4 mode", so not the type after it either. DSR-PP:
    # "In VT Level 1" a busy printer is not ready, and one assigned to the other session is no printer.
    # Its RM doesn't say what the function and editing keys send in VT100 and VT52 modes: as the VT220
    # to VT420, nothing, but F11-F13.
    features=from_level(64, "KEYBOARD_STATUS", "KEYBOARD_TYPE", "SESSION_PRINTER_STATUS", "FUNCTION_KEYS"),
    hard_reset=True,
)

# SGR as DEC's manuals list it: the VT100 and VT102 user guides; the VT220 RM, 4.9.1, and the VT420
# user guide, ch. 9; EK-VT3XX-TP-002, table 7-1, and the VT510 RM, table 5-16, but not its SCO 10-12.
VT100_RENDITIONS = frozenset({0, 1, 4, 5, 7})
VT220_RENDITIONS = VT100_RENDITIONS | {22, 24, 25, 27}
VT300_RENDITIONS = VT220_RENDITIONS | {8, 28}

VT100 = Model(
    name="vt100",
    da1_response="\033[?1;2c",  # VT100 with Advanced Video Option
    da2_response=None,  # secondary DA was introduced with the VT220
    da3_response=None,
    modes=Repertoire(VT100_MODES),
    # VT100 knows ASCII, UK, DEC Special Graphics and the alternate ROM sets;
    # DEC Supplemental and the national replacement sets arrived with the VT220.
    charsets=frozenset({"B", "A", "0", "1", "2"}),
    renditions=VT100_RENDITIONS,
    color_depth="monochrome",
    keymap=VT100_KEYMAP,
    control_capabilities=VT100_CONTROLS | {VT100_LINE_REPORT},  # the editing functions arrived with the VT102
    programmable_leds=4,
    # It "always stops transmission when an XOFF (DC3) code is received ... regardless of the Auto
    # XON/XOFF feature setting" (VT100 TM chapter 2).
    serial_line=SerialLine(transmit_flow_control=FlowControl.XON_XOFF),
    keyboard_buffer=VT100_KEYBOARD_BUFFER,
)

VT102 = Model(
    name="vt102",
    da1_response="\033[?6c",  # VT102 user guide
    da2_response=None,
    da3_response=None,
    modes=Repertoire(VT102_MODES),
    charsets=VT100.charsets,
    renditions=VT100_RENDITIONS,
    color_depth="monochrome",
    keymap=VT100_KEYMAP,
    options=frozenset({DEC_PRINTER_PORT}),
    control_capabilities=VT102_CONTROLS | {VT100_LINE_REPORT},  # ICH and ECH came with the VT220
    programmable_leds=1,
    # Auto XON/XOFF, on at the factory (VT102 UG figure 3-3): "After receiving XOFF, the terminal stops
    # transmitting characters to the computer". Its keyboard buffer is assumed the VT100's.
    serial_line=VT100.serial_line,
    keyboard_buffer=VT100_KEYBOARD_BUFFER,
)

# The VT220 to the VT420 have one XOFF setting for both directions, XOFF at 64 at the factory.
DEC_XOFF_LINE = SerialLine(transmit_flow_control=FlowControl.XON_XOFF)

VT220 = Model(
    name="vt220",
    serial_line=DEC_XOFF_LINE,
    keyboard_buffer=XOFF_LOCKED_KEYBOARD,
    da1_response="\033[?62;1;2;6;7;8;9c",
    da2_response="\033[>1;10;0c",
    da3_response=None,
    modes=Repertoire(VT220_MODES),
    levels=VT220_LEVELS,
    # VT220 RM table 4-4: ASCII, DEC Supplemental, DEC Special Graphics and the national replacement
    # sets. The VT100's alternate ROMs (1 and 2) are no later terminal's, and Portuguese is the VT3xx's.
    charsets=frozenset({"B", "A", "0", "<", "4", "5", "6", "7", "=", "C", "E", "H", "K", "Q", "R", "Y", "Z"}),
    renditions=VT220_RENDITIONS,
    color_depth="monochrome",
    keymap=VT220_KEYMAP,
    options=frozenset({DEC_PRINTER_PORT}),
    control_capabilities=VT220_CONTROLS | {DEC_USER_KEYS},
    udk_capacity=256,
    keyboard_types=(),
    soft_fonts=VT220_FONTS,
)

# VT320 and VT420 from their user guides' control-sequence references (EK-VT320-UU-001,
# EK-VT420-UU-002). As with the VT220 and VT510, the firmware version in secondary DA is a stand-in.
VT320 = Model(
    name="vt320",
    serial_line=DEC_XOFF_LINE,
    keyboard_buffer=XOFF_LOCKED_KEYBOARD,
    da1_response="\033[?63;1;2;6;7;8;9c",
    da2_response="\033[>24;10;0c",
    conformance_level=63,
    levels=VT300_LEVELS,
    da3_response=None,
    charsets=VT220.charsets | {"%5", ">", "96A", "9", "`", "%6"},
    renditions=VT300_RENDITIONS,
    color_depth="monochrome",
    keymap=VT320_KEYMAP,
    options=frozenset({DEC_PRINTER_PORT}),
    control_capabilities=VT320_CONTROLS | {DEC_USER_KEYS, DEC_STATUS_LINE, DEC_UPSS, DEC_TERMINAL_STATE},
    decrqss_valid_is_one=False,
    upss="%5",
    keyboard_types=(),  # the language alone, as the VT220 reports it
    modes=Repertoire(VT320_MODES, power_on=frozenset({DECSCLM}), fixed=fixed_at(4, HEM) | SET_UP_CRM),
    soft_fonts=VT320_FONTS,
)

# The VT340 from its text programming manual (EK-VT3XX-TP-002, ch. 12), less what bittty
# lacks: ReGIS (3), local editing (13), windows and the second session (18, 19). Its sixel images follow the VT340 itself, not xterm (see bittty.graphics.sixel),
# and its text is drawn in entries of the colour map they share.
VT340 = Model(
    name="vt340",
    serial_line=DEC_XOFF_LINE,
    keyboard_buffer=XOFF_LOCKED_KEYBOARD,
    da1_response="\033[?63;1;2;4;6;7;8;9;15;16c",
    da2_response="\033[>19;10;0c",
    conformance_level=63,
    levels=VT300_LEVELS,
    da3_response=None,
    palette=vt340_palette(eight_bit(VT340_REGISTERS)),
    charsets=VT320.charsets,
    renditions=VT300_RENDITIONS,
    color_depth="monochrome",
    keymap=VT320_KEYMAP,
    options=frozenset({DEC_PRINTER_PORT, LOCATOR_PORT}),
    # The VT330 and VT340 pan page memory with SU, SD, SL and SR, and protect with SPA and EPA too.
    control_capabilities=VT320.control_capabilities | {ECMA_SCROLL, ECMA_SHIFT, ECMA_PROTECTION},
    window_ops=frozenset({24}),  # DECSLPP
    decrqss_valid_is_one=False,
    upss="%5",
    keyboard_types=(),
    modes=Repertoire(VT320_MODES | {DECSDM}, power_on=frozenset({DECSCLM}), fixed=fixed_at(4, HEM) | SET_UP_CRM),
    sixel=SixelGraphics(rules="vt340", registers=16, palette=VT340_REGISTERS),
    page_memory=((24, 6), (36, 4), (72, 2)),  # a single session (TP ch. 6); 144 lines are one page
    soft_fonts=VT340_FONTS,
)

VT420 = Model(
    name="vt420",
    serial_line=DEC_XOFF_LINE,
    keyboard_buffer=VT420_KEYBOARD_BUFFER,
    transmit_buffer=VT420_TRANSMIT_BUFFER,
    ris_flow_control=True,
    da1_response="\033[?64;1;2;6;7;8;9;15;18;21c",  # not 19: bittty has one session
    da2_response="\033[>41;10;0c",
    charsets=VT320.charsets,
    conformance_level=64,
    levels=VT420_LEVELS,
    renditions=VT220_RENDITIONS,
    color_depth="monochrome",
    keymap=VT420_KEYMAP,
    options=frozenset({DEC_PRINTER_PORT}),
    control_capabilities=VT420_CONTROLS
    | {
        DEC_KEY_POSITION,
        DEC_LOCAL_FUNCTION_KEYS,
        DEC_USER_KEYS,
        DEC_STATUS_LINE,
        DEC_UPSS,
        DEC_TERMINAL_STATE,
        DEC_DISPLAYED_EXTENT,
        DEC_EXTENDED_CPR,
        DEC_COMM_REPORTS,
        DEC_SCREEN_LINES,
    },
    decstr_restores_modifier_keys=True,
    decrqss_valid_is_one=False,
    window_ops=frozenset({24}),  # DECSLPP
    upss="%5",
    keyboard_types=(1, 1),  # LK401
    macro_space=6144,  # the VT510's figure: the VT420 guide does not give one
    page_memory=((24, 6), (25, 5), (36, 4), (48, 3), (72, 2)),  # a single session
    modes=Repertoire(
        VT420_MODES, power_on=frozenset({DECSCLM}), fixed=UNIMPLEMENTED_ANSI_MODES | SET_UP_CRM | fixed_at(4, DECHCCM)
    ),
    soft_fonts=VT420_FONTS,
)

VT510_DA1 = "\033[?64;1;2;7;8;9;15;18;21;44;45;46c"

VT510 = Model(
    name="vt510",
    keyboard_buffer=VT420_KEYBOARD_BUFFER,  # assumed the VT420's: no manual or dump gives its own
    ris_flow_control=True,
    da1_response=VT510_DA1,
    # DECTID's (VT510 RM), the North American terminal's.
    terminal_ids={
        0: "\033[?1;2c",  # VT100
        1: "\033[?1;0c",  # VT101
        2: "\033[?6c",  # VT102
        5: "\033[?62;1;2;7;8c",  # VT220
        7: "\033[?63;1;2;7;8c",  # VT320
        9: "\033[?64;1;2;7;8;9;15;18;21c",  # VT420
        10: VT510_DA1,
    },
    da2_response="\033[>61;10;0c",
    da3_response=None,
    conformance_level=64,
    levels=VT510_LEVELS,
    charsets=VT220.charsets
    | {"%5", ">", "f", "9", "`", "96A", "96B", "96F", "96H", "96L", "96M"}
    | {"%6", "&4", '"?', '"4', "%0", '">', "%=", "&5", "%3", "%2"},  # Portuguese, and the VT5xx sets
    renditions=VT300_RENDITIONS,
    color_depth="monochrome",
    keymap=VT510_KEYMAP,
    options=frozenset({VT510_PRINTER_PORT, VT510_COMM_PORTS}),
    control_capabilities=VT510_CONTROLS
    | frozenset(
        {
            DEC_ANSWERBACK,
            DEC_KEY_POSITION,
            DEC_KEY_PROGRAMMING,
            DEC_KEYBOARD_LEDS,
            DEC_LOCAL_FUNCTION_KEYS,
            DEC_LOCK_KEY_STYLE,
            DEC_USER_KEYS,
            DEC_STATUS_LINE,
            DEC_DISPLAYED_EXTENT,
            DEC_UPSS,
            DEC_TERMINAL_STATE,
            DEC_KEYBOARD_DIALECT,
            DEC_KEY_MEMORY,
            DEC_EXTENDED_CPR,
            DEC_COMM_REPORTS,
            DEC_SCREEN_LINES,
            DEC_SCROLL_SPEED,
            DEC_CLOCK,
        }
    ),
    decrqss_valid_is_one=False,
    window_ops=frozenset({24}),  # DECSLPP
    status_line_type=1,  # the indicator, the Set-Up default
    page_memory=((24, 3), (25, 2), (36, 2)),  # DECSLPP; any other page size is a single page
    modes=Repertoire(
        VT510_MODES, power_on=frozenset({DECSCLM}), fixed=UNIMPLEMENTED_ANSI_MODES | SET_UP_CRM | fixed_at(4, DECHCCM)
    ),
    macro_space=6144,  # "6 Kbytes of memory available for the storage of macros"
    upss="%5",
    keyboard_types=(4, 5),  # LK450, PCXAL
    blank_timeout=30,  # DECCRTSM: the CRT saver is enabled by default
    smooth_scroll_rate=9,
    udk_capacity=804,  # the programmable keys' memory, which DECUDK shares
    bell_volumes=VT510_BELL_VOLUMES,
    soft_fonts=VT510_FONTS,
)
