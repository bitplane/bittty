"""xterm 407, as Debian builds it: its modes, its levels and how its DECSTR resets."""

from __future__ import annotations

from ..colour.palette import XTERM_PALETTE
from ..console.speaker import XTERM_BELL_VOLUMES
from ..devices.modes import (
    CRM,
    DEC131TM,
    DECANM,
    DECARM,
    DECAWM,
    DECBKM,
    DECCKM,
    DECEKEM,
    DECHCCM,
    DECKBUM,
    DECKKDM,
    DECKPM,
    DECLRMM,
    DECLTM,
    DECNCSM,
    DECNKM,
    DECNRCM,
    DECOM,
    DECPCCM,
    DECSCLM,
    DECSCNM,
    DECSDM,
    DECTCEM,
    DECTEK,
    DECVCCM,
    DECXRLM,
    IRM,
    KAM,
    LNM,
    RXVT_TOOLBAR,
    SIXEL_SCROLL_RIGHT,
    SRM,
    URXVT_MOUSE,
    XTERM_ALLOW_ALT_SCREEN,
    XTERM_ALLOW_COLUMN,
    XTERM_ALT_ESCAPE,
    XTERM_ALT_SCREEN_47,
    XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049,
    XTERM_ALTERNATE_SCROLL,
    XTERM_BELL_RAISE,
    XTERM_BELL_URGENT,
    XTERM_BLINK_XOR,
    XTERM_BRACKETED_PASTE,
    XTERM_CJK_WIDTH,
    XTERM_CURSOR_BLINK,
    XTERM_DECCOLM,
    XTERM_DELETE,
    XTERM_EIGHT_BIT_INPUT,
    XTERM_EMOJI_WIDTH,
    XTERM_EXTENDED_REVERSE_WRAP,
    XTERM_FAST_SCROLL,
    XTERM_FOCUS,
    XTERM_FONT_SHIFTING,
    XTERM_KEEP_CLIPBOARD,
    XTERM_KEEP_SELECTION,
    XTERM_LEGACY_KEYS,
    XTERM_LOGGING,
    XTERM_MARGIN_BELL,
    XTERM_META_ESCAPE,
    XTERM_MORE_FIX,
    XTERM_MOUSE_ANY,
    XTERM_MOUSE_BUTTON,
    XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_SGR,
    XTERM_MOUSE_SGR_PIXELS,
    XTERM_MOUSE_UTF8,
    XTERM_MOUSE_X10,
    XTERM_PRIVATE_COLOR_REGISTERS,
    XTERM_PRIVATE_WIDTH,
    XTERM_READLINE_NEWLINE,
    XTERM_READLINE_QUOTING,
    XTERM_REVERSE_WRAP,
    XTERM_SAVE_CURSOR_1048,
    XTERM_SCROLL_ON_KEY,
    XTERM_SCROLL_ON_OUTPUT,
    XTERM_SCROLLBAR,
    XTERM_SELECT_TO_CLIPBOARD,
    XTERM_SPECIAL_MODIFIERS,
    XTERM_START_BLINK,
    XTERM_SUN_KEYS,
    XTERM_TERMCAP_KEYS,
    XTERM_UTF8,
    XTERM_VT220_KEYS,
)
from ..options import (
    DEC_COMM_REPORTS,
    DEC_DISPLAYED_EXTENT,
    DEC_EXTENDED_CPR,
    DEC_KEYBOARD_LEDS,
    DEC_SCREEN_LINES,
    DEC_USER_KEYS,
    LOCATOR_PORT,
    SD_CARET,
    XTERM_CONTROLS,
    XTERM_EXTRAS,
    XTERM_MODIFY_KEYS,
    XTERM_PASTE,
    XTERM_PRINTER_PIPE,
    XTERM_TERMCAP,
)
from .base import (
    DYNAMIC_COLOURS,
    UNIMPLEMENTED_ANSI_MODES,
    WINDOW_OPS,
    Model,
    OperatingLevels,
    Repertoire,
    fixed_at,
    from_level,
)

# xterm resources the chrome carries out.
XTERM_CHROME_RESOURCES = frozenset({
    XTERM_SCROLLBAR, XTERM_FONT_SHIFTING, XTERM_SCROLL_ON_OUTPUT, XTERM_SCROLL_ON_KEY, XTERM_FAST_SCROLL,
    XTERM_KEEP_SELECTION, XTERM_SELECT_TO_CLIPBOARD, XTERM_KEEP_CLIPBOARD,
})  # fmt: skip

# xterm as Debian builds it (xterm 407): no HP or SCO function keys, and no DECNCSM.
XTERM_MODES = XTERM_CHROME_RESOURCES | frozenset({
    KAM, IRM, SRM, LNM, DECCKM, DECANM, XTERM_DECCOLM, DECSCLM, DECSCNM, DECOM, DECAWM, XTERM_MOUSE_X10,
    XTERM_CURSOR_BLINK, DECTCEM, DECTEK, XTERM_ALLOW_COLUMN, XTERM_MORE_FIX, DECNRCM, XTERM_MARGIN_BELL, XTERM_REVERSE_WRAP,
    XTERM_ALT_SCREEN_47, DECNKM, DECBKM, DECLRMM, XTERM_MOUSE_NORMAL, XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_FOCUS,
    XTERM_MOUSE_UTF8, XTERM_MOUSE_SGR, XTERM_ALTERNATE_SCROLL, URXVT_MOUSE, XTERM_MOUSE_SGR_PIXELS,
    XTERM_EIGHT_BIT_INPUT, XTERM_SPECIAL_MODIFIERS, XTERM_META_ESCAPE, XTERM_DELETE, XTERM_ALT_ESCAPE,
    XTERM_BELL_URGENT, XTERM_BELL_RAISE, XTERM_EXTENDED_REVERSE_WRAP, XTERM_ALLOW_ALT_SCREEN, XTERM_ALT_SCREEN_1047,
    XTERM_SAVE_CURSOR_1048, XTERM_ALT_SCREEN_1049, XTERM_TERMCAP_KEYS, XTERM_SUN_KEYS, XTERM_LEGACY_KEYS,
    XTERM_VT220_KEYS, XTERM_BRACKETED_PASTE, XTERM_READLINE_QUOTING, XTERM_READLINE_NEWLINE,
})  # fmt: skip

# The xterm resources it reports but the host cannot set: cursor blink, utf8, cjkWidth,
# emojiWidth and privateWidth (xterm 407's values).
XTERM_READ_ONLY_RESOURCES = fixed_at(2, XTERM_START_BLINK, XTERM_CJK_WIDTH, XTERM_EMOJI_WIDTH) | fixed_at(
    1, XTERM_UTF8, XTERM_PRIVATE_WIDTH
)

# The modes xterm 407 knows but has nothing behind, permanently reset; less DECARM and DECXRLM,
# which BITTTY has.
XTERM_ABSENT_MODES = UNIMPLEMENTED_ANSI_MODES | fixed_at(
    4, RXVT_TOOLBAR, DECLTM, DECEKEM, XTERM_LOGGING, DEC131TM, DECKKDM, DECHCCM, DECVCCM, DECPCCM, DECKBUM, DECKPM
)

# xterm 407's (charproc.c and misc.c, vtXX_level). CSI $ and CSI & sequences are read from level 3,
# CSI * from 4, and only the ANSI form of DECRQM is a CSI $ one.
XTERM_LEVELS = OperatingLevels(
    steps=(61, 62, 63, 64),
    controls=from_level(62, "SS2", "SS3", "S7C1T", "S8C1T", "DSR_PRINTER", "DSR_USER_KEYS", "DSR_KEYBOARD")
    | from_level(63, "DECRQM_ANSI", "DECSPRTT", "DECRQTSR", "DECRQPSR", "DECSCPP", "DECSASD", "DECSSDT", "DECRQUPSS")
    | from_level(63, "DECRQDE", "DSR_LOCATOR_STATUS", "DSR_LOCATOR_TYPE", "ANSI_LEVEL")
    | from_level(64, "DECCARA", "DECRARA", "DECCRA", "DECFRA", "DECERA", "DECSERA", "DECIC", "DECDC", "DECBI", "DECFI")
    | from_level(64, "DECSPPCS", "DECSCS", "DECSFC", "DECSCP", "DECSACE", "DECRQCRA", "DECINVM", "DECSNLS", "DA3")
    | from_level(64, "DSR_MACRO_SPACE", "DSR_MEMORY_CHECKSUM", "DSR_DATA_INTEGRITY", "DSR_SESSIONS")
    | from_level(65, "DECST8C"),
    modes=from_level(62, DECNRCM)
    | from_level(63, DEC131TM, DECEKEM, DECHCCM, DECKBUM, DECKKDM, DECLTM, DECPCCM, DECVCCM, DECXRLM)
    | from_level(64, DECLRMM, DECKPM)
    | from_level(65, DECNCSM),
    # "none of DECRQSS is valid for vt100's", the page in DECXCPR from the VT330's level, the
    # keyboard's status from level 3 and its type from 4, and "<" the user-preferred set from level
    # 3: DEC Supplemental below it.
    features=from_level(62, "DECRQSS_DECSCL")
    | from_level(63, "DECXCPR_PAGE", "KEYBOARD_STATUS", "UPSS")
    | from_level(64, "KEYBOARD_TYPE"),
    # CASE_GSETS, GSETS3, GSETS5 and the rest; scs_table says which sets it has at each level.
    reads=from_level(61, "B", "A", "0", "1", "2")
    | from_level(62, "<", "4", "5", "6", "7", "=", "C", "E", "H", "I", "J", "K", "Q", "R", "Y", "Z", "f")
    | from_level(63, "9", "`", ">", "%0", "%2", "%3", "%5", "%6", "%=", "96A")
    | from_level(65, '"4', '">', '"?', "&4", "&5", "96B", "96F", "96H", "96L", "96M"),
    charsets=from_level(63, "I", "J"),  # the VT382's JIS sets, at level 3 alone
    charsets_until=from_level(63, "I", "J"),
)

# What xterm 407's DECSTR does to the private modes, besides the DEC subset every model's does: DECCKM,
# DECNKM and the blinking cursor go back to their resources' values, and so do autowrap and both
# reverse wraparounds, where DEC STD 070 resets autowrap (charproc.c, ReallyReset).
XTERM_SOFT_RESET_MODES = {1: False, 7: True, 12: False, 45: False, 66: False, 1045: False}

# Primary DA responses per vt100.net / xterm ctlseqs.
XTERM = Model(
    name="xterm",
    terminfo="xterm-256color",
    # xterm 407 at its default decTerminalID, 420: a VT420 (charproc.c, DFT_DECID).
    da1_response="\033[?64;1;2;6;9;15;17;18;21;22;28c",
    da2_response="\033[>41;407;0c",
    conformance_level=64,
    levels=XTERM_LEVELS,
    options=frozenset({XTERM_PRINTER_PIPE, LOCATOR_PORT}),
    control_capabilities=XTERM_CONTROLS
    | frozenset(
        {DEC_KEYBOARD_LEDS, DEC_USER_KEYS, XTERM_MODIFY_KEYS, XTERM_EXTRAS, DEC_DISPLAYED_EXTENT, DEC_EXTENDED_CPR}
        | {DEC_COMM_REPORTS, DEC_SCREEN_LINES}
        | {XTERM_PASTE, XTERM_TERMCAP, SD_CARET}
    ),
    version="XTerm(407)",
    indexes_pan_at_page_edge=True,
    palette=XTERM_PALETTE,
    window_ops=WINDOW_OPS - {20, 21},  # the default disallowedWindowOps refuses the title reports
    dynamic_colours=DYNAMIC_COLOURS,
    modes=Repertoire(
        XTERM_MODES,
        power_on=frozenset({XTERM_EIGHT_BIT_INPUT}),
        # Captured from xterm 407: DEC modes it knows but cannot change, and its one permanent set.
        fixed=XTERM_ABSENT_MODES
        | fixed_at(4, DECARM, DECXRLM)
        | fixed_at(3, XTERM_BLINK_XOR)
        | fixed_at(2, CRM, DECSDM, SIXEL_SCROLL_RIGHT)  # CRM, and the sixel modes of a build without sixel
        | fixed_at(1, XTERM_PRIVATE_COLOR_REGISTERS)
        | XTERM_READ_ONLY_RESOURCES,
    ),
    # The sets of xterm's VT4xx (charproc.c scs_table): not the VT100's alternate ROMs, nor the VT5xx
    # sets; and the JIS sets, which its levels keep to level 3.
    charsets=frozenset(
        {"B", "A", "0", "<", "%5", ">", "96A", "%6", "4", "5", "C", "R", "f", "Q", "9", "K", "Y", "E", "6", "`"}
        | {"Z", "7", "H", "=", "I", "J"}
    ),
    macro_space=0,  # xterm 407 reports no macro space
    keyboard_types=(0, 0),
    bell_volumes=XTERM_BELL_VOLUMES,
    upss="B",  # xterm has no user-preferred set in UTF-8 and reports ASCII (charproc.c)
    colours_from_venue=True,
    bold_colors="xterm",
    soft_reset_modes=XTERM_SOFT_RESET_MODES,
)
