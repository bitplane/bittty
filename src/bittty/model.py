"""Terminal models: the emulation profile as data.

A model captures the constants that distinguish one real terminal from
another — starting with the Device Attributes (DA) responses used to identify
the terminal to the host — and its charset repertoire, colour depth, keymap and
modes. Each model's modes are in one place, its `Repertoire`: the mode specs the
host may change (devices/modes.py defines them), those set at power-on, and those
it reports but the host cannot change.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from .charsets import CHARSETS, NATIONAL_SETS, RXVT_SPECIAL_GRAPHICS
from .connections.serial_line import FlowControl, SerialLine
from .constants import VERSION
from .devices.modes import (
    AMBIGUOUS_WIDTH,
    CONTOUR_PALETTE_UPDATES,
    CONTOUR_PASSIVE_MOUSE,
    CONTOUR_SELECTION_REPORT,
    CRM,
    CURSOR_VERY_VISIBLE,
    DCSM,
    DEC131TM,
    DECAAM,
    DECANM,
    DECARM,
    DECARSM,
    DECATCBM,
    DECATCUM,
    DECAWM,
    DECBBSM,
    DECBKM,
    DECCANSM,
    DECCAPSLK,
    DECCKM,
    DECCOLM,
    DECCRTSM,
    DECECM,
    DECEDM,
    DECEKEM,
    DECESKM,
    DECFWM,
    DECGEPM,
    DECHCCM,
    DECHDPXM,
    DECHEBM,
    DECHEM,
    DECHWUM,
    DECINLM,
    DECKBUM,
    DECKKDM,
    DECKLHIM,
    DECKPM,
    DECLRMM,
    DECLTM,
    DECMCM,
    DECNAKB,
    DECNCSM,
    DECNKM,
    DECNRCM,
    DECNULM,
    DECNUMLK,
    DECOM,
    DECOSCNM,
    DECPCCM,
    DECPEX,
    DECPFF,
    DECRLCM,
    DECRLM,
    DECRPL,
    DECSCLM,
    DECSCNM,
    DECSDM,
    DECTCEM,
    DECTEK,
    DECTHAISCM,
    DECVCCM,
    DECXRLM,
    DRCS_MAPPING,
    EBM,
    ERM,
    FEAM,
    FETM,
    GATM,
    GRAPHEME_CLUSTERING,
    GRCM,
    HEM,
    INBAND_RESIZE,
    IRM,
    KAM,
    KITTY_DECCOLM,
    LINUX_ALT_SCREEN,
    LINUX_CRM,
    LNM,
    MATM,
    MINTTY_AMBIGUOUS_REPORT,
    MINTTY_APPLICATION_ESCAPE,
    MINTTY_APPLICATION_WHEEL,
    MINTTY_BIDI_LINE,
    MINTTY_ESCAPE_FS,
    MINTTY_FONT_REPORT,
    MINTTY_GRAPHICS_POSITION,
    MINTTY_SCROLLBAR,
    MINTTY_SCROLL_MARKERS,
    MINTTY_SHORTCUTS,
    MINTTY_WHEEL_REPORT,
    ModeSpec,
    PUM,
    RXVT_BOLD_INTENSE,
    RXVT_MOUSE_SGR,
    RXVT_MOUSE_URXVT,
    RXVT_MOUSE_UTF8,
    RXVT_TOOLBAR,
    SATM,
    SIXEL_SCROLL_RIGHT,
    SRM,
    SRTM,
    SYNC_OUTPUT,
    TEXT_REFLOW,
    TMUX_DECCOLM,
    TSM,
    TTM,
    URXVT_LNM,
    URXVT_MOUSE,
    VEM,
    VTE_ALT_ESCAPE,
    WY_52_LINE,
    WY_ENAT,
    WY_REPLACEMENT_COLOR,
    XTERM_ALLOW_ALT_SCREEN,
    XTERM_ALLOW_COLUMN,
    XTERM_ALTERNATE_SCROLL,
    XTERM_ALT_ESCAPE,
    XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049,
    XTERM_ALT_SCREEN_47,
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
    XTERM_HP_KEYS,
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
    XTERM_READLINE_BUTTON_1,
    XTERM_READLINE_BUTTON_2,
    XTERM_READLINE_BUTTON_3,
    XTERM_READLINE_NEWLINE,
    XTERM_READLINE_QUOTING,
    XTERM_REVERSE_WRAP,
    XTERM_SAVE_CURSOR_1048,
    XTERM_SCO_KEYS,
    XTERM_SCROLLBAR,
    XTERM_SCROLL_ON_KEY,
    XTERM_SCROLL_ON_OUTPUT,
    XTERM_SELECT_TO_CLIPBOARD,
    XTERM_SPECIAL_MODIFIERS,
    XTERM_START_BLINK,
    XTERM_SUN_KEYS,
    XTERM_TERMCAP_KEYS,
    XTERM_UTF8,
    XTERM_VT220_KEYS,
    ZDM,
)
from .keyboard.buffer import (
    VT100_KEYBOARD_BUFFER,
    VT420_KEYBOARD_BUFFER,
    XOFF_LOCKED_KEYBOARD,
    KeyboardBufferSpec,
)
from .keyboard.keymap import (
    BITTTY_KEYMAP,
    LINUX_KEYMAP,
    SCREEN_KEYMAP,
    TMUX_KEYMAP,
    URXVT_KEYMAP,
    VT100_KEYMAP,
    VT220_KEYMAP,
    VT320_KEYMAP,
    VT420_KEYMAP,
    VT510_KEYMAP,
    XTERM_KEYMAP,
    KeyMap,
)
from .options import (
    CONEMU_PROGRESS,
    DEC_CHECKSUM,
    DEC_ANSWERBACK,
    DEC_CLOCK,
    DEC_CONFIDENCE_TEST,
    DEC_KEY_POSITION,
    DEC_KEY_PROGRAMMING,
    DEC_LOCAL_FUNCTION_KEYS,
    DEC_LOCK_KEY_STYLE,
    DEC_SECURE_RESET,
    DEC_COLUMNS,
    DEC_COMM_REPORTS,
    DEC_CURSOR_STYLE,
    DEC_DISPLAYED_EXTENT,
    DEC_EXTENDED_CPR,
    DEC_G2_G3,
    DEC_GR_SHIFTS,
    DEC_KEY_MEMORY,
    DEC_KEYBOARD_DIALECT,
    DEC_KEYBOARD_LEDS,
    DEC_MODE_REPORTS,
    DEC_PRINTER_PORT,
    DEC_RECTANGLE_ATTRIBUTES,
    DEC_RECTANGLES,
    DEC_SCREEN_LINES,
    DEC_SCROLL_SPEED,
    DEC_SELECTIVE_ERASE,
    DEC_SETTING_REPORTS,
    DEC_SINGLE_SHIFTS,
    DEC_SOFT_RESET,
    DEC_STATUS_LINE,
    DEC_TAB_EVERY_8,
    DEC_TERMINAL_STATE,
    DEC_UPSS,
    DEC_USER_KEYS,
    ECMA_BACKWARD,
    ECMA_CURSOR,
    ECMA_PROTECTION,
    ECMA_RELATIVE,
    ECMA_REPEAT,
    ECMA_SCROLL,
    ECMA_SHIFT,
    ECMA_TAB_CONTROL,
    ECMA_TABS,
    EDITING,
    FOOT_WINDOW,
    FRESH_LINE,
    HYPERLINKS,
    KITTY_COLOURS,
    KITTY_KEYBOARD,
    KITTY_NOTIFICATIONS,
    KITTY_POINTER_SHAPES,
    KITTY_SCROLLBACK,
    KITTY_TERMINFO,
    KITTY_TEXT_SIZING,
    KONSOLE_CURSOR,
    LINUX_CHARSETS,
    LINUX_CONTROLS,
    LINUX_PALETTE,
    LINUX_SETTERM,
    LOCATOR_PORT,
    NO_PRINTER,
    NOTIFICATIONS,
    SCREEN_CONTROLS,
    SCREEN_TITLE,
    SD_CARET,
    SEMANTIC_PROMPTS,
    SHELL_CWD,
    SYNC_UPDATE_DCS,
    SYSTEMD_CONTEXTS,
    TMUX_CONTROLS,
    URXVT_CONTROLS,
    VSCODE_MARKS,
    VT100_CONTROLS,
    VT100_LINE_REPORT,
    VT102_CONTROLS,
    VT220_CONTROLS,
    VT320_CONTROLS,
    VT420_CONTROLS,
    VT510_COMM_PORTS,
    VT510_CONTROLS,
    VT510_PRINTER_PORT,
    VTE_CONTROLS,
    VTE_TERMPROPS,
    VTE_TERMCAP,
    XTERM_CLIPBOARD,
    XTERM_COLOUR_STACK,
    XTERM_COLOUR_TABLE,
    XTERM_CONTROLS,
    XTERM_EXTRAS,
    XTERM_FONT,
    XTERM_MODIFY_KEYS,
    XTERM_PASTE,
    XTERM_POINTER_SHAPE,
    XTERM_PRINTER_PIPE,
    XTERM_SAVE_MODES,
    XTERM_SPECIAL_COLOURS,
    XTERM_TERMCAP,
    XTERM_TITLES,
    Option,
    PrinterCapabilities,
)
from .palette import VGA_PALETTE, XTERM_PALETTE, PaletteDefaults, vt340_palette
from .sixel import VT340_REGISTERS, XTERM_REGISTERS, eight_bit

# xterm resources the chrome carries out.
XTERM_CHROME_RESOURCES = frozenset({
    XTERM_SCROLLBAR, XTERM_FONT_SHIFTING, XTERM_SCROLL_ON_OUTPUT, XTERM_SCROLL_ON_KEY, XTERM_FAST_SCROLL,
    XTERM_KEEP_SELECTION, XTERM_SELECT_TO_CLIPBOARD, XTERM_KEEP_CLIPBOARD,
})  # fmt: skip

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

LINUX_MODES = frozenset({
    LINUX_CRM, IRM, LNM, DECCKM, DECCOLM, DECSCNM, DECOM, DECAWM, DECARM, XTERM_MOUSE_X10, DECTCEM,
    XTERM_MOUSE_NORMAL, LINUX_ALT_SCREEN, XTERM_BRACKETED_PASTE,
})  # fmt: skip

# The alternate screens (47, 1047, 1049) only with "altscreen on", which is off by default.
SCREEN_MODES = frozenset({
    IRM, LNM, DECCKM, DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_MOUSE_X10, DECTCEM, XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_MOUSE_SGR, XTERM_SAVE_CURSOR_1048, XTERM_BRACKETED_PASTE,
    CURSOR_VERY_VISIBLE,
})  # fmt: skip

TMUX_MODES = frozenset({
    IRM, DECCKM, TMUX_DECCOLM, DECOM, DECAWM, XTERM_CURSOR_BLINK, DECTCEM, XTERM_ALT_SCREEN_47, XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_FOCUS, XTERM_MOUSE_UTF8, XTERM_MOUSE_SGR, XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE, SYNC_OUTPUT, CONTOUR_PALETTE_UPDATES, CURSOR_VERY_VISIBLE,
})  # fmt: skip

URXVT_MODES = frozenset({
    IRM, URXVT_LNM, DECCKM, DECANM, XTERM_DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_MOUSE_X10, XTERM_CURSOR_BLINK, DECTCEM,
    XTERM_ALLOW_COLUMN, XTERM_ALT_SCREEN_47, DECNKM, DECBKM, XTERM_MOUSE_NORMAL, XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY,
    XTERM_FOCUS, RXVT_MOUSE_UTF8, RXVT_MOUSE_SGR, RXVT_MOUSE_URXVT, XTERM_ALT_SCREEN_1047, XTERM_SAVE_CURSOR_1048,
    XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE,
})  # fmt: skip

VTE_MODES = frozenset({
    IRM, DECCKM, XTERM_DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_MOUSE_X10, DECTCEM, XTERM_ALLOW_COLUMN,
    XTERM_ALT_SCREEN_47, DECNKM, DECLRMM, XTERM_MOUSE_NORMAL, XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_FOCUS,
    XTERM_MOUSE_SGR, XTERM_ALTERNATE_SCROLL, VTE_ALT_ESCAPE, XTERM_ALT_SCREEN_1047, XTERM_SAVE_CURSOR_1048,
    XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE,
})  # fmt: skip


KITTY_MODES = frozenset({
    IRM, LNM, DECCKM, KITTY_DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_CURSOR_BLINK, DECTCEM, XTERM_ALT_SCREEN_47,
    XTERM_MOUSE_NORMAL, XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_FOCUS, XTERM_MOUSE_UTF8, XTERM_MOUSE_SGR,
    URXVT_MOUSE, XTERM_ALT_SCREEN_1047, XTERM_SAVE_CURSOR_1048, XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE,
    SYNC_OUTPUT, CONTOUR_PALETTE_UPDATES,
})  # fmt: skip

# The native model keeps bittty extensions separate from the xterm profile. It relays pastes
# as the outer terminal gave them, so it has none of xterm's readline paste modes.
BITTTY_MODES = XTERM_MODES - {XTERM_READLINE_QUOTING, XTERM_READLINE_NEWLINE} | frozenset({
    DECARM, DECRLM, DECNCSM, DECAAM, DECCANSM, DECNULM, DECNUMLK, DECCAPSLK, DECKLHIM, XTERM_HP_KEYS, XTERM_SCO_KEYS,
    SYNC_OUTPUT, GRAPHEME_CLUSTERING, TEXT_REFLOW, INBAND_RESIZE, MINTTY_APPLICATION_ESCAPE, MINTTY_ESCAPE_FS,
    AMBIGUOUS_WIDTH, DECSDM, XTERM_PRIVATE_COLOR_REGISTERS, SIXEL_SCROLL_RIGHT, CONTOUR_PALETTE_UPDATES,
})  # fmt: skip


def _fixed(status: int, *modes: ModeSpec) -> dict[ModeSpec, int]:
    """Modes the host cannot change, reporting this DECRQM status."""
    return dict.fromkeys(modes, status)


# The ECMA-48 modes DEC terminals (and xterm) never implemented: GATM, SRTM, VEM, HEM, PUM,
# FEAM, FETM, MATM, TTM, SATM, TSM and EBM, permanently reset (VT420 user guide table 9-2).
# CRM (show controls): "The host cannot change the setting of CRM. You can only change CRM
# from set-up" (VT320 and VT420 user guides); bittty has no Set-Up, so it stays reset.
SET_UP_CRM = _fixed(2, CRM)
UNIMPLEMENTED_ANSI_MODES = _fixed(4, GATM, SRTM, VEM, HEM, PUM, FEAM, FETM, MATM, TTM, SATM, TSM, EBM)


# The xterm resources it reports but the host cannot set: cursor blink, utf8, cjkWidth,
# emojiWidth and privateWidth (xterm 407's values).
XTERM_READ_ONLY_RESOURCES = _fixed(2, XTERM_START_BLINK, XTERM_CJK_WIDTH, XTERM_EMOJI_WIDTH) | _fixed(
    1, XTERM_UTF8, XTERM_PRIVATE_WIDTH
)

# The modes xterm 407 knows but has nothing behind, permanently reset; less DECARM and DECXRLM,
# which BITTTY has.
XTERM_ABSENT_MODES = UNIMPLEMENTED_ANSI_MODES | _fixed(
    4, RXVT_TOOLBAR, DECLTM, DECEKEM, XTERM_LOGGING, DEC131TM, DECKKDM, DECHCCM, DECVCCM, DECPCCM, DECKBUM, DECKPM
)

# The modes VTE knows but the host cannot change, which DECRQM reports permanently set (3) or
# reset (4): those of modes.py without WRITABLE, by their defaults (VTE 0.84), less the Wyse ANSI
# modes, ?58, ?2016, ?2017 and ?8428, which bittty has no spec for.
VTE_FIXED_MODES = _fixed(
    3, DCSM, SRM, GRCM, DECANM, DECARM, DECKKDM, DECVCCM, DECPCCM, DECRPL, RXVT_BOLD_INTENSE, XTERM_ALLOW_ALT_SCREEN,
) | UNIMPLEMENTED_ANSI_MODES | _fixed(
    4, KAM, CRM, ERM, LNM, ZDM, DECSCLM, DECEDM, DECLTM, XTERM_CURSOR_BLINK, XTERM_START_BLINK, XTERM_BLINK_XOR,
    DECEKEM, DECPFF, DECPEX, XTERM_SCROLLBAR, DECRLM, DECHEBM, DECHEM, DECTEK, XTERM_MORE_FIX, DECNRCM, DECGEPM,
    XTERM_MARGIN_BELL, XTERM_REVERSE_WRAP, XTERM_LOGGING, DEC131TM, DECNAKB, DECHCCM, DECBKM, DECKBUM, DECXRLM,
    DECKPM, WY_52_LINE, WY_ENAT, WY_REPLACEMENT_COLOR, DECTHAISCM, DECNCSM, DECRLCM, DECCRTSM, DECARSM, DECMCM,
    DECAAM, DECCANSM, DECNULM, DECHDPXM, DECESKM, DECOSCNM, DECNUMLK, DECCAPSLK, DECKLHIM, DECFWM, DECHWUM,
    DECATCUM, DECATCBM, DECBBSM, DECECM, XTERM_MOUSE_UTF8, XTERM_SCROLL_ON_OUTPUT, XTERM_SCROLL_ON_KEY,
    XTERM_FAST_SCROLL, URXVT_MOUSE, XTERM_MOUSE_SGR_PIXELS, XTERM_EIGHT_BIT_INPUT, XTERM_SPECIAL_MODIFIERS,
    XTERM_DELETE, XTERM_ALT_ESCAPE, XTERM_KEEP_SELECTION, XTERM_SELECT_TO_CLIPBOARD, XTERM_BELL_URGENT,
    XTERM_BELL_RAISE, XTERM_KEEP_CLIPBOARD, XTERM_TERMCAP_KEYS, XTERM_SUN_KEYS, XTERM_HP_KEYS, XTERM_SCO_KEYS,
    XTERM_LEGACY_KEYS, XTERM_VT220_KEYS, XTERM_READLINE_BUTTON_1, XTERM_READLINE_BUTTON_2, XTERM_READLINE_BUTTON_3,
    XTERM_READLINE_QUOTING, XTERM_READLINE_NEWLINE, SYNC_OUTPUT, GRAPHEME_CLUSTERING, TEXT_REFLOW,
    CONTOUR_PASSIVE_MOUSE, CONTOUR_SELECTION_REPORT, INBAND_RESIZE, MINTTY_AMBIGUOUS_REPORT, MINTTY_SCROLL_MARKERS,
    MINTTY_APPLICATION_ESCAPE, MINTTY_ESCAPE_FS, MINTTY_GRAPHICS_POSITION, MINTTY_SCROLLBAR, MINTTY_FONT_REPORT,
    MINTTY_SHORTCUTS, MINTTY_WHEEL_REPORT, MINTTY_APPLICATION_WHEEL, MINTTY_BIDI_LINE, SIXEL_SCROLL_RIGHT,
    DRCS_MAPPING,
)  # fmt: skip


@dataclass(frozen=True)
class BellVolumes:
    """What DECSWBV's and DECSMBV's parameters (0 to 8) sound like: off, low or high."""

    warning: tuple[str, ...]
    margin: tuple[str, ...]


_LOW, _HIGH = ("low",) * 3, ("high",) * 4
# xterm ctlseqs, after the VT520: DECSWBV's 0 is off and DECSMBV's is high.
XTERM_BELL_VOLUMES = BellVolumes(warning=("off", "off", *_LOW, *_HIGH), margin=("high", "off", *_LOW, *_HIGH))
# The VT510 reference: DECSWBV's "0 or none" is high and DECSMBV's is off, the other way round.
VT510_BELL_VOLUMES = BellVolumes(warning=("high", "off", *_LOW, *_HIGH), margin=("off", "off", *_LOW, *_HIGH))


@dataclass(frozen=True)
class SixelGraphics:
    """A model that draws sixel images (see `bittty.sixel`): whose rules it draws them by, its
    colour registers, how many and how they power on, and the largest image it draws.

    The defaults are xterm 407's as a VT340. xterm lays images out on its font's cells; a VT340's
    pixels are its own, its cell always the model's `cell_px`."""

    rules: Literal["xterm", "vt340"] = "xterm"
    registers: int = 1024  # xterm's numColorRegisters, and the most XTSMGRAPHICS sets
    palette: tuple[tuple[int, int, int], ...] = XTERM_REGISTERS
    max_size: tuple[int, int] = (1000, 1000)  # xterm's maxGraphicSize


@dataclass(frozen=True)
class KittyGraphics:
    """A model that draws images by the kitty graphics protocol (see
    `devices.kitty_graphics`): how many bytes of pixels it keeps before the oldest images go
    (kitty's 320 MB)."""

    quota: int = 320 * 1024 * 1024


@dataclass(frozen=True)
class Iterm2Images:
    """A model that shows iTerm2's inline images (see `devices.iterm2`): the largest file it takes,
    decoded (a guard of its own: iTerm2 has none)."""

    max_file: int = 64 * 1024 * 1024


@dataclass(frozen=True)
class SoftFonts:
    """A model's soft character sets (DECDLD, see `bittty.soft_fonts`).

    `cells` is its text cell in pixels for each font set size (DECDLD's Pss) it takes: 1 is 80
    columns of 24 lines (0 is the same), 2 is 132 columns, and on the VT420 and VT510 11 and 12
    are 80 and 132 columns of 36 lines, 21 and 22 of 48. A font is drawn in the cell it was made
    for, and a chrome scales that cell to its own.

    A VT200 font (character matrix 2, 3 or 4: 5, 6 or 7 pixels wide and 10 high) is drawn in an
    8 x 10 box; a terminal whose cells are taller stretches it to their height, "the same
    height as the hard sets" (VT510).
    """

    cells: dict[int, tuple[int, int]]
    buffers: int = 1  # how many sets it holds at once: font numbers 1 up, 0 the first empty one
    sizes: tuple[int, ...] = (94, 96)  # the sizes of set it takes
    default_matrix: int = 0  # what a character matrix of 0 means: 0 is the cell's width
    stretches_vt200: bool = False
    keeps_shown: bool = False  # a load leaves the characters on the screen as they were drawn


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


@dataclass(frozen=True)
class VgaAttributes:
    """A model whose cells are VGA text: a character and an attribute byte, as the linux
    console builds it (see `bittty.linux_attributes`). VGA text has no italic, underline or
    half-bright, so the console shows them as these colours, the first that applies in this
    order. setterm 1 and 2 change the underline and half-bright ones; the italic one is a
    boot parameter (vt.italic)."""

    italic: int = 2  # green
    underline: int = 6  # cyan
    half_bright: int = 8  # dark grey


@dataclass(frozen=True)
class Repertoire:
    """A model's modes, in one place: those the host changes, how they power on, and those it cannot change."""

    settable: frozenset[ModeSpec]  # the host sets and resets these (SM/RM, DECSET/DECRST)
    # Set at power-on and RIS, against each mode's own default. One outside `settable` is a
    # register the host can neither change nor ask about (the Linux console's Alt sends ESC).
    power_on: frozenset[ModeSpec] = frozenset()
    # Modes the host cannot change, by the DECRQM status they report: 1 or 2 for a setting
    # made elsewhere (Set-Up, a resource), 3 permanently set, 4 permanently reset.
    fixed: dict[ModeSpec, int] = field(default_factory=dict)


@dataclass(frozen=True)
class OperatingLevels:
    """What DECSCL takes away. Asked for a level from 61 up to the highest of `steps`, it selects the
    lowest step at or above it, and resets. Below a control's level the terminal ignores it, and above
    its last level too; below a
    mode's level the host can't change it and DECRQM doesn't know it; below a character set's level
    a designation of it is ignored, and above its last level too; below an SGR parameter's level it does nothing; below a feature's
    level the terminal goes without it."""

    steps: tuple[int, ...]  # the levels it has
    controls: Mapping[str, int]
    controls_until: Mapping[str, int] = field(default_factory=dict)  # the last level some controls are at
    modes: Mapping[ModeSpec, int] = field(default_factory=dict)
    charsets: Mapping[str, int] = field(default_factory=dict)
    charsets_until: Mapping[str, int] = field(default_factory=dict)  # the last level some sets are at
    renditions: Mapping[int, int] = field(default_factory=dict)
    features: Mapping[str, int] = field(default_factory=dict)
    hard_reset: bool = False  # RIS rather than DECSTR
    # xterm's parser reads each designation from a level, and ignores any other. One it reads but
    # has no set for, at that level or in national mode, designates ASCII.
    reads: Mapping[str, int] | None = None


def _at(level: int, *items: str | int | ModeSpec) -> dict:
    """Controls, modes, character sets, SGR parameters or features from this DECSCL level up."""
    return dict.fromkeys(items, level)


# xterm 407's (charproc.c and misc.c, vtXX_level). CSI $ and CSI & sequences are read from level 3,
# CSI * from 4, and only the ANSI form of DECRQM is a CSI $ one.
XTERM_LEVELS = OperatingLevels(
    steps=(61, 62, 63, 64),
    controls=_at(62, "SS2", "SS3", "S7C1T", "S8C1T", "DSR_PRINTER", "DSR_USER_KEYS", "DSR_KEYBOARD")
    | _at(63, "DECRQM_ANSI", "DECSPRTT", "DECRQTSR", "DECRQPSR", "DECSCPP", "DECSASD", "DECSSDT", "DECRQUPSS")
    | _at(63, "DECRQDE", "DSR_LOCATOR_STATUS", "DSR_LOCATOR_TYPE", "ANSI_LEVEL")
    | _at(64, "DECCARA", "DECRARA", "DECCRA", "DECFRA", "DECERA", "DECSERA", "DECIC", "DECDC", "DECBI", "DECFI")
    | _at(64, "DECSPPCS", "DECSCS", "DECSFC", "DECSCP", "DECSACE", "DECRQCRA", "DECINVM", "DECSNLS", "DA3")
    | _at(64, "DSR_MACRO_SPACE", "DSR_MEMORY_CHECKSUM", "DSR_DATA_INTEGRITY", "DSR_SESSIONS")
    | _at(65, "DECST8C"),
    modes=_at(62, DECNRCM)
    | _at(63, DEC131TM, DECEKEM, DECHCCM, DECKBUM, DECKKDM, DECLTM, DECPCCM, DECVCCM, DECXRLM)
    | _at(64, DECLRMM, DECKPM)
    | _at(65, DECNCSM),
    # "none of DECRQSS is valid for vt100's", the page in DECXCPR from the VT330's level, the
    # keyboard's status from level 3 and its type from 4, and "<" the user-preferred set from level
    # 3: DEC Supplemental below it.
    features=_at(62, "DECRQSS_DECSCL") | _at(63, "DECXCPR_PAGE", "KEYBOARD_STATUS", "UPSS") | _at(64, "KEYBOARD_TYPE"),
    # CASE_GSETS, GSETS3, GSETS5 and the rest; scs_table says which sets it has at each level.
    reads=_at(61, "B", "A", "0", "1", "2")
    | _at(62, "<", "4", "5", "6", "7", "=", "C", "E", "H", "I", "J", "K", "Q", "R", "Y", "Z", "f")
    | _at(63, "9", "`", ">", "%0", "%2", "%3", "%5", "%6", "%=", "96A")
    | _at(65, '"4', '">', '"?', "&4", "&5", "96B", "96F", "96H", "96L", "96M"),
    charsets=_at(63, "I", "J"),  # the VT382's JIS sets, at level 3 alone
    charsets_until=_at(63, "I", "J"),
)

# DEC's terminals have VT100 mode, level 1, and their own level, which includes those between. What
# VT100 mode ignores is from each manual; that it has no soft character sets is fonts.py's, and it
# has "only ASCII, national replacement characters, and DEC special graphics" (VT220 RM table 4-3,
# EK-VT3XX-TP-002 "Level 1"). DECSCL soft-resets, but on the VT510 "the terminal performs a hard
# reset (RIS)".
_VT100_MODE_LOCKING_SHIFTS = ("LS1R", "LS2", "LS2R", "LS3", "LS3R")
_BEYOND_VT100_MODE = ("<", *sorted(CHARSETS.keys() - NATIONAL_SETS.keys() - {"B", "0"}))
VT220_LEVELS = OperatingLevels(  # VT220 RM ch. 4: "(VT200 mode only)", and no G2 or G3 in VT100 mode
    steps=(61, 62),
    controls=_at(62, "ICH", "ECH", "DECSED", "DECSEL", "DECSCA", "SCS_G2", "SCS_G3", *_VT100_MODE_LOCKING_SHIFTS),
    charsets=_at(62, *_BEYOND_VT100_MODE),
    # Table 4-3: "The 8th bit of all received characters is set to zero"; the keyboard "Sends ASCII only";
    # and the special function keys and six editing keys "do not operate (except F11, F12, and F13)".
    features=_at(62, "EIGHT_BIT_CHARACTERS", "FUNCTION_KEYS"),
)
VT300_LEVELS = OperatingLevels(  # EK-VT3XX-TP-002, table 4-1, "Control Functions Ignored in Level 1"
    steps=(61, 63),
    controls=_at(63, "DECRQPSR", "DECRSPS_CIR", "DECRSPS_TABS", "DECRQTSR", "DECRSTS", "DECRSTS_CTR", "DECRQDE")
    | _at(63, "DECRQM", "DECRQM_ANSI", "DECRQSS", "DECSASD", "DECSSDT", "DECSCA", "DECSED", "DECSEL", "DECSTR")
    | _at(63, "DECUDK", "DSR_LOCATOR_STATUS", "DSR_LOCATOR_TYPE", "DSR_USER_KEYS", "DSR_KEYBOARD", "ECH", "ICH")
    | _at(63, "S7C1T", "S8C1T", *_VT100_MODE_LOCKING_SHIFTS),
    controls_until=_at(61, "DECID"),  # "In VT300 mode, the terminal ignores DECID."
    charsets=_at(63, *_BEYOND_VT100_MODE),
    renditions=_at(63, 22, 24, 25, 27, 28),  # table 7-1
    # Level 1: "sets the eighth bit of all received characters to 0", "The keyboard only sends 7-bit ASCII
    # characters", and the special-function keys (but F11-F13), six editing keys and UDKs "do not operate".
    features=_at(63, "EIGHT_BIT_CHARACTERS", "FUNCTION_KEYS"),
)
VT420_LEVELS = OperatingLevels(  # the VT420 user guide, ch. 9: "VT400 mode only"
    steps=(61, 64),
    controls=_at(64, "ECH", "DECSCA", "DECSED", "DECSEL", "DECCRA", "DECERA", "DECFRA", "DECSERA", "DECSACE")
    | _at(64, "DECCARA", "DECRARA", "DECRQCRA", "DECBI", "DECFI", "DECSASD", "DECSSDT", "DA3", "DSR_USER_KEYS")
    | _at(64, "DECRQTSR", "DECRSTS", "DECRQPSR", "DECRSPS_CIR", "DECRSPS_TABS", "DECRQM", "DECRQM_ANSI")
    | _at(64, "DECRQSS", "DECRQDE", "DECSTR", "S7C1T", "S8C1T", *_VT100_MODE_LOCKING_SHIFTS),
    controls_until=_at(61, "DECID"),  # the VT420 RM: "In VT400 mode, the terminal ignores DECID."
    charsets=_at(64, *_BEYOND_VT100_MODE),
    renditions=_at(64, 22, 24, 25, 27),
    features=_at(64, "FUNCTION_KEYS"),  # "The editing keys do not send codes" in VT100 mode, nor F6-F20 but F11-F13
)
VT510_LEVELS = OperatingLevels(  # the VT510 RM: "Available in: VT Level 4 mode only"; LS, DSR-UDK, S7C1T, S8C1T
    steps=(61, 64),
    controls=_at(64, "DECBI", "DECFI", "DECCARA", "DECCRA", "DECERA", "DECFRA", "DECRARA", "DECSERA", "DECSACE")
    | _at(64, "DECDC", "DECIC", "DECDMAC", "DECINVM", "DECSASD", "DECSSDT", "DECSCA", "DECSED", "DECSEL")
    | _at(64, "DECSLRM", "ECH", "ICH", "DA3", "DSR_USER_KEYS", "S7C1T", "S8C1T", *_VT100_MODE_LOCKING_SHIFTS),
    modes=_at(64, DECLRMM, DECNKM),
    charsets=_at(64, *_BEYOND_VT100_MODE),
    # DSR-KBD: "The terminal only sends Pst in VT level 4 mode", so not the type after it either. DSR-PP:
    # "In VT Level 1" a busy printer is not ready, and one assigned to the other session is no printer.
    # Its RM doesn't say what the function and editing keys send in VT100 and VT52 modes: as the VT220
    # to VT420, nothing, but F11-F13.
    features=_at(64, "KEYBOARD_STATUS", "KEYBOARD_TYPE", "SESSION_PRINTER_STATUS", "FUNCTION_KEYS"),
    hard_reset=True,
)


# XTWINOPS: 1-11 change the window, 13-21 report it, 22 and 23 keep a stack of titles, and from 24
# the lines per page (DECSLPP). 12 and 17 are no one's.
WINDOW_OPS = frozenset({*range(1, 12), 13, 14, 15, 16, *range(18, 25)})
DYNAMIC_COLOURS = frozenset(range(10, 20))


@dataclass(frozen=True)
class Model:
    """A terminal type expressed as data."""

    name: str
    da1_response: str  # Primary Device Attributes (answer to CSI c)
    da2_response: str | None = None  # Secondary DA (CSI > c); None if unsupported
    da3_response: str | None = "\033P!|00000000\033\\"  # Tertiary DA (CSI = c); None if unsupported
    # The primary DA in VT100 mode, as Set-Up's Terminal ID chooses it (VT220 RM 4.17.1.1): "\033[?1;2c"
    # for the VT100 ID, "\033[?1;0c" the VT101, "\033[?6c" the VT102. None: da1_response, the VT220 ID.
    vt100_mode_da1: str | None = None
    # DECTID's choices, by its Ps: the primary DA each Terminal ID answers with. Empty: no DECTID.
    terminal_ids: Mapping[int, str] = field(default_factory=dict)
    # Whether DECSTR restores DECSMKR's defaults, as the VT420's table 13-1 has it (the VT510's has no row).
    decstr_restores_modifier_keys: bool = False
    # DECSCL's level at power-on, which RIS leaves alone (xterm 407: decTerminalID's).
    conformance_level: int = 62
    # What DECSCL's lower levels take away; None: nothing, and it selects any level.
    levels: OperatingLevels | None = None
    # Default colours (16 ANSI + fg/bg/cursor) this terminal presents.
    palette: PaletteDefaults = PaletteDefaults()
    # Charset designators this terminal recognises for SCS; None means "all".
    charsets: frozenset[str] | None = None
    # The SGR parameters it has, as DEC's terminals list them; None: all that bittty reads.
    renditions: frozenset[int] | None = None
    # Sets this terminal draws its own way, by designator, in place of bittty's (charsets.CHARSETS).
    own_charsets: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    # Operations its devices handle that this terminal does nothing for (GNU screen's FF).
    ignores: frozenset[str] = frozenset()
    # How it ends its control strings (parser.core.STRING_RULES): as xterm, GNU screen, tmux or urxvt.
    strings: Literal["xterm", "screen", "tmux", "urxvt"] = "xterm"
    # False: a character from 0x80 to 0x9F does nothing, rather than being a C1 control.
    c1_controls: bool = True
    # The private modes DECSTR sets (True) and resets (False) after its soft reset: urxvt's and xterm's.
    soft_reset_modes: Mapping[int, bool] = field(default_factory=dict)
    # False: XTWINOPS 20 and 21 report empty labels, never the real ones (VTE, for CVE-2003-0070).
    reports_titles: bool = True
    # XTVERSION's answer, its name and version; None: no such report.
    version: str | None = None
    # The XTWINOPS it acts on or answers, 24 standing for every Ps from 24 (DEC's DECSLPP).
    window_ops: frozenset[int] = frozenset()
    # The dynamic colours (OSC 10-19) it sets and reports, and resets (OSC 110-119).
    dynamic_colours: frozenset[int] = frozenset()
    # How it reads a colour spec (colour_specs.READERS): with Xlib's XParseColor as xterm does, or
    # its own way.
    colour_specs: Literal["xlib", "urxvt", "vte", "kitty", "tmux"] = "xlib"
    # False: DECSC keeps the position, rendition and character sets, and DECRC leaves origin mode
    # alone and no wrap pending (vt.c's save_cur, urxvt's scr_cursor).
    saves_cursor_modes: bool = True
    # True: DECBI and DECFI pan at the page's edge, as xterm 407 does; False: DEC ignores them there.
    indexes_pan_at_page_edge: bool = False
    # False: only origin mode's region stops CUU, CUD, CNL, CPL and VPR, never a margin the cursor
    # starts inside (vt.c's gotoxy, kitty's screen_ensure_bounds).
    moves_stop_at_margins: bool = True
    # What ENQ answers until the user sets an answerback message.
    answerback: str = ""
    # The host line at the factory: its flow control decides whether the host's XOFF stops it.
    serial_line: SerialLine = SerialLine()
    # G0-G3 at power-on and reset, and what DECRC restores unsaved.
    power_on_g_sets: tuple[str, str, str, str] = ("B", "B", "B", "B")
    # Informational colour depth: "monochrome", "16", "256", or "truecolor".
    color_depth: str = "truecolor"
    # How this terminal encodes function keys and keyboard modifiers.
    keymap: KeyMap = field(default=XTERM_KEYMAP)
    # The modes this terminal has; its options add to them (see settable_modes).
    modes: Repertoire = Repertoire(BITTTY_MODES)
    # TERM-compatible name reported by XTGETTCAP; defaults to the model name.
    term_name: str | None = None
    # The terminfo entry the child is told it runs on (TERM); defaults to the model name.
    terminfo: str | None = None
    # Hardware fitted at power-on; contributes to the repertoire below.
    options: frozenset[Option] = field(default_factory=frozenset)
    # Non-mode control functions in the model's own software (e.g. the kitty
    # keyboard protocol), as opposed to being contributed by a fitted option.
    control_capabilities: frozenset[str] = EDITING
    # DEC hardware uses 0 for a valid DECRQSS request; modern emulators use 1.
    decrqss_valid_is_one: bool = True
    # xterm, rxvt-unicode and VTE end an OSC answer as its request ended, BEL or ST; kitty always with ST.
    osc_answer_ends_as_asked: bool = True
    udk_capacity: int = 4096  # byte budget for downloaded function-key strings
    # DECSSDT at power-on and RIS (0 none, 1 indicator); the status line needs DEC_STATUS_LINE.
    status_line_type: int = 0
    # Bytes of macro memory (DECDMAC); None: no macro reports at all. xterm answers with none.
    macro_space: int | None = None
    # The user-preferred supplemental set at power-on (DECRQUPSS); None: no such report.
    upss: str | None = None
    # The keyboard DSR's Ptyp for a VT and an enhanced PC layout; () is the VT220's report of
    # the language alone, and None no report at all.
    keyboard_types: tuple[int, ...] | None = None
    # Minutes without activity before the screen blanks at power-on; 0 never (the VT510's CRT saver).
    blank_timeout: int = 0
    # The lines a second smooth scroll adds: "6 lines per second" (VT100 UG, at 60 Hz); the VT510's
    # Smooth 2 is 9 (DECSSCLS).
    smooth_scroll_rate: int = 6
    # What the keyboard keeps while the host's XOFF stops the line, and how full it locks (keyboard/buffer.py).
    # None: keys wait with the rest of what the terminal sends.
    keyboard_buffer: KeyboardBufferSpec | None = None
    # How many replies the host's XOFF keeps waiting before the terminal reads no further: the VT420's
    # transmit buffer takes a report when it is empty, its report buffer one more, and with that one
    # waiting its firmware stops taking the host's data (23-068E9-00, 0x489F). None: no limit.
    waiting_replies: int | None = None
    # Whether RIS sends XOFF as it begins and XON when it is done (the VT420 RM and the VT510 RM).
    ris_flow_control: bool = False
    # Whether resizing re-wraps soft-wrapped lines (VTE and kitty always do).
    reflows: bool = False
    # Page memory as (lines per page, pages) pairs; a page size not listed has one page (DECSLPP).
    page_memory: tuple[tuple[int, int], ...] = ()
    # DECSWBV and DECSMBV; None: the host cannot set the bells' volume, and they ring high.
    bell_volumes: BellVolumes | None = None
    # None: the terminal draws its own attributes, rather than VGA text's colours and blink.
    vga_attributes: VgaAttributes | None = None
    # Bright colours for intensity: xterm's boldColors, bold text in 8-15 for the eight of SGR 30-37;
    # urxvt's intensityStyles, bold text's foreground and blinking text's background in 8-15 for 0-7.
    bold_colors: Literal["xterm", "urxvt"] | None = None
    # The keyboard's programmable LEDs, which DECLL lights: the VT100's L1-L4, the VT102's L1.
    programmable_leds: int = 0
    # The pixels in a cell that images are laid out on when the chrome has not said: the VT340's,
    # 800 x 480 for 80 x 24, which it always draws sixel in.
    cell_px: tuple[int, int] = (10, 20)
    sixel: SixelGraphics | None = None  # None: no sixel graphics
    kitty_graphics: KittyGraphics | None = None  # None: no kitty graphics
    iterm2_images: Iterm2Images | None = None  # None: no iTerm2 inline images
    soft_fonts: SoftFonts | None = None  # None: no soft character sets (DECDLD)
    # Its colours are the user's settings (xterm's resources, a theme), not the hardware's, so a
    # chrome's venue sets them (TerminalCaps.colours): drawn through the board, they look like the venue.
    colours_from_venue: bool = False

    @property
    def term(self) -> str:
        """The TERM value a child process is given."""
        return self.terminfo or self.name

    @property
    def environment(self) -> dict[str, str]:
        """The variables a child process is given to say what it runs on."""
        return {"TERM": self.term} | ({"COLORTERM": "truecolor"} if self.color_depth == "truecolor" else {})

    @property
    def settable_modes(self) -> frozenset[ModeSpec]:
        """The modes the host may set and reset: the model's own plus its options'."""
        return self.modes.settable.union(*(option.modes for option in self.options))

    @property
    def provides(self) -> frozenset[str]:
        """Non-mode capabilities: the model's own plus its installed options'."""
        if not self.options:
            return self.control_capabilities
        return self.control_capabilities.union(*(option.provides for option in self.options))

    def pages_for(self, lines: int) -> int:
        """How many pages of this height page memory holds."""
        return dict(self.page_memory).get(lines, 1)

    @property
    def printer_capabilities(self) -> PrinterCapabilities:
        """The printer repertoire of the installed port, if one is fitted."""
        for option in self.options:
            if option.printer is not None:
                return option.printer
        return NO_PRINTER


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
        | _fixed(4, DECARM, DECXRLM)
        | _fixed(3, XTERM_BLINK_XOR)
        | _fixed(2, CRM, DECSDM, SIXEL_SCROLL_RIGHT)  # CRM, and the sixel modes of a build without sixel
        | _fixed(1, XTERM_PRIVATE_COLOR_REGISTERS)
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

BITTTY = Model(
    name="bittty",
    terminfo="xterm-256color",
    da1_response="\033[?62;1;2;4;6;7;8;9;15;18;21;22;23c",
    term_name="xterm",
    da2_response="\033[>1;10;0c",
    keymap=BITTTY_KEYMAP,
    options=frozenset({VT510_PRINTER_PORT, VT510_COMM_PORTS, LOCATOR_PORT}),
    control_capabilities=XTERM_CONTROLS
    | frozenset(
        {
            DEC_CHECKSUM,
            DEC_CONFIDENCE_TEST,
            DEC_SECURE_RESET,
            DEC_ANSWERBACK,
            DEC_KEY_PROGRAMMING,
            ECMA_BACKWARD,
            ECMA_TAB_CONTROL,
            DEC_TAB_EVERY_8,
            XTERM_CLIPBOARD,
            SHELL_CWD,
            HYPERLINKS,
            NOTIFICATIONS,
            CONEMU_PROGRESS,
            SEMANTIC_PROMPTS,
            VSCODE_MARKS,
            SYSTEMD_CONTEXTS,
            LINUX_PALETTE,
            KITTY_KEYBOARD,
            DEC_KEYBOARD_LEDS,
            DEC_USER_KEYS,
            XTERM_MODIFY_KEYS,
            DEC_STATUS_LINE,
            XTERM_EXTRAS,
            DEC_DISPLAYED_EXTENT,
            DEC_UPSS,
            DEC_TERMINAL_STATE,
            DEC_KEYBOARD_DIALECT,
            DEC_KEY_MEMORY,
            DEC_EXTENDED_CPR,
            DEC_COMM_REPORTS,
            DEC_SCREEN_LINES,
            LINUX_SETTERM,
            KITTY_POINTER_SHAPES,
            KITTY_NOTIFICATIONS,
            KITTY_TEXT_SIZING,
            KITTY_COLOURS,
            KONSOLE_CURSOR,
            FRESH_LINE,
            KITTY_SCROLLBACK,
            SYNC_UPDATE_DCS,
            FOOT_WINDOW,
            XTERM_TERMCAP,
            SD_CARET,
        }
    ),
    modes=Repertoire(
        BITTTY_MODES,
        power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE, TEXT_REFLOW, XTERM_PRIVATE_COLOR_REGISTERS}),
        fixed=XTERM_ABSENT_MODES | XTERM_READ_ONLY_RESOURCES,
    ),
    macro_space=6144,
    upss="%5",
    keyboard_types=(4, 5),
    bell_volumes=XTERM_BELL_VOLUMES,
    version=f"bittty({VERSION})",
    indexes_pan_at_page_edge=True,
    window_ops=WINDOW_OPS,
    dynamic_colours=DYNAMIC_COLOURS,
    sixel=SixelGraphics(),
    kitty_graphics=KittyGraphics(),
    iterm2_images=Iterm2Images(),
    soft_fonts=VT510_FONTS,
    colours_from_venue=True,
    soft_reset_modes=XTERM_SOFT_RESET_MODES,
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
    modes=Repertoire(VT320_MODES, power_on=frozenset({DECSCLM}), fixed=_fixed(4, HEM) | SET_UP_CRM),
    soft_fonts=VT320_FONTS,
)

# The VT340 from its text programming manual (EK-VT3XX-TP-002, ch. 12), less what bittty
# lacks: ReGIS (3), local editing (13), windows and the second session (18, 19). Its sixel images follow the VT340 itself, not xterm (see bittty.sixel),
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
    modes=Repertoire(VT320_MODES | {DECSDM}, power_on=frozenset({DECSCLM}), fixed=_fixed(4, HEM) | SET_UP_CRM),
    sixel=SixelGraphics(rules="vt340", registers=16, palette=VT340_REGISTERS),
    page_memory=((24, 6), (36, 4), (72, 2)),  # a single session (TP ch. 6); 144 lines are one page
    soft_fonts=VT340_FONTS,
)

VT420 = Model(
    name="vt420",
    serial_line=DEC_XOFF_LINE,
    keyboard_buffer=VT420_KEYBOARD_BUFFER,
    waiting_replies=2,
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
        VT420_MODES, power_on=frozenset({DECSCLM}), fixed=UNIMPLEMENTED_ANSI_MODES | SET_UP_CRM | _fixed(4, DECHCCM)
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
        VT510_MODES, power_on=frozenset({DECSCLM}), fixed=UNIMPLEMENTED_ANSI_MODES | SET_UP_CRM | _fixed(4, DECHCCM)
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

LINUX = Model(
    name="linux",
    da1_response="\033[?6c",  # the linux console identifies as a VT102
    moves_stop_at_margins=False,
    da2_response=None,
    da3_response=None,
    color_depth="16",  # vt.c brings 256 colours and RGB down to the 8 hues and the intensity bit
    palette=VGA_PALETTE,
    keymap=LINUX_KEYMAP,
    control_capabilities=EDITING
    | {ECMA_CURSOR, ECMA_RELATIVE, LINUX_SETTERM, LINUX_CONTROLS, LINUX_CHARSETS, LINUX_PALETTE},
    saves_cursor_modes=False,
    vga_attributes=VgaAttributes(),
    modes=Repertoire(
        LINUX_MODES, power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE})
    ),  # keyboard.c KBD_DEFMODE sets VC_META: Alt sends ESC
)

# GNU screen — a VT100+AVO emulator; keymap and colours from terminfo (screen-256color).
# DA1 is the standard VT100-with-AVO reply; DA2 type 83 = 'S' (the screen/tmux/urxvt S/T/U
# pattern, with tmux=84 confirmed against a live session). Version field unverified.
SCREEN = Model(
    name="screen",
    strings="screen",
    da1_response="\033[?1;2c",
    da2_response="\033[>83;0;0c",
    da3_response=None,
    # A tab at the margin goes to the next line first (ansi.c, ForwardTab), as xterm's mode 41 does.
    modes=Repertoire(SCREEN_MODES, power_on=frozenset({XTERM_MORE_FIX})),
    ignores=frozenset({"C0_FF"}),  # Special() has no case for it
    color_depth="256",
    keymap=SCREEN_KEYMAP,
    control_capabilities=EDITING
    | {SCREEN_TITLE, SCREEN_CONTROLS, SD_CARET, VT100_LINE_REPORT, ECMA_CURSOR, ECMA_TABS, ECMA_SCROLL}
    | {DEC_SINGLE_SHIFTS, DEC_G2_G3, DEC_GR_SHIFTS, XTERM_TITLES},
    window_ops=frozenset({7, 8, 11, 21}),
    colours_from_venue=True,
)

# tmux as built by default (input.c): DA1 ?1;2c, a VT100 with AVO. One configured with images
# (--enable-sixel, as Debian builds it) adds 4 and decodes sixel itself; this model has no sixel.
# DA2 type 84 = 'T'. Shares screen's keymap.
TMUX = Model(
    name="tmux",
    colour_specs="tmux",
    strings="tmux",
    da1_response="\033[?1;2c",
    da2_response="\033[>84;0;0c",
    da3_response=None,
    color_depth="256",
    keymap=TMUX_KEYMAP,
    control_capabilities=EDITING
    | {TMUX_CONTROLS, ECMA_CURSOR, ECMA_TABS, ECMA_SCROLL, ECMA_REPEAT, DEC_CURSOR_STYLE}
    | {DEC_MODE_REPORTS, DEC_SETTING_REPORTS, XTERM_TITLES, XTERM_COLOUR_TABLE, SHELL_CWD, HYPERLINKS}
    | {SEMANTIC_PROMPTS},
    # 3.6a has no CHT, ESC Z, icon title or ANSI DECRQM; allow-rename is off, so ESC k names nothing.
    ignores=frozenset({"CHT", "DECID", "SET_ICON_TITLE", "DECRQM_ANSI"}),
    version="tmux 3.6a",
    window_ops=frozenset({14, 15, 16, 18, 19, 22, 23}),
    dynamic_colours=frozenset({10, 11, 12}),
    modes=Repertoire(
        TMUX_MODES, power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE})
    ),  # Alt/Meta is always an ESC prefix
    colours_from_venue=True,
)

# rxvt-unicode — keymap and colours from terminfo (rxvt-unicode-256color). DA1 is VT100+AVO;
# DA2 type 85 = 'U' (S/T/U pattern). Version field unverified.
URXVT = Model(
    name="rxvt-unicode",
    colour_specs="urxvt",
    terminfo="rxvt-unicode-256color",
    da1_response="\033[?1;2c",
    da2_response="\033[>85;95;0c",  # 'U', and 95 for 9.5: 9.31 still says so
    da3_response=None,
    modes=Repertoire(URXVT_MODES),
    own_charsets={"0": RXVT_SPECIAL_GRAPHICS},
    control_capabilities=EDITING
    | {URXVT_CONTROLS, ECMA_CURSOR, ECMA_RELATIVE, ECMA_BACKWARD, ECMA_TABS, ECMA_TAB_CONTROL, ECMA_SCROLL}
    | {DEC_G2_G3, DEC_SOFT_RESET, DEC_CURSOR_STYLE, DEC_MODE_REPORTS, XTERM_SAVE_MODES, XTERM_TITLES}
    | {XTERM_COLOUR_TABLE, XTERM_FONT},
    ignores=frozenset({"DECRQM_ANSI", "OSC_RESET_PALETTE", "OSC_RESET_DYNAMIC_COLOR"}),
    window_ops=frozenset({*range(1, 9), 11, 13, 14, 18, 19, 20, 21, 24}),
    dynamic_colours=frozenset({10, 11, 12, 13, 14, 17, 19}),
    reports_titles=False,  # unless insecure
    strings="urxvt",
    c1_controls=False,  # built without --enable-8bitctrls
    saves_cursor_modes=False,
    bold_colors="urxvt",
    answerback="\033[?1;2c",  # VT100_ANS
    soft_reset_modes={
        7: True,
        25: True,
        **dict.fromkeys((1, 3, 4, 5, 6, 9, 66, 1000, 1001, 1005, 1006, 1015, 1049), False),
    },  # fmt: skip
    color_depth="256",
    keymap=URXVT_KEYMAP,
    colours_from_venue=True,
)

# GNOME Terminal / VTE — live-verified against gnome-terminal (VTE 0.84): DA1 reports
# level 61 with ANSI colour (22) and rectangular editing (28); DA2 type 61 carries the
# VTE version in the firmware field (8400). Truecolour, xterm-family keymap.
GNOME = Model(
    name="gnome",
    colour_specs="vte",
    terminfo="xterm-256color",
    da1_response="\033[?61;1;21;22;28c",
    da2_response="\033[>61;8400;1c",
    da3_response="\033P!|7E565445\033\\",  # "~VTE" in hex (vteseq.cc, DA3)
    reports_titles=False,
    modes=Repertoire(VTE_MODES, power_on=frozenset({XTERM_ALTERNATE_SCROLL, VTE_ALT_ESCAPE}), fixed=VTE_FIXED_MODES),
    control_capabilities=EDITING
    | {VTE_TERMCAP, VTE_CONTROLS, VTE_TERMPROPS, ECMA_CURSOR, ECMA_TABS, ECMA_TAB_CONTROL, ECMA_SCROLL}
    | {ECMA_SHIFT, ECMA_REPEAT}
    | {DEC_TAB_EVERY_8, DEC_COLUMNS, DEC_CURSOR_STYLE, DEC_SOFT_RESET, DEC_SELECTIVE_ERASE, DEC_RECTANGLES}
    | {DEC_RECTANGLE_ATTRIBUTES, DEC_MODE_REPORTS, DEC_SETTING_REPORTS, XTERM_SAVE_MODES, XTERM_TITLES}
    | {XTERM_COLOUR_TABLE, XTERM_SPECIAL_COLOURS, SHELL_CWD, HYPERLINKS, CONEMU_PROGRESS, SEMANTIC_PROMPTS},
    # No ESC Z nor icon title.
    ignores=frozenset({"DECID", "SET_ICON_TITLE"}),
    version="VTE(8400)",
    window_ops=frozenset({1, 2, 4, 8, 11, 13, 14, 18, 19, 20, 21, 22, 23, 24}),
    dynamic_colours=frozenset({10, 11, 12, 17, 19}),
    color_depth="truecolor",
    keymap=XTERM_KEYMAP,
    reflows=True,
    colours_from_venue=True,
)

# kitty — live-verified (TERM=xterm-kitty). DA2 firmware field 4000 is the kitty version
# (0.40). DA1 as captured. Truecolour; xterm-family base keymap, plus the Kitty keyboard
# protocol handled by the keyboard device.
KITTY = Model(
    name="kitty",
    colour_specs="kitty",
    moves_stop_at_margins=False,
    terminfo="xterm-kitty",
    da1_response="\033[?62;52;c",
    da2_response="\033[>1;4000;45c",
    da3_response=None,
    color_depth="truecolor",
    keymap=XTERM_KEYMAP,
    control_capabilities=EDITING
    | {KITTY_KEYBOARD, KITTY_POINTER_SHAPES, KITTY_NOTIFICATIONS, KITTY_TEXT_SIZING}
    | {KITTY_COLOURS, KITTY_SCROLLBACK, SYNC_UPDATE_DCS, KITTY_TERMINFO}
    | {ECMA_CURSOR, ECMA_RELATIVE, ECMA_TABS, ECMA_SCROLL, ECMA_REPEAT, DEC_CURSOR_STYLE, DEC_SELECTIVE_ERASE}
    | {DEC_RECTANGLE_ATTRIBUTES, DEC_MODE_REPORTS, DEC_SETTING_REPORTS, XTERM_SAVE_MODES, XTERM_COLOUR_STACK}
    | {XTERM_TITLES, XTERM_COLOUR_TABLE, XTERM_POINTER_SHAPE, XTERM_CLIPBOARD, SHELL_CWD, HYPERLINKS}
    | {NOTIFICATIONS, CONEMU_PROGRESS, SEMANTIC_PROMPTS},
    # No ESC Z, icon title or DECRARA (vt-parser.c, 0.40).
    ignores=frozenset({"DECID", "SET_ICON_TITLE", "DECRARA"}),
    version="kitty(0.40.0)",
    window_ops=frozenset({14, 16, 18, 22, 23}),
    dynamic_colours=frozenset({10, 11, 12, 17, 19}),
    reflows=True,
    modes=Repertoire(
        KITTY_MODES, power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE, GRAPHEME_CLUSTERING})
    ),  # legacy text keys: Alt sends ESC; combining characters always join, though 2027 is unknown
    kitty_graphics=KittyGraphics(),
    colours_from_venue=True,
    osc_answer_ends_as_asked=False,
)

DEFAULT = BITTTY

# Resolve a $TERM name to a model (see get_model).
MODELS: dict[str, Model] = {
    "bittty": BITTTY,
    "xterm": XTERM,
    "xterm-256color": XTERM,
    "vt100": VT100,
    "vt102": VT102,
    "vt220": VT220,
    "vt320": VT320,
    "vt340": VT340,
    "vt420": VT420,
    "vt510": VT510,
    "linux": LINUX,
    "screen": SCREEN,
    "screen-256color": SCREEN,
    "tmux": TMUX,
    "tmux-256color": TMUX,
    "rxvt": URXVT,
    "rxvt-unicode": URXVT,
    "rxvt-unicode-256color": URXVT,
    "gnome": GNOME,
    "gnome-256color": GNOME,
    "vte": GNOME,
    "vte-256color": GNOME,
    "kitty": KITTY,
    "xterm-kitty": KITTY,
}


def get_model(term_name: str | None, default: Model = DEFAULT) -> Model:
    """Resolve a $TERM name to a model, falling back through shorter prefixes.

    So "xterm-kitty" or "screen.xterm-256color" degrade gracefully to the nearest
    known family, and an unknown or empty TERM yields the native BITTTY model.
    """
    name = term_name or ""
    while name:
        if name in MODELS:
            return MODELS[name]
        if "-" in name:
            name = name.rsplit("-", 1)[0]
        else:
            break
    return default
