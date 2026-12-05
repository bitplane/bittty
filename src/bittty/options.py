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
# The linux console's own (vt.c): CSI ? 5 n and ? 6 n answered as CSI 5 n and 6 n, and IL and DL
# from the cursor's row to the bottom margin wherever the cursor is, keeping a line of the region.
LINUX_CONTROLS = "linux.controls"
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
