"""Installed hardware options: what a terminal *is*, as opposed to what is plugged in.

Tier 1 of the peripheral model (see docs/peripherals.md). An option is a board, a
port or a ROM fitted at power-on — the Advanced Video Option in a VT100, the
printer port on a VT220. It decides the terminal's mode repertoire and what it
answers to Device Attributes.

The distinction that matters, and the one real hardware draws: **an option
enables modes; a connection does not.** A VT220 honours DECPFF and answers
DECSPRTT with nothing on the end of the cable, because the port is what the
terminal has. Whether a printer is actually attached only changes the status it
reports. So options live here, configuration lives in printer_config.py, and
what is on the far end lives in peripherals/.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .connections import PrinterStatus
from .devices.modes import DECHDPXM, DECMCM, DECPEX, DECPFF, DECXRLM, ModeSpec


@dataclass(frozen=True)
class PrinterCapabilities:
    """Printer protocol repertoire a printer port implements."""

    media_copy: bool = True
    configuration: bool = True
    disconnected_status: PrinterStatus = PrinterStatus.OFFLINE


NO_PRINTER = PrinterCapabilities(media_copy=False, configuration=False)


# Capabilities that are not modes. A control function is either implemented or
# not recognised at all, so these gate whether a device registers its handlers
# rather than what a mode table resolves to. They come from an installed option
# (the locator port) or from the model's own software (the kitty protocol).
# The editing functions came in two generations: IL, DL and DCH with the VT102, and
# ICH and ECH with the VT220. Every model since has both.
DEC_LINE_EDITING = "dec.line-editing"
DEC_CHARACTER_EDITING = "dec.character-editing"
EDITING = frozenset({DEC_LINE_EDITING, DEC_CHARACTER_EDITING})
DEC_LOCATOR = "dec.locator"
KITTY_KEYBOARD = "kitty.keyboard"
DEC_KEYBOARD_LEDS = "dec.keyboard-leds"
DEC_USER_KEYS = "dec.user-keys"
DEC_STATUS_LINE = "dec.status-line"
DEC_DISPLAYED_EXTENT = "dec.displayed-extent"  # DECRQDE
DEC_TERMINAL_STATE = "dec.terminal-state"  # DECRQTSR and DECRSTS
DEC_KEYBOARD_DIALECT = "dec.keyboard-dialect"  # DECKBD: the host selects the keyboard language
DEC_KEY_MEMORY = "dec.key-memory"  # DECPKA and DECRQPKFM: programmed key memory
DEC_EXTENDED_CPR = "dec.extended-cpr"  # DECXCPR: the cursor report with its page (VT420)
DEC_COMM_REPORTS = "dec.comm-reports"  # DSR ?75 and ?85: the line's data integrity and its sessions (VT420)
DEC_SCREEN_LINES = "dec.screen-lines"  # DECSNLS: the host sets the lines per screen (VT420)
VT100_LINE_REPORT = "dec.line-report"  # DECREQTPARM: the VT100's report of its line settings
DEC_HOST_LINE = "dec.host-line"  # the host line's settings: DECSCS, DECSFC, DECSPP, DECSCP and DECSTRL
XTERM_PASTE = "xterm.paste"  # pastes go with newlines as CR and disallowed controls as spaces
# DECTST, the confidence tests: the VT100's and VT102's ESC [ 2 ; Ps y, Ps a sum of weights, and from
# the VT220 on CSI 4 ; Ps ; ... y, each Ps a test.
VT100_CONFIDENCE_TEST = "dec.vt100-confidence-test"
DEC_CONFIDENCE_TEST = "dec.confidence-test"
DEC_SECURE_RESET = "dec.secure-reset"  # DECSR and its DECSRC confirmation (VT420)
DEC_LOCAL_FUNCTION_KEYS = "dec.local-function-keys"  # DECLFKC (VT420, VT510)
DEC_KEY_POSITION = "dec.key-position"  # DECSMKR, for DECKPM's reports (VT510)
DEC_LOCK_KEY_STYLE = "dec.lock-key-style"  # DECSLCK: Caps, Shift or Reverse Lock (VT510)
DEC_SCROLL_SPEED = "dec.scroll-speed"  # DECSSCLS: smooth scroll's speed, or jump (VT510)
DEC_CLOCK = "dec.clock"  # DECLTOD: the host sets the status line's clock (VT510)
DEC_KEY_PROGRAMMING = "dec.key-programming"  # DECPFK, DECPAK, DECCKD, DECRQKD, DECRQKT (VT510)
DEC_ANSWERBACK = "dec.answerback"  # DECLANS: the host loads the answerback message (VT510)
DEC_UPSS = "dec.upss"  # DECAUPSS: the host assigns the user-preferred supplemental set
XTERM_EXTRAS = "xterm.extras"  # title modes, pointer mode, XTREPORTSGR, and HP's memory lock
SD_CARET = "ecma.sd-caret"  # CSI Pn ^ as SD, the final ECMA-48's fifth edition misprinted, which xterm and screen keep
XTERM_MODIFY_KEYS = "xterm.modify-keys"  # key modifier resources beyond modifyOtherKeys, and their query
LINUX_SETTERM = "linux.setterm"  # CSI Ps ; Pn ]: the console's hardware registers (blanking, bell tone, colours)
SCREEN_TITLE = "screen.title"  # ESC k title ST: screen's window title, which tmux takes too
# screen's own (ansi.c): ESC g, its visual bell; CSI 6 p and 7 p, a Siemens 97801's cursor off and on;
# and ED above 2 as ED 0, EL modulo 3.
SCREEN_CONTROLS = "screen.controls"
# rxvt-unicode's own (command.C, screen.C): EL 3 as EL 0 but not while a wrap is pending, TBC 5 as
# TBC 3, CPR from the screen's corner whatever DECOM says, and OSC 702, its version.
URXVT_CONTROLS = "urxvt.controls"
# The linux console's own (vt.c): CSI ? 5 n and ? 6 n answered as CSI 5 n and 6 n, IL and DL from
# the cursor's row to the bottom margin wherever the cursor is, keeping a line of the region, and
# CSI ? c's cursor types: sizes of underline and the software cursor.
LINUX_CONTROLS = "linux.controls"
# The linux console's reading of characters (vt.c, consolemap.c): UTF-8 that ESC % @ turns off, G0 and G1
# holding maps of 256 bytes that apply only when it reads bytes, and controls shown by SO, CSI 3 h and SGR 11.
LINUX_CHARSETS = "linux.charsets"
KITTY_POINTER_SHAPES = "kitty.pointer-shapes"  # OSC 22 with operators: a stack of pointer shapes for each screen
KONSOLE_CURSOR = "konsole.cursor"  # OSC 50 ; CursorShape=n: Konsole's profile change of the cursor
KITTY_NOTIFICATIONS = "kitty.notifications"  # OSC 99: notifications in chunks, with queries and replies
KITTY_COLOURS = "kitty.colours"  # OSC 21: kitty's colour control, by name
KITTY_TEXT_SIZING = "kitty.text-sizing"  # OSC 66: text drawn in blocks of cells, at other sizes
XTERM_TERMCAP = "xterm.termcap"  # XTGETTCAP: the keys, colours and name, in one reply up to a name unknown
KITTY_TERMINFO = "kitty.terminfo"  # XTGETTCAP answered from the model's terminfo entry, a reply for each name
VTE_TERMCAP = "vte.termcap"  # XTGETTCAP as xterm's, but past the names unknown and those with no value
KITTY_SCROLLBACK = "kitty.scrollback"  # CSI 22 J: the screen into the scrollback, then erased
SYNC_UPDATE_DCS = "iterm2.sync-update-dcs"  # DCS = 1 s and = 2 s: mode 2026 in iTerm2's first form, which kitty takes
FOOT_WINDOW = "foot.window"  # OSC 176, the window's app-id, and OSC 555, a flash
FRESH_LINE = "semantic-prompts.fresh-line"  # OSC 133 ; L, and A and N before their mark, begin a fresh line

# Control families. Each terminal took its own pick of ECMA-48's, DEC's and xterm's controls and does
# nothing for the rest: CONTROLS says which operations each family brings, from each terminal's source
# or DEC's manuals. An operation in no family is one every terminal has.
ECMA_CURSOR = "ecma.cursor"
ECMA_RELATIVE = "ecma.relative"
ECMA_BACKWARD = "ecma.backward"  # in no DEC terminal, nor xterm
ECMA_TABS = "ecma.tabs"
ECMA_TAB_CONTROL = "ecma.tab-control"  # in no DEC terminal, nor xterm
ECMA_SCROLL = "ecma.scroll"  # on the VT340 and VT420, DEC's pan through page memory
ECMA_SHIFT = "ecma.shift"  # on the VT340, its pan sideways
ECMA_REPEAT = "ecma.repeat"  # in no DEC terminal
ECMA_PROTECTION = "ecma.protection"  # the VT330 and VT340's, and xterm's
DEC_DOUBLE_SIZE = "dec.double-size"
DEC_SINGLE_SHIFTS = "dec.single-shifts"
DEC_G2_G3 = "dec.g2-g3"
DEC_GR_SHIFTS = "dec.gr-shifts"
DEC_SOFT_RESET = "dec.soft-reset"
DEC_CONFORMANCE = "dec.conformance"
DEC_PROTECTION = "dec.protection"
DEC_SELECTIVE_ERASE = "dec.selective-erase"  # without DEC_PROTECTION nothing is protected: they erase all
DEC_ANSI_LEVELS = "dec.ansi-levels"
DEC_MODE_REPORTS = "dec.mode-reports"
DEC_SETTING_REPORTS = "dec.setting-reports"  # DECRQSS, for the settings of the controls the model has
DEC_PRESENTATION_STATE = "dec.presentation-state"
DEC_PAGE_WIDTH = "dec.page-width"
DEC_RECTANGLES = "dec.rectangles"
DEC_RECTANGLE_ATTRIBUTES = "dec.rectangle-attributes"
DEC_CHECKSUM = "dec.checksum"  # xterm's default disallowedWindowOps refuses it
DEC_COLUMNS = "dec.columns"
DEC_TAB_EVERY_8 = "dec.tab-every-8"
DEC_CURSOR_STYLE = "dec.cursor-style"
XTERM_SAVE_MODES = "xterm.save-modes"
XTERM_SGR_STACK = "xterm.sgr-stack"
XTERM_COLOUR_STACK = "xterm.colour-stack"
XTERM_MODIFY_OTHER_KEYS = "xterm.modify-other-keys"
XTERM_TITLES = "xterm.titles"
XTERM_COLOUR_TABLE = "xterm.colour-table"
XTERM_SPECIAL_COLOURS = "xterm.special-colours"
XTERM_POINTER_SHAPE = "xterm.pointer-shape"
XTERM_FONT = "xterm.font"
XTERM_CLIPBOARD = "xterm.clipboard"  # xterm's default disallowedWindowOps refuses it
SHELL_CWD = "osc.cwd"  # Terminal.app's
HYPERLINKS = "osc.hyperlinks"
NOTIFICATIONS = "osc.notifications"  # iTerm2's OSC 9 and rxvt's OSC 777 ; notify
CONEMU_PROGRESS = "conemu.progress"
SEMANTIC_PROMPTS = "semantic-prompts.marks"  # FinalTerm's
VSCODE_MARKS = "vscode.marks"
LINUX_PALETTE = "linux.palette"
# tmux's own (input.c, 3.6a): DECRQM answers only modes 12, 1004, 1006, 2004 and 2031, and DECRQSS
# only DECSCUSR.
TMUX_CONTROLS = "tmux.controls"
# VTE's own (vteseq.cc, 0.84): DECRQCRA's checksum always 0000, DECRQPSR's report always an error,
# and CSI ? 15 n answered for no printer.
VTE_CONTROLS = "vte.controls"
# VTE's termprops (OSC 666, termpropsregistry.cc): properties of the terminal a program sets, resets
# and signals, its OSC 9 ; 4 progress among them.
VTE_TERMPROPS = "vte.termprops"
# systemd's hierarchical contexts (OSC 3008, UAPI.15). No terminal acts on them yet: VTE 0.84 reads
# and drops them.
SYSTEMD_CONTEXTS = "systemd.contexts"

CONTROLS: dict[str, frozenset[str]] = {
    ECMA_CURSOR: frozenset({"CNL", "CPL", "CHA", "HPA", "VPA"}),
    ECMA_RELATIVE: frozenset({"HPR", "VPR"}),
    ECMA_BACKWARD: frozenset({"HPB", "VPB"}),
    ECMA_TABS: frozenset({"CHT", "CBT"}),
    ECMA_TAB_CONTROL: frozenset({"CTC"}),
    ECMA_SCROLL: frozenset({"SU", "SD"}),
    ECMA_SHIFT: frozenset({"SL", "SR"}),
    ECMA_REPEAT: frozenset({"REP"}),
    ECMA_PROTECTION: frozenset({"SPA", "EPA"}),
    DEC_DOUBLE_SIZE: frozenset({"DECDHL_TOP", "DECDHL_BOTTOM", "DECDWL", "DECSWL"}),
    DEC_SINGLE_SHIFTS: frozenset({"SS2", "SS3"}),
    DEC_G2_G3: frozenset({"SCS_G2", "SCS_G3", "LS2", "LS3"}),
    DEC_GR_SHIFTS: frozenset({"LS1R", "LS2R", "LS3R"}),
    DEC_SOFT_RESET: frozenset({"DECSTR"}),
    VT100_CONFIDENCE_TEST: frozenset({"DECTST"}),
    DEC_CONFIDENCE_TEST: frozenset({"DECTST"}),
    DEC_SECURE_RESET: frozenset({"DECSR"}),
    DEC_ANSWERBACK: frozenset({"DECLANS"}),
    DEC_KEY_POSITION: frozenset({"DECSMKR"}),
    DEC_LOCAL_FUNCTION_KEYS: frozenset({"DECLFKC"}),
    DEC_LOCK_KEY_STYLE: frozenset({"DECSLCK"}),
    DEC_KEY_PROGRAMMING: frozenset({"DECPFK", "DECPAK", "DECCKD", "DECRQKD", "DECRQKT"}),
    DEC_CONFORMANCE: frozenset({"DECSCL", "S7C1T", "S8C1T"}),
    DEC_PROTECTION: frozenset({"DECSCA"}),
    DEC_SELECTIVE_ERASE: frozenset({"DECSED", "DECSEL"}),
    DEC_ANSI_LEVELS: frozenset({"ANSI_LEVEL"}),
    DEC_MODE_REPORTS: frozenset({"DECRQM", "DECRQM_ANSI"}),
    DEC_SETTING_REPORTS: frozenset({"DECRQSS"}),
    DEC_PRESENTATION_STATE: frozenset({"DECRQPSR", "DECRSPS_CIR", "DECRSPS_TABS"}),
    DEC_PAGE_WIDTH: frozenset({"DECSCPP"}),
    DEC_RECTANGLES: frozenset({"DECFRA", "DECERA", "DECSERA", "DECCRA"}),
    DEC_RECTANGLE_ATTRIBUTES: frozenset({"DECCARA", "DECRARA", "DECSACE"}),
    DEC_CHECKSUM: frozenset({"DECRQCRA"}),
    DEC_COLUMNS: frozenset({"DECIC", "DECDC", "DECBI", "DECFI"}),
    DEC_TAB_EVERY_8: frozenset({"DECST8C"}),
    DEC_CURSOR_STYLE: frozenset({"DECSCUSR"}),
    XTERM_SAVE_MODES: frozenset({"XTSAVE", "XTRESTORE"}),
    XTERM_SGR_STACK: frozenset({"XTPUSHSGR", "XTPOPSGR"}),
    XTERM_COLOUR_STACK: frozenset({"XTPUSHCOLORS", "XTPOPCOLORS", "XTREPORTCOLORS"}),
    XTERM_MODIFY_OTHER_KEYS: frozenset({"XTMODKEYS", "XTDISABLEMODKEYS"}),
    XTERM_TITLES: frozenset({"SET_ICON_AND_WINDOW_TITLE", "SET_ICON_TITLE", "SET_WINDOW_TITLE"}),
    XTERM_COLOUR_TABLE: frozenset({"OSC_SET_PALETTE", "OSC_RESET_PALETTE"}),
    XTERM_SPECIAL_COLOURS: frozenset({"OSC_SPECIAL_COLOR", "OSC_SPECIAL_COLOR_ENABLE", "OSC_RESET_SPECIAL_COLOR"}),
    XTERM_POINTER_SHAPE: frozenset({"OSC_POINTER_SHAPE"}),
    XTERM_FONT: frozenset({"OSC_FONT"}),
    XTERM_CLIPBOARD: frozenset({"OSC_CLIPBOARD"}),
    SHELL_CWD: frozenset({"OSC_CWD"}),
    HYPERLINKS: frozenset({"OSC_HYPERLINK"}),
    NOTIFICATIONS: frozenset({"OSC_NOTIFY"}),
    CONEMU_PROGRESS: frozenset({"CONEMU_PROGRESS"}),
    SEMANTIC_PROMPTS: frozenset({"MARK"}),
    VSCODE_MARKS: frozenset({"VSCODE_MARK"}),
    LINUX_PALETTE: frozenset({"LINUX_PALETTE_SET", "LINUX_PALETTE_RESET"}),
    VTE_CONTROLS: frozenset({"DECRQCRA", "DECRQPSR"}),
    VTE_TERMPROPS: frozenset({"VTE_TERMPROP"}),
    SYSTEMD_CONTEXTS: frozenset({"OSC_CONTEXT"}),
}

# The DEC generations, each with its predecessor's.
VT100_CONTROLS = frozenset({DEC_DOUBLE_SIZE, VT100_CONFIDENCE_TEST})
VT102_CONTROLS = VT100_CONTROLS | {DEC_LINE_EDITING, DEC_SINGLE_SHIFTS}
VT220_CONTROLS = VT102_CONTROLS - {VT100_CONFIDENCE_TEST} | {DEC_CONFIDENCE_TEST, DEC_CHARACTER_EDITING, DEC_G2_G3}
VT220_CONTROLS |= {DEC_GR_SHIFTS, DEC_SOFT_RESET, DEC_CONFORMANCE, DEC_PROTECTION, DEC_SELECTIVE_ERASE}
VT320_CONTROLS = VT220_CONTROLS | {DEC_ANSI_LEVELS, DEC_MODE_REPORTS, DEC_SETTING_REPORTS, DEC_PRESENTATION_STATE}
VT320_CONTROLS |= {DEC_PAGE_WIDTH}
VT420_CONTROLS = VT320_CONTROLS | {ECMA_SCROLL, DEC_RECTANGLES, DEC_RECTANGLE_ATTRIBUTES, DEC_CHECKSUM, DEC_COLUMNS}
VT420_CONTROLS |= {DEC_SECURE_RESET}
VT510_CONTROLS = VT420_CONTROLS | {ECMA_CURSOR, ECMA_RELATIVE, ECMA_TABS, DEC_TAB_EVERY_8, DEC_CURSOR_STYLE}
# xterm 407 at its default VT420 level (charproc.c's parse tables, misc.c's do_osc).
XTERM_CONTROLS = VT420_CONTROLS - {DEC_CHECKSUM, DEC_CONFIDENCE_TEST, DEC_SECURE_RESET}
XTERM_CONTROLS |= {ECMA_CURSOR, ECMA_RELATIVE, ECMA_TABS, ECMA_SHIFT}
XTERM_CONTROLS |= {ECMA_REPEAT, ECMA_PROTECTION, DEC_CURSOR_STYLE, XTERM_SAVE_MODES, XTERM_SGR_STACK}
XTERM_CONTROLS |= {XTERM_COLOUR_STACK, XTERM_MODIFY_OTHER_KEYS, XTERM_TITLES, XTERM_COLOUR_TABLE}
XTERM_CONTROLS |= {XTERM_SPECIAL_COLOURS, XTERM_POINTER_SHAPE, XTERM_FONT}


@dataclass(frozen=True)
class Option:
    """One hardware option installed in a terminal.

    Options compose by union: the modes a model's host may set are its own plus
    everything its options contribute.
    """

    name: str
    modes: frozenset[ModeSpec] = field(default_factory=frozenset)  # the modes it adds
    provides: frozenset[str] = field(default_factory=frozenset)
    printer: PrinterCapabilities | None = None


# A printer port brings its print modes, and the serial host ports their line's
# communication modes: a terminal without the port does not recognise them at all.
PRINTER_PORT_MODES = frozenset({DECPFF, DECPEX})
HOST_LINE_MODES = frozenset({DECXRLM, DECMCM, DECHDPXM})


# --- printer ports --------------------------------------------------------- #
# Every DEC terminal from the VT100's EIA auxiliary port onward had one; no
# software emulator does, except xterm's print-to-pipe fiction.

DEC_PRINTER_PORT = Option(
    "dec-printer-port",
    modes=PRINTER_PORT_MODES,
    printer=PrinterCapabilities(configuration=False),
)

VT510_PRINTER_PORT = Option(
    "vt510-printer-port",
    modes=PRINTER_PORT_MODES,
    printer=PrinterCapabilities(),
)

XTERM_PRINTER_PIPE = Option(
    "xterm-printer-pipe",
    modes=PRINTER_PORT_MODES,
    printer=PrinterCapabilities(configuration=False, disconnected_status=PrinterStatus.NOT_READY),
)


# --- locator port ---------------------------------------------------------- #
# DEC shipped two locator devices on one micro-DIN port: the VSXXX-AA mouse and
# the VSXXX-AB graphics tablet (VT330/VT340). The port is what enables DECELR
# and friends; whether a device is on the end of it only changes the report.

LOCATOR_PORT = Option("locator-port", provides=frozenset({DEC_LOCATOR}))


# --- host comm ports -------------------------------------------------------- #
# The VT510's host session runs on comm1 (RS232) or comm2 (MMJ). The terminal holds
# the line's settings and communication modes and offers them to the connection.

VT510_COMM_PORTS = Option(
    "vt510-comm-ports",
    modes=HOST_LINE_MODES,
    provides=frozenset({DEC_HOST_LINE}),
)
