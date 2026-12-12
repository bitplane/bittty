"""The modes: every ANSI and DEC private mode bittty knows, and the device that keeps them.

A mode is set and reset with SM/RM (ANSI) or DECSET/DECRST (private), and asked about with
DECRQM. Each one is a ModeSpec below: its number, who defined it, what it means and what
setting it does. A spec is the mode's identity; a model's repertoire (bittty.model) is a set of
them. Mode numbers are not unique across terminal families, so several specs can share a
number (DECCOLM has four), and a model may hold only one of them.

A spec with no behaviour is a mode bittty knows of but does not implement: it is recorded so
that the mode table (docs/DEC_private.md, generated from this module) is complete, and so a
model can name it among the modes it reports but the host cannot change.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from ..caps import MODE_STATES
from ..constants import ERASE_ALL, ERASE_SAVED_LINES
from ..keyboard.styles import KeyboardStyle
from ..operations import Operation
from ..present import (
    AmbiguousWidthChanged,
    ChromeResourcesChanged,
    CrtChanged,
    CursorBlinkChanged,
    CursorVisibilityChanged,
    GraphemeClusteringChanged,
    KeyboardIndicatorChanged,
    KeyboardLockChanged,
    MouseCaptureChanged,
    PresentEvent,
    ReverseScreenChanged,
    SmoothScrollChanged,
    SyncOutputChanged,
)
from .base import Device

if TYPE_CHECKING:
    from .board import Board


class MouseProtocol(Enum):
    """Mutually exclusive application mouse protocols."""

    OFF = "off"
    X10 = "x10"
    NORMAL = "normal"
    BUTTON = "button"
    ANY = "any"
    LOCATOR = "locator"


class MouseEncoding(Enum):
    """Mutually exclusive encodings for xterm-family mouse reports."""

    LEGACY = "legacy"
    UTF8 = "utf8"
    SGR = "sgr"
    SGR_PIXELS = "sgr-pixels"
    URXVT = "urxvt"


# What the chrome is told when a mode changes: the event for the current state, or None
# when this terminal has nothing to say. See the tell_* functions below.
Tell = Callable[["ModeDevice"], PresentEvent | None]


@dataclass(frozen=True, eq=False)
class ModeSpec:
    """One mode: its number, who defined it, what it means, and what setting it does."""

    number: int
    origin: str  # who defined it: ECMA-48, DEC, xterm, rxvt, ...
    description: str
    attr: str | None = None  # the device register this mode drives, if any
    private: bool = True
    default: bool = False  # the register's value at power-on
    invert: bool = False  # "set" stores the negation (modes 12, 66)
    apply_fn: Callable[[ModeDevice, bool], None] | None = None  # side effect
    status_fn: Callable[[ModeDevice], int] | None = None  # custom DECRQM status
    tells: Tell | None = None  # what the chrome hears when it changes
    save_fn: Callable[[ModeDevice], None] | None = None  # XTSAVE, for a mode that is an action
    restore_fn: Callable[[ModeDevice], None] | None = None
    inert: bool = False  # kept and reported, but nothing acts on it yet: not implemented

    @property
    def key(self) -> tuple[bool, int]:
        return (self.private, self.number)

    @property
    def implemented(self) -> bool:
        """Whether setting it does something; otherwise bittty only knows of it, or only keeps it."""
        return not self.inert and (self.attr, self.apply_fn, self.status_fn) != (None, None, None)

    def apply(self, device: ModeDevice, value: bool) -> None:
        if self.attr is not None:
            setattr(device, self.attr, (not value) if self.invert else value)
        if self.apply_fn is not None:
            self.apply_fn(device, value)

    def status(self, device: ModeDevice) -> int:
        """DECRQM status: 1 = set, 2 = reset, 0 = not recognised."""
        if self.status_fn is not None:
            return self.status_fn(device)
        if self.attr is not None:
            return 1 if getattr(device, self.attr) != self.invert else 2
        return 0


# --- what the chrome is told --- #


def tell_mouse_capture(device: ModeDevice) -> MouseCaptureChanged:
    return MouseCaptureChanged(device.board.mouse.capture())


def tell_cursor_visibility(device: ModeDevice) -> CursorVisibilityChanged:
    return CursorVisibilityChanged(device.cursor_visible)


def tell_cursor_blink(device: ModeDevice) -> CursorBlinkChanged:
    return CursorBlinkChanged(device.cursor_blinking)


def tell_reverse_screen(device: ModeDevice) -> ReverseScreenChanged:
    return ReverseScreenChanged(device.reverse_screen)


def tell_sync_output(device: ModeDevice) -> SyncOutputChanged:
    return SyncOutputChanged(device.synchronized_output)


def tell_ambiguous_width(device: ModeDevice) -> AmbiguousWidthChanged | None:
    """1 or 2, on a terminal with mode 8840; nothing on one that cannot change it."""
    if not device.recognizes(True, 8840):
        return None
    return AmbiguousWidthChanged(2 if _ambiguous_width_double(device) else 1)


def tell_grapheme_clustering(device: ModeDevice) -> GraphemeClusteringChanged:
    return GraphemeClusteringChanged(device.grapheme_clustering)


def tell_keyboard_lock(device: ModeDevice) -> KeyboardLockChanged:
    return KeyboardLockChanged(device.board.keyboard.locked)


def tell_keyboard_indicators(device: ModeDevice) -> KeyboardIndicatorChanged | None:
    """The keyboard LEDs (num, caps, scroll); nothing on a terminal with no LEDs to speak of."""
    keyboard = device.board.keyboard
    if not keyboard.leds_fitted and not device.recognizes(True, 110):
        return None
    return KeyboardIndicatorChanged(*keyboard.indicator_lights())


def tell_chrome_resources(device: ModeDevice) -> ChromeResourcesChanged:
    return ChromeResourcesChanged(device.chrome_resources())


def tell_smooth_scroll(device: ModeDevice) -> SmoothScrollChanged:
    rate = device.board.model.smooth_scroll_rate
    return SmoothScrollChanged(device.smooth_scroll, rate * 2 if device.fast_scroll else rate)


def _smooth_2(device: ModeDevice, value: bool) -> None:
    """ "DECSCLM can change the scroll speed between Smooth 2 and Jump scroll" (VT510 RM, DECSSCLS)."""
    device.fast_scroll = False


def tell_crt(device: ModeDevice) -> CrtChanged | None:
    """The CRT settings, on a terminal with any of their modes; nothing on one without."""
    if not any(device.has(spec) for spec in (DECINLM, DECCRTSM, DECOSCNM)):
        return None
    return CrtChanged(device.interlace, device.overscan, device.board.console.blank_timeout)


# --- side effects for modes that do more than flip a flag --- #


def _status_of(is_set: Callable[[ModeDevice], bool]) -> Callable[[ModeDevice], int]:
    """A DECRQM status function: 1 (set) while is_set holds, else 2 (reset)."""
    return lambda device: 1 if is_set(device) else 2


def _register(owner: Callable[[ModeDevice], object], attr: str) -> dict:
    """A mode kept as a flag on another device: its setter and its DECRQM status."""
    return {
        "apply_fn": lambda device, value: setattr(owner(device), attr, value),
        "status_fn": _status_of(lambda device: getattr(owner(device), attr)),
    }


_KEYBOARD_MODES = (1050, 1051, 1052, 1053, 1060, 1061)


def _save_keyboard_style(device: ModeDevice) -> None:
    keyboard = device.board.keyboard
    keyboard.saved_style = keyboard.style
    # Xterm uses one shared save slot for this entire selection family.
    for number in _KEYBOARD_MODES:
        if (True, number) in device._modes:
            device._saved_private_modes[number] = None


def _restore_keyboard_style(device: ModeDevice) -> None:
    device.board.keyboard.style = device.board.keyboard.saved_style


def _keyboard_style(number: int, description: str, style: KeyboardStyle) -> ModeSpec:
    return ModeSpec(
        number,
        "xterm",
        description,
        apply_fn=lambda d, enabled: setattr(d.board.keyboard, "style", style if enabled else KeyboardStyle.DEFAULT),
        status_fn=_status_of(lambda d: d.board.keyboard.style is style),
        save_fn=_save_keyboard_style,
        restore_fn=_restore_keyboard_style,
    )


def _mouse_mode(
    number: int,
    origin: str,
    description: str,
    attr: str,
    member: MouseProtocol | MouseEncoding,
    off: MouseProtocol | MouseEncoding,
    tells: Tell | None,
) -> ModeSpec:
    """One of a mutually exclusive mouse selection: setting selects it, resetting deselects it only if selected."""

    def apply(device: ModeDevice, enabled: bool) -> None:
        mouse = device.board.mouse
        if enabled or getattr(mouse, attr) is member:
            setattr(mouse, attr, member if enabled else off)

    return ModeSpec(
        number,
        origin,
        description,
        apply_fn=apply,
        status_fn=_status_of(lambda device: getattr(device.board.mouse, attr) is member),
        tells=tells,
    )


def _mouse_protocol(number: int, description: str, protocol: MouseProtocol) -> ModeSpec:
    return _mouse_mode(number, "xterm", description, "protocol", protocol, MouseProtocol.OFF, tell_mouse_capture)


def _mouse_encoding(number: int, origin: str, description: str, encoding: MouseEncoding) -> ModeSpec:
    return _mouse_mode(number, origin, description, "encoding", encoding, MouseEncoding.LEGACY, None)


def _chrome_resource(number: int, origin: str, description: str, name: str, default: bool) -> ModeSpec:
    """An xterm resource the chrome carries out: the board keeps it, reports it and tells the chrome."""
    return ModeSpec(
        number,
        origin,
        description + " (a chrome resource: kept, reported and passed to the chrome)",
        "chrome_" + name.replace("-", "_"),
        default=default,
        tells=tell_chrome_resources,
    )


def _set_delete_mode(device: ModeDevice, value: bool) -> None:
    device.board.keyboard.delete_mode = value


def _save_delete(device: ModeDevice) -> None:
    device.board.keyboard.saved_delete_mode = device.board.keyboard.delete_mode


def _restore_delete(device: ModeDevice) -> None:
    device.board.keyboard.delete_mode = device.board.keyboard.saved_delete_mode


def _decanm(device: ModeDevice, value: bool) -> None:
    device.board.set_vt52(not value)


def _dec_deccolm(device: ModeDevice, value: bool) -> None:
    device.board.blitter.set_column_mode(132 if value else 80)


def _xterm_deccolm(device: ModeDevice, value: bool) -> None:
    # xterm ignores DECCOLM unless mode 40 permits it — reset strings carry ?3l,
    # and honouring it ungated shrinks any wider terminal to 80 columns.
    if device.allow_column_mode:
        device.board.blitter.set_column_mode(132 if value else 80)


def _clear_and_home(device: ModeDevice) -> None:
    device.board.blitter.clear_screen(2)
    device.board.cursor.set_position(0, 0)


def _tmux_deccolm(device: ModeDevice, value: bool) -> None:
    _clear_and_home(device)


def _tmux_column_status(device: ModeDevice) -> int:
    return 4  # tmux recognises DECCOLM but reports it permanently reset


def _kitty_deccolm(device: ModeDevice, value: bool) -> None:
    if value:
        _clear_and_home(device)


def _alt_screen(device: ModeDevice, value: bool) -> None:
    if device.allow_alt_screen:
        device.board.blitter.switch_screen(value)


def _save_restore_cursor(device: ModeDevice, value: bool) -> None:
    if not device.allow_alt_screen:
        return
    if value:
        device.board.cursor.save()
    else:
        device.board.cursor.restore()


def _save_cursor_mode(device: ModeDevice) -> None:
    device.board.cursor.save()


def _restore_cursor_mode(device: ModeDevice) -> None:
    device.board.cursor.restore()


def _alt_screen_cleared_on_leaving(device: ModeDevice, value: bool) -> None:
    """1047: as 47, but clearing the alternate screen before switching from it (xterm 407)."""
    blitter = device.board.blitter
    if device.allow_alt_screen and not value and blitter.in_alt_screen:
        blitter.clear_screen(ERASE_ALL)
    _alt_screen(device, value)


def _alt_screen_and_cursor(device: ModeDevice, value: bool) -> None:
    """1049: save the cursor and switch to the alternate screen, clearing it after (xterm 407)."""
    if not device.allow_alt_screen:
        return
    if value:
        device.board.cursor.save()
        device.board.blitter.switch_screen(True)
        device.board.blitter.clear_screen(ERASE_ALL)
    else:
        device.board.blitter.switch_screen(False)
        device.board.cursor.restore()


def _allow_alt_screen(device: ModeDevice, value: bool) -> None:
    if not value:
        device.board.blitter.switch_screen(False)


def _declrmm(device: ModeDevice, value: bool) -> None:
    if value:
        # Horizontal margins and row-wide double-size attributes cannot coexist.
        for page in device.board.blitter.videos:
            page.reset_line_attributes()
    else:
        # Disabling left/right margin mode resets the margins to the full width.
        device.board.blitter.reset_left_right_margins()


_column_status = _status_of(lambda device: device.board.width == 132)
_alt_screen_status = _status_of(lambda device: device.board.blitter.in_alt_screen)


def _page_coupling(device: ModeDevice, value: bool) -> None:
    if value:
        device.board.blitter.couple_display()


def _host_line_mode(field: str) -> dict:
    """A communication mode kept in the host line's settings: its setter and its DECRQM status."""

    def apply(device: ModeDevice, value: bool) -> None:
        device.board.comm.update(**{field: value})

    return {"apply_fn": apply, "status_fn": _status_of(lambda device: getattr(device.board.comm.line, field))}


def _right_to_left(device: ModeDevice, value: bool) -> None:
    device.board.blitter.set_right_to_left(value)


def _crt_saver(device: ModeDevice, value: bool) -> None:
    """DECCRTSM drives the blank-timeout register: the VT510 blanks after 30 minutes."""
    device.board.console.blank_timeout = 30 if value else 0


def _ambiguous_width(device: ModeDevice, value: bool) -> None:
    device.board.blitter.set_ambiguous_width(2 if value else 1)


def _ambiguous_width_double(device: ModeDevice) -> bool:
    return device.board.blitter.width_policy.ambiguous_width == 2


def _grapheme_clustering(device: ModeDevice, value: bool) -> None:
    device.board.blitter.set_grapheme_clustering(value)


def _printer(device: ModeDevice):
    return device.board.printer


def _ignore_null(device: ModeDevice, value: bool) -> None:
    device.board.printer.set_ignore_null(value)


def _conceal_answerback(device: ModeDevice, value: bool) -> None:
    if value:
        device.board.console.answerback.conceal()


def _inband_resize(device: ModeDevice, value: bool) -> None:
    if value:
        device.board.report_resize()


def _margin_bell(device: ModeDevice, value: bool) -> None:
    device.board.console.speaker.rearm()


# --- ANSI modes (ECMA-48), set with SM and reset with RM --- #
# Autowrap and cursor visibility are DEC *private* 7 and 25, not ANSI.

GATM = ModeSpec(1, "ECMA-48", "GATM - Guarded Area Transfer Mode", private=False)
KAM = ModeSpec(
    2,
    "ECMA-48",
    "KAM - Keyboard Action Mode (locks the keyboard)",
    "keyboard_locked",
    private=False,
    tells=tell_keyboard_lock,
)
CRM = ModeSpec(3, "ECMA-48", "CRM - Control Representation Mode (show controls; DEC: Set-Up only)", private=False)
IRM = ModeSpec(4, "ECMA-48", "IRM - Insertion Replacement Mode", "insert_mode", private=False)
SRTM = ModeSpec(5, "ECMA-48", "SRTM - Status Report Transfer Mode", private=False)
ERM = ModeSpec(6, "ECMA-48", "ERM - Erasure Mode", private=False)
VEM = ModeSpec(7, "ECMA-48", "VEM - Line Editing Mode", private=False)
BDSM = ModeSpec(8, "ECMA-48", "BDSM - Bi-Directional Support Mode", private=False)
DCSM = ModeSpec(9, "ECMA-48", "DCSM - Device Component Select Mode", private=False)
HEM = ModeSpec(10, "ECMA-48", "HEM - Character Editing Mode", private=False)
PUM = ModeSpec(11, "ECMA-48", "PUM - Positioning Unit Mode", private=False)
SRM = ModeSpec(12, "ECMA-48", "SRM - Send/Receive Mode (reset: local echo)", "local_echo", private=False, invert=True)
FEAM = ModeSpec(13, "ECMA-48", "FEAM - Format Effector Action Mode", private=False)
FETM = ModeSpec(14, "ECMA-48", "FETM - Format Effector Transfer Mode", private=False)
MATM = ModeSpec(15, "ECMA-48", "MATM - Multiple Area Transfer Mode", private=False)
TTM = ModeSpec(16, "ECMA-48", "TTM - Transfer Termination Mode", private=False)
SATM = ModeSpec(17, "ECMA-48", "SATM - Selected Area Transfer Mode", private=False)
TSM = ModeSpec(18, "ECMA-48", "TSM - Tabulation Stop Mode", private=False)
EBM = ModeSpec(19, "ECMA-48", "EBM - Editing Boundary Mode", private=False)
LNM = ModeSpec(20, "ECMA-48", "LNM - Line Feed/New Line Mode", "linefeed_newline_mode", private=False)
# urxvt's: Return sends CR LF, and a line feed from the host stays one (command.C, PrivMode_LFNL).
URXVT_LNM = ModeSpec(20, "urxvt", "LNM, for the keyboard only: Return sends CR LF", "return_newline", private=False)
GRCM = ModeSpec(21, "ECMA-48", "GRCM - Graphic Rendition Combination Mode", private=False)
ZDM = ModeSpec(22, "ECMA-48", "ZDM - Zero Default Mode", private=False)


# --- DEC private modes, set with DECSET and reset with DECRST --- #

DECCKM = ModeSpec(1, "DEC", "DECCKM - Cursor Keys Mode", "cursor_application_mode")
DECANM = ModeSpec(
    2, "DEC", "DECANM - ANSI/VT52 Mode (xterm's fifteen VT52 controls and keys)", "ansi_mode", default=True,
    apply_fn=_decanm,
)  # fmt: skip
DECCOLM = ModeSpec(
    3, "DEC", "DECCOLM - Column Mode (80 or 132 columns)", apply_fn=_dec_deccolm, status_fn=_column_status
)
XTERM_DECCOLM = ModeSpec(
    3, "xterm", "DECCOLM - Column Mode, honoured only while mode 40 allows it", apply_fn=_xterm_deccolm,
    status_fn=_column_status,
)  # fmt: skip
TMUX_DECCOLM = ModeSpec(
    3, "tmux", "DECCOLM - Column Mode: clears and homes, but never resizes", apply_fn=_tmux_deccolm,
    status_fn=_tmux_column_status,
)  # fmt: skip
KITTY_DECCOLM = ModeSpec(
    3, "kitty", "DECCOLM - Column Mode: setting clears and homes, but never resizes", "column_mode",
    apply_fn=_kitty_deccolm,
)  # fmt: skip
DECSCLM = ModeSpec(
    4, "DEC", "DECSCLM - Scrolling Mode (the chrome animates; on_smooth_scroll)", "smooth_scroll",
    apply_fn=_smooth_2, tells=tell_smooth_scroll,
)  # fmt: skip
DECSCNM = ModeSpec(
    5, "DEC", "DECSCNM - Screen Mode (light or dark screen)", "reverse_screen", tells=tell_reverse_screen
)
DECOM = ModeSpec(
    6, "DEC", "DECOM - Origin Mode", "origin_mode",
    apply_fn=lambda device, on: device.board.cursor.move_to(0, 0),  # set or reset, the cursor goes home
)  # fmt: skip
DECAWM = ModeSpec(7, "DEC", "DECAWM - Auto Wrap Mode", "auto_wrap", default=True)
DECARM = ModeSpec(
    8, "DEC", "DECARM - Auto Repeat Mode (explicit repeat events; hardware timing deferred)", "auto_repeat",
    default=True,
)  # fmt: skip
# CRT settings the chrome carries out: the board keeps them and tells it (on_crt).
DECINLM = ModeSpec(9, "DEC", "DECINLM - Interlace Mode (VT100; the chrome carries it out)", "interlace", tells=tell_crt)
XTERM_MOUSE_X10 = _mouse_protocol(9, "X10 Mouse Tracking (presses only)", MouseProtocol.X10)
DECEDM = ModeSpec(10, "DEC", "DECEDM - Editing Mode")
RXVT_TOOLBAR = ModeSpec(10, "rxvt", "Show toolbar")
DECLTM = ModeSpec(11, "DEC", "DECLTM - Line Transmit Mode")
DECKANAM = ModeSpec(12, "DEC", "DECKANAM - Katakana Shift Mode")
XTERM_CURSOR_BLINK = ModeSpec(12, "xterm", "Blinking cursor", "cursor_blinking", tells=tell_cursor_blink)
DECSCFDM = ModeSpec(13, "DEC", "DECSCFDM - Space Compression/Field Delimiter Mode")
XTERM_START_BLINK = ModeSpec(13, "xterm", "Start blinking cursor (the cursorBlink resource)")
DECTEM = ModeSpec(14, "DEC", "DECTEM - Transmit Execution Mode")
XTERM_BLINK_XOR = ModeSpec(14, "xterm", "Enable XOR of blinking cursor control sequence and menu")
DECEKEM = ModeSpec(16, "DEC", "DECEKEM - Edit Key Execution Mode")
DECPFF = ModeSpec(18, "DEC", "DECPFF - Print Form Feed", **_register(_printer, "print_form_feed"))
DECPEX = ModeSpec(19, "DEC", "DECPEX - Printer Extent", **_register(_printer, "print_extent"))
OV1 = ModeSpec(20, "DEC", "OV1 - Overstrike")
BA1 = ModeSpec(21, "DEC", "BA1 - Local BASIC")
BA2 = ModeSpec(22, "DEC", "BA2 - Host BASIC")
PK1 = ModeSpec(23, "DEC", "PK1 - Programmable Keypad")
AH1 = ModeSpec(24, "DEC", "AH1 - Auto Hardcopy")
DECTCEM = ModeSpec(
    25, "DEC", "DECTCEM - Text Cursor Enable Mode", "cursor_visible", default=True, tells=tell_cursor_visibility
)
XTERM_SCROLLBAR = _chrome_resource(30, "rxvt", "Show scrollbar", "scrollbar", False)
DECRLM = ModeSpec(34, "DEC", "DECRLM - Cursor Right to Left Mode", "right_to_left", apply_fn=_right_to_left)
DECHEBM = ModeSpec(35, "DEC", "DECHEBM - Hebrew (Keyboard) Mode")
XTERM_FONT_SHIFTING = _chrome_resource(35, "rxvt", "Enable font-shifting functions", "font-shifting", True)
DECHEM = ModeSpec(36, "DEC", "DECHEM - Hebrew Encoding Mode")
DECTEK = ModeSpec(
    38,
    "DEC",
    "DECTEK - Tektronix 4010/4014 Mode",
    apply_fn=lambda device, on: device.board.tek.enter() if on else None,  # ESC ETX leaves, not reset
    status_fn=lambda device: 2,  # the VT grammar reads the request only once the 4014 has let go
)
XTERM_ALLOW_COLUMN = ModeSpec(40, "xterm", "Allow 80 ⇒ 132 mode", "allow_column_mode")
# xterm's curses workaround (the more(1) fix): xterm 407 keeps and reports it, and nothing reads it.
# GNU screen's and tmux's: reset, the cursor is very visible (terminfo's cvvis), set, normal (cnorm).
# Each sends cvvis to the terminal outside, whose xterm entry blinks the cursor; DECRQM knows it not.
CURSOR_VERY_VISIBLE = ModeSpec(
    34, "screen", "Cursor very visible (reset) or normal (set)", private=False,
    apply_fn=lambda device, on: device.set_cursor_blinking(not on), status_fn=lambda device: 0,
)  # fmt: skip
XTERM_MORE_FIX = ModeSpec(41, "xterm", "more(1) fix: a tab after a full line wraps first", "more_fix")
DECNRCM = ModeSpec(42, "DEC", "DECNRCM - National Replacement Character Set Mode", "national_charset_mode")
DECGEPM = ModeSpec(43, "VT340", "DECGEPM - Graphics Expanded Print Mode")
DECGPCM = ModeSpec(44, "VT340", "DECGPCM - Graphics Print Color Mode")
XTERM_MARGIN_BELL = ModeSpec(44, "xterm", "Turn on margin bell", "margin_bell", apply_fn=_margin_bell)
DECGPCS = ModeSpec(45, "VT340", "DECGPCS - Graphics Print Color Syntax")
XTERM_REVERSE_WRAP = ModeSpec(45, "xterm", "Reverse-wraparound mode", "reverse_wraparound")
DECGPBM = ModeSpec(46, "VT340", "DECGPBM - Graphics Print Background Mode")
XTERM_LOGGING = ModeSpec(46, "xterm", "Start logging")
DECGRPM = ModeSpec(47, "VT340", "DECGRPM - Graphics Rotated Print Mode")
XTERM_ALT_SCREEN_47 = ModeSpec(
    47, "xterm", "Use Alternate Screen Buffer", apply_fn=_alt_screen, status_fn=_alt_screen_status,
    tells=tell_mouse_capture,
)  # fmt: skip
DECTHAIM = ModeSpec(49, "DEC", "DECTHAIM - Thai Input Mode")
DECTHAICM = ModeSpec(50, "DEC", "DECTHAICM - Thai Cursor Mode")
DECBWRM = ModeSpec(51, "DEC", "DECBWRM - Black/White Reversal Mode")
DECOPM = ModeSpec(52, "DEC", "DECOPM - Origin Placement Mode")
DEC131TM = ModeSpec(53, "DEC", "DEC131TM - VT131 Transmit Mode")
DECBPM = ModeSpec(55, "DEC", "DECBPM - Bold Page Mode")
DECNAKB = ModeSpec(57, "DEC", "DECNAKB - Greek/N-A Keyboard Mapping Mode")
DECKKDM = ModeSpec(59, "DEC", "DECKKDM - Kanji/Katakana Display Mode")
DECHCCM = ModeSpec(60, "DEC", "DECHCCM - Horizontal Cursor Coupling Mode")
DECVCCM = ModeSpec(61, "DEC", "DECVCCM - Vertical Cursor Coupling Mode")
DECPCCM = ModeSpec(
    64, "DEC", "DECPCCM - Page Cursor Coupling Mode", "page_cursor_coupling", default=True, apply_fn=_page_coupling
)
DECBCMM = ModeSpec(65, "DEC", "DECBCMM - Business Color Matching Mode")
DECNKM = ModeSpec(66, "DEC", "DECNKM - Numeric Keypad Mode", "numeric_keypad", default=True, invert=True)
DECBKM = ModeSpec(67, "DEC", "DECBKM - Backarrow Key Mode", "backarrow_key_sends_bs")
DECKBUM = ModeSpec(68, "DEC", "DECKBUM - Keyboard Usage Mode")
DECLRMM = ModeSpec(
    69, "DEC", "DECLRMM - Left Right Margin Mode (the VT420's DECVSSM, Vertical Split Screen Mode)",
    "left_right_margin_mode", apply_fn=_declrmm,
)  # fmt: skip
DECFPM = ModeSpec(70, "DEC", "DECFPM - Force Plot Mode")
DECXRLM = ModeSpec(
    73, "DEC", "DECXRLM - Transmission Rate Limiting (held with the host line's settings and offered to its connection)",
    **_host_line_mode("rate_limited"),
)  # fmt: skip
DECSDM = ModeSpec(
    80, "DEC", "DECSDM - Sixel Display Mode (set: images at the top left, and no scrolling)", "sixel_display"
)
DECKPM = ModeSpec(
    81,
    "DEC",
    "DECKPM - Key Position Mode (set: keys send their positions, DECEKBD)",
    "key_position",
    apply_fn=lambda device, on: device.board.keyboard.end_position_report(),
)
WY_52_LINE = ModeSpec(83, "WY-370", "52 line")
WY_ENAT = ModeSpec(84, "WY-370", "Erasable/nonerasable WYENAT Off attribute select")
WY_REPLACEMENT_COLOR = ModeSpec(85, "WY-370", "Replacement character color")
DECTHAISCM = ModeSpec(90, "DEC", "DECTHAISCM - Thai Space Compensating Mode")
DECNCSM = ModeSpec(95, "DEC", "DECNCSM - No Clearing Screen on Column Change Mode", "no_clear_column_mode")
DECRLCM = ModeSpec(96, "DEC", "DECRLCM - Right to Left Copy Mode")
DECCRTSM = ModeSpec(
    97, "DEC", "DECCRTSM - CRT Save Mode (the blank timeout the chrome carries out)", apply_fn=_crt_saver,
    status_fn=_status_of(lambda device: bool(device.board.console.blank_timeout)), tells=tell_crt,
)  # fmt: skip
DECARSM = ModeSpec(98, "DEC", "DECARSM - Auto Resize Mode")
DECMCM = ModeSpec(
    99, "DEC", "DECMCM - Modem Control Mode (held with the host line's settings and offered to its connection)",
    **_host_line_mode("modem_control"),
)  # fmt: skip
DECAAM = ModeSpec(100, "DEC", "DECAAM - Auto Answerback Mode", "auto_answerback")
DECCANSM = ModeSpec(
    101, "DEC", "DECCANSM - Conceal Answerback Message Mode", apply_fn=_conceal_answerback,
    status_fn=_status_of(lambda device: device.board.console.answerback.concealed),
)  # fmt: skip
# The printer configuration holds this one; the printer's reset clears it on DECSTR too.
DECNULM = ModeSpec(
    102, "DEC", "DECNULM - Ignore Null Mode", apply_fn=_ignore_null,
    status_fn=_status_of(lambda device: device.board.printer.configuration.ignore_null),
)  # fmt: skip
DECHDPXM = ModeSpec(
    103, "DEC", "DECHDPXM - Half Duplex Mode (held with the host line's settings and offered to its connection)",
    **_host_line_mode("half_duplex"),
)  # fmt: skip
DECESKM = ModeSpec(104, "DEC", "DECESKM - Secondary Keyboard Language Mode")
DECOSCNM = ModeSpec(106, "DEC", "DECOSCNM - Overscan Mode (the chrome carries it out)", "overscan", tells=tell_crt)
# Keyboard indicators: 108/109 are keyboard state the host may drive; 110
# selects whether the LEDs show that state or DECLL-loaded host indications.
DECNUMLK = ModeSpec(108, "DEC", "DECNUMLK - NumLock Mode", "num_lock_mode", tells=tell_keyboard_indicators)
DECCAPSLK = ModeSpec(109, "DEC", "DECCAPSLK - Caps Lock Mode", "caps_lock_mode", tells=tell_keyboard_indicators)
DECKLHIM = ModeSpec(
    110, "DEC", "DECKLHIM - Keyboard LEDs Host Indicator Mode", "led_host_indicator_mode",
    tells=tell_keyboard_indicators,
)  # fmt: skip
DECFWM = ModeSpec(111, "DEC", "DECFWM - Framed Windows Mode")
DECRPL = ModeSpec(112, "DEC", "DECRPL - Review Previous Lines Mode")
DECHWUM = ModeSpec(113, "DEC", "DECHWUM - Host Wake-Up Mode")
DECATCUM = ModeSpec(114, "DEC", "DECATCUM - Alternate Text Color Underline Mode")
DECATCBM = ModeSpec(115, "DEC", "DECATCBM - Alternate Text Color Blink Mode")
DECBBSM = ModeSpec(116, "DEC", "DECBBSM - Bold and Blink Style Mode")
DECECM = ModeSpec(117, "DEC", "DECECM - Erase Color Mode")


# --- xterm and the emulators after it --- #

XTERM_MOUSE_NORMAL = _mouse_protocol(1000, "Send Mouse X & Y on button press", MouseProtocol.NORMAL)
XTERM_MOUSE_HILITE = ModeSpec(1001, "xterm", "Use Hilite Mouse Tracking")
XTERM_MOUSE_BUTTON = _mouse_protocol(1002, "Use Cell Motion Mouse Tracking", MouseProtocol.BUTTON)
XTERM_MOUSE_ANY = _mouse_protocol(1003, "Use All Motion Mouse Tracking", MouseProtocol.ANY)
XTERM_FOCUS = ModeSpec(1004, "xterm", "Send FocusIn/FocusOut events", "focus_reporting")
XTERM_MOUSE_UTF8 = _mouse_encoding(1005, "xterm", "Enable UTF-8 Mouse Mode", MouseEncoding.UTF8)
XTERM_MOUSE_SGR = _mouse_encoding(1006, "xterm", "Enable SGR Mouse Mode", MouseEncoding.SGR)
XTERM_ALTERNATE_SCROLL = ModeSpec(
    1007, "xterm", "Enable Alternate Scroll Mode", "alternate_scroll_mode", tells=tell_mouse_capture
)
XTERM_SCROLL_ON_OUTPUT = _chrome_resource(1010, "rxvt", "Scroll to bottom on tty output", "scroll-on-output", True)
XTERM_SCROLL_ON_KEY = _chrome_resource(1011, "rxvt", "Scroll to bottom on key press", "scroll-on-key", False)
XTERM_FAST_SCROLL = _chrome_resource(1014, "xterm", "Enable fastScroll resource", "fast-scroll", True)
URXVT_MOUSE = _mouse_encoding(1015, "urxvt", "Enable urxvt Mouse Mode", MouseEncoding.URXVT)


def _rxvt_encoding(device: ModeDevice, enabled: bool) -> None:
    """urxvt's three encodings are bits of their own; a report is SGR if 1006 is set, else 1015's,
    else 1005's (command.C, mouse_report)."""
    device.board.mouse.encoding = (
        MouseEncoding.SGR if device.rxvt_mouse_sgr
        else MouseEncoding.URXVT if device.rxvt_mouse_urxvt
        else MouseEncoding.UTF8 if device.rxvt_mouse_utf8
        else MouseEncoding.LEGACY
    )  # fmt: skip


RXVT_MOUSE_UTF8 = ModeSpec(
    1005, "urxvt", "UTF-8 mouse coordinates, unless 1006 or 1015", "rxvt_mouse_utf8", apply_fn=_rxvt_encoding
)
RXVT_MOUSE_URXVT = ModeSpec(
    1015, "urxvt", "urxvt mouse reports, unless 1006", "rxvt_mouse_urxvt", apply_fn=_rxvt_encoding
)
RXVT_MOUSE_SGR = ModeSpec(
    1006, "urxvt", "SGR mouse reports, whatever 1005 and 1015", "rxvt_mouse_sgr", apply_fn=_rxvt_encoding
)
XTERM_MOUSE_SGR_PIXELS = _mouse_encoding(1016, "xterm", "Enable SGR Mouse PixelMode", MouseEncoding.SGR_PIXELS)
XTERM_UTF8 = ModeSpec(1020, "xterm", "The utf8 resource (read-only)")
RXVT_BOLD_INTENSE = ModeSpec(1021, "rxvt", "Bold/italic implies high intensity")
XTERM_CJK_WIDTH = ModeSpec(1021, "xterm", "The cjkWidth resource (read-only)")
XTERM_EMOJI_WIDTH = ModeSpec(1022, "xterm", "The emojiWidth resource (read-only)")
XTERM_PRIVATE_WIDTH = ModeSpec(1023, "xterm", "The privateWidth resource (read-only)")
XTERM_EIGHT_BIT_INPUT = ModeSpec(1034, "xterm", 'Interpret "meta" key', "eight_bit_input")
XTERM_SPECIAL_MODIFIERS = ModeSpec(
    1035, "xterm", "Enable special modifiers for Alt and NumLock keys", "special_modifiers", default=True
)
XTERM_META_ESCAPE = ModeSpec(1036, "xterm", "Send ESC when Meta modifies a key", "meta_sends_escape")
# A keyboard setting in xterm, not terminal state: RIS and DECSTR keep it.
XTERM_DELETE = ModeSpec(
    1037, "xterm", "Send DEL from the editing-keypad Delete key", apply_fn=_set_delete_mode,
    status_fn=_status_of(lambda d: d.board.keyboard.delete_sends_del), save_fn=_save_delete,
    restore_fn=_restore_delete,
)  # fmt: skip
XTERM_ALT_ESCAPE = ModeSpec(1039, "xterm", "Send ESC when Alt modifies a key", "alt_sends_escape")
# VTE's 1036 is xterm's name and Alt's escape (vte.cc: XTERM_META_SENDS_ESCAPE and VTE_ALT_MASK).
VTE_ALT_ESCAPE = ModeSpec(1036, "VTE", "Send ESC when Alt modifies a key (xterm's Meta)", "alt_sends_escape")
XTERM_KEEP_SELECTION = _chrome_resource(1040, "xterm", "Keep selection even if not highlighted", "keep-selection", True)
XTERM_SELECT_TO_CLIPBOARD = _chrome_resource(1041, "xterm", "Use the CLIPBOARD selection", "select-to-clipboard", False)
XTERM_BELL_URGENT = ModeSpec(
    1042, "xterm", "Enable Urgency window manager hint when Control-G is received", "bell_urgent"
)
XTERM_BELL_RAISE = ModeSpec(1043, "xterm", "Enable raising of the window when Control-G is received", "bell_raise")
XTERM_KEEP_CLIPBOARD = _chrome_resource(
    1044, "xterm", "Reuse the most recent data copied to CLIPBOARD", "keep-clipboard", False
)
XTERM_EXTENDED_REVERSE_WRAP = ModeSpec(
    1045, "xterm", "Extended Reverse-wraparound mode (XTREVWRAP2)", "extended_reverse_wraparound"
)
XTERM_ALLOW_ALT_SCREEN = ModeSpec(
    1046, "xterm", "Enable switching to/from Alternate Screen Buffer", "allow_alt_screen", default=True,
    apply_fn=_allow_alt_screen, tells=tell_mouse_capture,
)  # fmt: skip
XTERM_ALT_SCREEN_1047 = ModeSpec(
    1047, "xterm", "Use Alternate Screen Buffer", apply_fn=_alt_screen_cleared_on_leaving,
    status_fn=_alt_screen_status,
    tells=tell_mouse_capture,
)  # fmt: skip
XTERM_SAVE_CURSOR_1048 = ModeSpec(
    1048, "xterm", "Save cursor as in DECSC", apply_fn=_save_restore_cursor, save_fn=_save_cursor_mode,
    restore_fn=_restore_cursor_mode,
)  # fmt: skip
XTERM_ALT_SCREEN_1049 = ModeSpec(
    1049, "xterm", "Save cursor as in DECSC and use alternate screen buffer", apply_fn=_alt_screen_and_cursor,
    status_fn=_alt_screen_status, tells=tell_mouse_capture,
)  # fmt: skip


def _linux_alt_screen(device: ModeDevice, enabled: bool) -> None:
    """vt.c, enter_alt_screen: as xterm's 1049, but the screen is cleared by CSI 3 J, which empties
    the scrollback too."""
    entering = enabled and not device.board.blitter.in_alt_screen
    _alt_screen_and_cursor(device, enabled)
    if entering:
        device.board.blitter.clear_screen(ERASE_SAVED_LINES)


LINUX_CRM = ModeSpec(
    3, "Linux", "Display controls: C0 controls shown as characters, bytes read without UTF-8",
    private=False,
    apply_fn=lambda device, shown: device.board.charset.show_controls(shown),
    status_fn=lambda device: 1 if device.board.charset.controls_shown else 2,
)  # fmt: skip
LINUX_ALT_SCREEN = ModeSpec(
    1049, "Linux", "Save the cursor and use the alternate screen, emptying the scrollback",
    apply_fn=_linux_alt_screen, status_fn=_alt_screen_status, tells=tell_mouse_capture,
)  # fmt: skip
XTERM_TERMCAP_KEYS = _keyboard_style(1050, "Set terminfo/termcap function-key mode", KeyboardStyle.TERMCAP)
XTERM_SUN_KEYS = _keyboard_style(1051, "Set Sun function-key mode", KeyboardStyle.SUN)
XTERM_HP_KEYS = _keyboard_style(1052, "Set HP function-key mode", KeyboardStyle.HP)
XTERM_SCO_KEYS = _keyboard_style(1053, "Set SCO function-key mode", KeyboardStyle.SCO)
XTERM_LEGACY_KEYS = _keyboard_style(1060, "Set legacy keyboard emulation, i.e, X11R6", KeyboardStyle.LEGACY)
XTERM_VT220_KEYS = _keyboard_style(1061, "Set VT220 keyboard emulation", KeyboardStyle.VT220)
XTERM_PRIVATE_COLOR_REGISTERS = ModeSpec(
    1070, "xterm", "Use private color registers for each graphic", "private_color_registers"
)
VTE_ARROW_SWAP = ModeSpec(1243, "VTE", "Arrow keys swapping (BiDi)")
ITERM_KEY_UP = ModeSpec(1337, "iTerm2", "Report Key Up")
XTERM_READLINE_BUTTON_1 = ModeSpec(2001, "xterm", "Enable readline mouse button-1")
XTERM_READLINE_BUTTON_2 = ModeSpec(2002, "xterm", "Enable readline mouse button-2")
XTERM_READLINE_BUTTON_3 = ModeSpec(2003, "xterm", "Enable readline mouse button-3")
XTERM_BRACKETED_PASTE = ModeSpec(2004, "xterm", "Set bracketed paste mode", "bracketed_paste")
XTERM_READLINE_QUOTING = ModeSpec(
    2005, "xterm", "Enable readline character-quoting (the xterm model's pastes)", "readline_quoting"
)
XTERM_READLINE_NEWLINE = ModeSpec(
    2006, "xterm", "Enable readline newline pasting (the xterm model's pastes)", "readline_newline"
)
SYNC_OUTPUT = ModeSpec(
    2026, "Contour", "Synchronized Output (the chrome holds its repaint)", "synchronized_output",
    tells=tell_sync_output,
)  # fmt: skip
MINTTY_REWRAP_2027 = ModeSpec(2027, "mintty", "Rewrap on resize (deprecated)")
GRAPHEME_CLUSTERING = ModeSpec(
    2027, "Contour", "Grapheme cluster processing (stdio destination-gated)", "grapheme_clustering",
    apply_fn=_grapheme_clustering, tells=tell_grapheme_clustering,
)  # fmt: skip
TEXT_REFLOW = ModeSpec(
    2028, "Contour", "Text reflow (bittty, on by default; gnome and kitty always reflow)", "text_reflow"
)
CONTOUR_PASSIVE_MOUSE = ModeSpec(2029, "Contour", "Passive Mouse Tracking")
CONTOUR_SELECTION_REPORT = ModeSpec(2030, "Contour", "Report grid cell selection")
CONTOUR_PALETTE_UPDATES = ModeSpec(2031, "Contour", "Color palette updates", "palette_updates")
INBAND_RESIZE = ModeSpec(
    2048, "@rockorager", "In-Band Window Resize Notifications", "inband_resize", apply_fn=_inband_resize
)
VTE_BOX_MIRROR = ModeSpec(2500, "VTE", "Mirror box drawing characters")
VTE_BIDI_AUTODETECT = ModeSpec(2501, "VTE", "BiDi autodetection")
MINTTY_AMBIGUOUS_REPORT = ModeSpec(7700, "mintty", "Ambiguous width reporting")
MINTTY_SCROLL_MARKERS = ModeSpec(7711, "mintty", "Scroll markers (prompt start)")
MINTTY_REWRAP = ModeSpec(7723, "mintty", "Rewrap on resize")
MINTTY_APPLICATION_ESCAPE = ModeSpec(
    7727, "mintty", "Application escape key mode (bittty profile)", "application_escape"
)
MINTTY_ESCAPE_FS = ModeSpec(
    7728, "mintty", "Send ^\\ instead of the standard ^[ for the ESC key (bittty profile)", "escape_sends_fs"
)
MINTTY_GRAPHICS_POSITION = ModeSpec(7730, "mintty", "Graphics position")
MINTTY_ALT_WHEEL = ModeSpec(7765, "mintty", "Alt-modified mousewheel mode")
MINTTY_SCROLLBAR = ModeSpec(7766, "mintty", "Show/hide scrollbar")
MINTTY_FONT_REPORT = ModeSpec(7767, "mintty", "Font change reporting")
MINTTY_SIXEL_POSITION = ModeSpec(7780, "mintty", "Graphics position")
MINTTY_SHORTCUTS = ModeSpec(7783, "mintty", "Shortcut key mode")
MINTTY_WHEEL_REPORT = ModeSpec(7786, "mintty", "Mousewheel reporting")
MINTTY_APPLICATION_WHEEL = ModeSpec(7787, "mintty", "Application mousewheel mode")
MINTTY_BIDI_LINE = ModeSpec(7796, "mintty", "BiDi on current line")
TERATERM_TTCTH = ModeSpec(8200, "Tera Term", "TTCTH")
SIXEL_SCROLL_RIGHT = ModeSpec(
    8452, "xterm/RLogin", "Sixel scrolling leaves cursor to right of graphic", "sixel_scrolls_right"
)
DRCS_MAPPING = ModeSpec(8800, "DRCSTerm", "enable/disable character mapping service")
AMBIGUOUS_WIDTH = ModeSpec(
    8840, "Tanasinn", "Treat ambiguous width characters as double-width", apply_fn=_ambiguous_width,
    status_fn=_status_of(_ambiguous_width_double), tells=tell_ambiguous_width,
)  # fmt: skip
CONPTY_WIN32_INPUT = ModeSpec(9001, "conpty", "win32-input-mode")
KITTY_CTRL_C = ModeSpec(19997, "Kitty", "Handle Ctrl-C/Ctrl-Z mode")
MINTTY_BIDI = ModeSpec(77096, "mintty", "BiDi")
FOOT_IME = ModeSpec(737769, "foot", "Input Method Editor (IME) mode")


# Every mode above, in the order defined: naming each once is the point.
MODES: tuple[ModeSpec, ...] = tuple(value for value in tuple(vars().values()) if isinstance(value, ModeSpec))

# Everything the chrome can be told, in the order a full reconcile tells it.
TELLS: tuple[Tell, ...] = tuple(dict.fromkeys(spec.tells for spec in MODES if spec.tells is not None))


def resolve_mode_specs(specs: Iterable[ModeSpec]) -> dict[tuple[bool, int], ModeSpec]:
    """Number a repertoire: each mode by its (private, number), which only one of them may claim."""
    resolved: dict[tuple[bool, int], ModeSpec] = {}
    for spec in specs:
        previous = resolved.setdefault(spec.key, spec)
        if previous is not spec:
            raise ValueError(f"mode {spec.key} is claimed by both {previous.description!r} and {spec.description!r}")
    return resolved


# Modes whose setting is an action — entering VT52, clearing the screen, switching screens,
# saving the cursor — rather than a state that setting re-establishes.
_ACTION_MODES = frozenset({(True, 2), (True, 3), (True, 47), (True, 1047), (True, 1048), (True, 1049)})


class ModeDevice(Device):
    """Owns terminal mode state and applies mode operations via the model's repertoire."""

    def __init__(self, board: Board) -> None:
        self.board = board
        model = board.model
        self._modes = resolve_mode_specs(model.settable_modes)
        self._runtime_mode_status = {spec.key: status for spec, status in model.modes.fixed.items()}
        self._below_level: frozenset[tuple[bool, int | None]] = frozenset()  # modes DECSCL's level takes away
        self.select_level(board.conformance_level)
        # None marks an action-mode whose save/restore hooks own the snapshot.
        self._saved_private_modes: dict[int, bool | None] = {}
        self._batch_depth = 0
        self._pending: set[Tell | None] = set()
        self._set_defaults()
        board.blitter.set_grapheme_clustering(self.grapheme_clustering)
        # Edge-trigger cache: the event each tell last sent (absent = never sent).
        # The chrome starts knowing two of them: its resources at their defaults, and
        # its keyboard LEDs all off, so a DECLL write that leaves them dark emits nothing.
        self._last: dict[Tell, PresentEvent] = {
            tell_chrome_resources: tell_chrome_resources(self),
            tell_keyboard_indicators: KeyboardIndicatorChanged(False, False, False),
        }
        self.handlers = {
            "SM": self.apply_mode_operation,
            "RM": self.apply_mode_operation,
            "DECSET": self.apply_mode_operation,
            "DECRST": self.apply_mode_operation,
            "XTSAVE": self.save_private_mode_operation,
            "XTRESTORE": self.restore_private_mode_operation,
            "DECKPAM": self.enter_application_keypad,
            "DECKPNM": self.enter_numeric_keypad,
        }

    def _set_defaults(self) -> None:
        """Restore every mode register to its power-on value, and the non-mode keypad register."""
        model = self.board.model
        power_on = model.modes.power_on
        # Where two specs drive one register (xterm's 1039 and VTE's 1036), the model's own goes last.
        own = [spec for spec in MODES if spec in power_on or spec in model.settable_modes]
        for spec in (*MODES, *own):
            if spec.attr is not None:
                setattr(self, spec.attr, spec.default or spec in power_on)

        # DECKPAM/DECKPNM are escape controls, not SM/RM modes.
        self.application_keypad = False
        self.fast_scroll = False  # DECSSCLS's Smooth 4, twice the model's smooth speed

    def select_level(self, level: int) -> None:
        """Below a mode's DECSCL level the host can't change it and DECRQM doesn't know it."""
        levels = self.board.model.levels
        if levels is not None:
            self._below_level = frozenset(spec.key for spec, needs in levels.modes.items() if needs > level)

    def reset(self, hard: bool = True, *, reconcile: bool = True) -> None:
        """Reset modes. hard restores every flag (RIS); soft is the DECSTR subset."""
        if hard:
            columns = self._modes.get((True, 3))
            if columns is not None and columns.status(self) == 1:
                columns.apply(self, False)  # back to 80 columns (xterm 407, while mode 40 allows it)
            self._saved_private_modes.clear()
            self._set_defaults()
            fixed_grapheme = self._runtime_mode_status.get((True, 2027))
            self.grapheme_clustering = self.grapheme_clustering or fixed_grapheme == 3
            self.board.blitter.set_grapheme_clustering(self.grapheme_clustering)
        else:
            # DECSTR soft reset — the widely-agreed subset (SGR is reset by the style device).
            self.insert_mode = False
            self.origin_mode = False
            self.left_right_margin_mode = False  # DEC STD 070
            self.cursor_visible = True
            self.keyboard_locked = False
            self.key_position = False  # character codes (VT510 table 5-9)
        if reconcile:
            self.reconcile_all()

    # --- dispatch --- #

    def apply_mode_operation(self, operation: Operation) -> None:
        params, set_mode, private = operation.args
        modes = self.set_private_modes if private else self.set_ansi_modes
        modes(params, set_mode)

    def save_private_mode_operation(self, operation: Operation) -> None:
        self.save_private_modes(operation.args[0])

    def restore_private_mode_operation(self, operation: Operation) -> None:
        self.restore_private_modes(operation.args[0])

    def enter_application_keypad(self, operation: Operation) -> None:
        self.application_keypad = True
        self.numeric_keypad = False

    def enter_numeric_keypad(self, operation: Operation) -> None:
        self.application_keypad = False
        self.numeric_keypad = True

    # --- applying modes --- #

    def _apply(self, private: bool, param: int | None, value: bool) -> Tell | None:
        """Apply one mode the host may change, returning what the chrome should be told."""
        mode = self._modes.get((private, param))
        if mode is None or mode.key in self._below_level or self._runtime_mode_status.get(mode.key) in (0, 3, 4):
            return None
        mode.apply(self, value)
        return mode.tells

    def _apply_values(self, private: bool, values: Iterable[tuple[int | None, bool]]) -> None:
        self._batch_depth += 1
        try:
            for param, value in values:
                self._pending.add(self._apply(private, param, value))
        finally:
            self._batch_depth -= 1
        if self._batch_depth == 0 and self._pending:
            pending = tuple(self._pending)
            self._pending.clear()
            self.reconcile(*pending)

    def _apply_many(self, private: bool, params: tuple[int | None, ...], value: bool) -> None:
        self._apply_values(private, ((param, value) for param in params))

    def reconcile(self, *tells: Tell | None, force: bool = False) -> None:
        """Tell the chrome what changed (on an edge, unless forced), batching during mode lists."""
        if self._batch_depth:
            self._pending.update(tells)
            return
        for tell in TELLS:
            if tell in tells:
                self._tell(tell, force=force)

    def reconcile_all(self, *, force: bool = False) -> None:
        """Tell the chrome everything the modes drive."""
        self.reconcile(*TELLS, force=force)

    def _tell(self, tell: Tell, *, force: bool = False) -> None:
        event = tell(self)
        if event is None or (not force and self._last.get(tell) == event):
            return
        self._last[tell] = event
        self.board.present(event)

    def chrome_resources(self) -> frozenset[str]:
        """The chrome resources this terminal has that are enabled."""
        return frozenset(
            spec.attr.removeprefix("chrome_").replace("_", "-")
            for spec in self._modes.values()
            if spec.tells is tell_chrome_resources and getattr(self, spec.attr)
        )

    def set_cursor_blinking(self, enabled: bool) -> None:
        """Set cursor blink state and notify the attached terminal on an edge."""
        self.cursor_blinking = enabled
        self.reconcile(tell_cursor_blink)

    def set_grapheme_capability(self, capability: str) -> None:
        """Apply the destination's mode-2027 policy without changing the model repertoire."""
        key = (True, 2027)
        mode = self._modes.get(key)
        if mode is None:
            return

        status = MODE_STATES.index(capability)
        if status in (0, 3, 4):
            self._runtime_mode_status[key] = status
        else:
            self._runtime_mode_status.pop(key, None)

        if status in (0, 4):
            mode.apply(self, False)
        elif status == 3:
            mode.apply(self, True)

        # A newly attached/reprobed destination must receive the current state
        # even when the logical mode itself did not change.
        self.reconcile(tell_grapheme_clustering, force=True)

    def set_ansi_modes(self, params: tuple[int | None, ...], set_mode: bool) -> None:
        self._apply_many(False, params, set_mode)

    def set_private_modes(self, params: tuple[int | None, ...], set_mode: bool) -> None:
        self._apply_many(True, params, set_mode)

    def save_private_modes(self, params: tuple[int | None, ...]) -> None:
        """XTSAVE — cache the current value of each recognised private mode."""
        for param in params:
            if not isinstance(param, int):
                continue
            entry = self._modes.get((True, param))
            if entry is None or entry.key in self._below_level or self._runtime_mode_status.get(entry.key) == 0:
                continue
            if entry.save_fn is not None:
                entry.save_fn(self)
                self._saved_private_modes[param] = None
                continue
            status = self.mode_status(True, param)
            if status in (1, 2, 3, 4):
                self._saved_private_modes[param] = status in (1, 3)

    def restore_private_modes(self, params: tuple[int | None, ...]) -> None:
        """XTRESTORE — restore only listed modes that have a cached value."""
        saved = self._saved_private_modes

        def saved_values() -> Iterable[tuple[int, bool]]:
            for param in params:
                if not isinstance(param, int) or param not in saved:
                    continue
                value = saved[param]
                if value is None:
                    self._modes[(True, param)].restore_fn(self)
                else:
                    yield param, value

        self._apply_values(True, saved_values())

    def set_mode(self, mode: int, value: bool = True, private: bool = False) -> None:
        """Set a single terminal mode."""
        self._apply_many(private, (mode,), value)

    def recognizes(self, private: bool, mode: int) -> bool:
        """Whether this model has a mode at its DECSCL level."""
        return (private, mode) in self._modes and (private, mode) not in self._below_level

    def has(self, spec: ModeSpec) -> bool:
        """Whether this model's host may set and reset this mode (and not another of its number)."""
        return self._modes.get(spec.key) is spec

    def clear_mode(self, mode: int, private: bool = False) -> None:
        """Clear a single terminal mode."""
        self._apply_many(private, (mode,), False)

    # --- DECRQM status --- #

    def restorable_states(self) -> list[tuple[bool, int, bool]]:
        """(private, number, set) for each mode whose state setting or resetting it restores."""
        states = []
        for private, number in self._modes:
            status = self.mode_status(private, number)
            if status in (1, 2) and (private, number) not in _ACTION_MODES:
                states.append((private, number, status == 1))
        return states

    def mode_status(self, private: bool, mode: int) -> int:
        """DECRQM status: 0 not recognised, 1 set, 2 reset, 3 permanently set, 4 permanently reset."""
        key = (private, mode)
        if key in self._below_level:
            return 0
        if key in self._runtime_mode_status:
            return self._runtime_mode_status[key]
        entry = self._modes.get(key)
        return entry.status(self) if entry is not None else 0
