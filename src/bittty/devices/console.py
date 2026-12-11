"""The console: the registers of the box the terminal lives in.

Window state (XTWINOPS), the linux console's setterm registers, the bells, the
answerback message, and the desktop settings a child sets by OSC (clipboard,
working directory, pointer shape, font). A terminal (chrome) actuates them: from
the present events, or for the screen saver and cursor timings, by reading them
off the display port when it arms its timers.
"""

from __future__ import annotations

import base64
import re
from typing import TYPE_CHECKING

from .. import constants
from ..connections.serial_line import FlowControl, FlowThreshold
from ..options import (
    URXVT_CONTROLS,
    DEC_ANSWERBACK,
    DEC_SCREEN_LINES,
    DEC_SCROLL_SPEED,
    DEC_CLOCK,
    FOOT_WINDOW,
    KITTY_POINTER_SHAPES,
    KONSOLE_CURSOR,
    LINUX_SETTERM,
    SYNC_UPDATE_DCS,
    SCREEN_CONTROLS,
    VTE_TERMPROPS,
    XTERM_EXTRAS,
)
from ..operations import Operation, atoi, param
from ..present import (
    AppIdChanged,
    Bell,
    ClipboardChanged,
    ConsoleRequest,
    CwdChanged,
    FontChanged,
    PointerShapeChanged,
    ScrollbackCleared,
    TimeOfDayLoaded,
    ViewScrollRequest,
    WindowRequest,
    WindowStateChanged,
    XPropertyChanged,
)
from .base import Device
from .modes import tell_crt, tell_keyboard_indicators, tell_smooth_scroll

if TYPE_CHECKING:
    from .board import Board

# The linux console's power-on tone and cursor blink (vt.c).
_BELL_HZ, _BELL_MS = 750, 125

# kitty's pointer shapes (screen.c, change_pointer_shape): the CSS names, and the X cursor names
# it takes for them. A query answers 1 only for a CSS name.
_CSS_POINTERS = (
    "default text pointer help wait progress crosshair cell vertical-text move e-resize ne-resize nw-resize"
    " n-resize se-resize sw-resize s-resize w-resize ew-resize ns-resize nesw-resize nwse-resize zoom-in"
    " zoom-out alias copy not-allowed no-drop grab grabbing"
).split()
_POINTERS = {name: name for name in _CSS_POINTERS} | {
    **dict.fromkeys(("left_ptr", "arrow"), "default"),
    **dict.fromkeys(("xterm", "ibeam", "beam"), "text"),
    **dict.fromkeys(("pointing_hand", "hand2", "hand"), "pointer"),
    **dict.fromkeys(("question_arrow", "whats_this"), "help"),
    **dict.fromkeys(("clock", "watch"), "wait"),
    **dict.fromkeys(("half-busy", "left_ptr_watch"), "progress"),
    "tcross": "crosshair",
    **dict.fromkeys(("plus", "cross"), "cell"),
    **dict.fromkeys(("fleur", "pointer-move"), "move"),
    "right_side": "e-resize",
    "top_right_corner": "ne-resize",
    "top_left_corner": "nw-resize",
    "top_side": "n-resize",
    "bottom_right_corner": "se-resize",
    "bottom_left_corner": "sw-resize",
    "bottom_side": "s-resize",
    "left_side": "w-resize",
    **dict.fromkeys(("sb_h_double_arrow", "split_h"), "ew-resize"),
    **dict.fromkeys(("sb_v_double_arrow", "split_v"), "ns-resize"),
    **dict.fromkeys(("size_bdiag", "size-bdiag"), "nesw-resize"),
    **dict.fromkeys(("size_fdiag", "size-fdiag"), "nwse-resize"),
    "zoom_in": "zoom-in",
    "zoom_out": "zoom-out",
    "dnd-link": "alias",
    "dnd-copy": "copy",
    **dict.fromkeys(("forbidden", "crossed_circle"), "not-allowed"),
    "dnd-no-drop": "no-drop",
    **dict.fromkeys(("openhand", "hand1"), "grab"),
    **dict.fromkeys(("closedhand", "dnd-none"), "grabbing"),
}
# What kitty's query answers for its special names: its default options, the I-beam and the arrow.
_POINTER_SETTINGS = {"__default__": "text", "__grabbed__": "default"}
_POINTER_STACK = 16  # kitty keeps 16 shapes for each screen, dropping the oldest

_URXVT_FONTS = ("normal", "bold", "italic", "bold italic")  # OSC 710 to 713


def _codeset(locale: str) -> str:
    """The codec a locale's characters are read in, as glibc's setlocale and nl_langinfo(CODESET)
    give it urxvt, every locale taken to be installed: the codeset its name gives after the dot, or C's
    (ASCII) for one it cannot be or that names none. An empty name is the locale it started in, UTF-8."""
    if not locale:
        return "utf-8"
    codeset = locale.partition(".")[2].partition("@")[0]
    try:
        b"a".decode(codeset or "ascii", "ignore")  # LookupError too for a codec that is not a text encoding
    except LookupError:
        return "ascii"
    return codeset or "ascii"


# Konsole's OSC 50 cursor shapes (Enum::CursorShapeEnum): block, I-beam, underline; as DECSCUSR's blinking style.
_KONSOLE_CURSORS = {"0": 1, "1": 5, "2": 3}


_SOFTWARE = (FlowControl.XON_XOFF, FlowControl.BOTH)  # flow control by XON and XOFF


class ConsoleDevice(Device):
    """Keeps the window, bell, answerback and desktop registers, and answers for them."""

    def __init__(self, board: Board, margin_bell_columns: int = 10) -> None:
        if margin_bell_columns < 0:
            raise ValueError("margin_bell_columns must be non-negative")
        self.board = board
        # OSC desktop settings; terminals sync these.
        self.clipboard: dict[str, str] = {}  # OSC 52 selections
        self.cwd: str = ""  # OSC 7 reported working directory
        self.pointer_shape: str = ""  # OSC 22 mouse-pointer shape
        self._pointers: tuple[list[str], list[str]] = ([], [])  # kitty: a stack of shapes for each screen
        self.font: str = ""  # OSC 50 font selection
        self.app_id: str | None = None  # foot's OSC 176; None is the chrome's own
        # XTWINOPS window state; a windowing terminal actuates these.
        self.window_iconified: bool = False
        self.window_maximized: str = ""  # "", or "both", "vertically" or "horizontally"
        self.window_fullscreen: bool = False
        self.window_position: tuple[int, int] = (0, 0)
        # linux console setterm hardware registers; a chrome with a display and speaker actuates these.
        self.blank_timeout: int = board.model.blank_timeout  # minutes without a key before the screen blanks; 0 never
        self.vesa_powerdown: int = 0  # minutes more before the monitor powers down; 0 never
        self.bell_hz: int = _BELL_HZ
        self.bell_ms: int = _BELL_MS
        self.warning_bell_volume: int = 8  # DECSWBV (0-8)
        self.margin_bell_volume: int = 0  # DECSMBV (0-8)
        self.margin_bell_columns = margin_bell_columns
        self._margin_bell_latch: tuple[int, int] | None = None
        self._answerback: str = board.model.answerback
        self._saved_answerback = self._answerback  # Set-Up's, which RIS recalls
        self._answerback_concealed = False
        self._held: bytearray | None = None  # Hold Screen: the host's data waiting in the input buffer
        self._xoff_sent = False
        self.handlers = {
            "C0_BEL": lambda op: self.bell(),
            "C0_ENQ": lambda op: self.send_answerback(),
            "OSC_CLIPBOARD": self.handle_clipboard,
            "OSC_POINTER_SHAPE": self.handle_pointer_shape,
            "OSC_FONT": self.handle_font,
        }
        if VTE_TERMPROPS not in board.model.provides:  # VTE's is a termprop
            self.handlers["OSC_CWD"] = lambda op: self.set_cwd(op.args[0])
        if board.model.window_ops:
            self.handlers["XTWINOPS"] = self.handle_window_op
        if KITTY_POINTER_SHAPES in board.model.provides:
            self.handlers["OSC_POINTER_SHAPE"] = self.kitty_pointer_shape
        if KONSOLE_CURSOR in board.model.provides:
            self.handlers["OSC_FONT"] = self.konsole_profile
        if URXVT_CONTROLS in board.model.provides:  # OSC 50 is its 710
            self.handlers["OSC_FONT"] = lambda op: self.urxvt_font(Operation("URXVT_FONT", (50, *op.args), op.raw))
            self.handlers["URXVT_FONT"] = self.urxvt_font
            self.handlers["URXVT_VIEW"] = self.urxvt_view
            self.handlers["URXVT_LOCALE"] = self.urxvt_locale
            self.handlers["URXVT_CELL_INFO"] = self.urxvt_cell_info
        self.volumes = board.model.bell_volumes
        if self.volumes:
            self.handlers["DECSWBV"] = lambda op: self.set_bell_volume("warning_bell_volume", op.args[0])
            self.handlers["DECSMBV"] = lambda op: self.set_bell_volume("margin_bell_volume", op.args[0])
        if XTERM_EXTRAS in board.model.provides:
            self.handlers["OSC_X_PROPERTY"] = self.set_x_property
        if LINUX_SETTERM in board.model.provides:
            self.handlers["LINUX_SETTERM"] = self.handle_setterm
        if DEC_SCREEN_LINES in board.model.provides:
            self.handlers["DECSNLS"] = self.set_screen_lines
        if DEC_SCROLL_SPEED in board.model.provides:
            self.handlers["DECSSCLS"] = self.set_scroll_speed
        if DEC_CLOCK in board.model.provides:
            self.handlers["DECLTOD"] = self.load_time_of_day
        if DEC_ANSWERBACK in board.model.provides:
            self.handlers["DECLANS"] = self.load_answerback
        if FOOT_WINDOW in board.model.provides:
            self.handlers["OSC_APP_ID"] = self.set_app_id
            self.handlers["OSC_FLASH"] = lambda op: board.present(WindowRequest("flash"))
        if SCREEN_CONTROLS in board.model.provides:
            self.handlers["VISUAL_BELL"] = lambda op: board.present(WindowRequest("flash"))
            self.handlers["CURSOR_97801"] = self.cursor_97801
        if SYNC_UPDATE_DCS in board.model.provides:  # a mode, but the mode device cannot see the options
            self.handlers["SYNC_UPDATE_DCS"] = lambda op: board.modes.set_mode(2026, op.args[0], private=True)

    def cursor_97801(self, operation: Operation) -> None:
        """screen's CSI 6 p and 7 p, from a Siemens 97801: the cursor off and on, as DECTCEM turns it."""
        if operation.args[0] in (6, 7):
            self.board.modes.set_mode(25, operation.args[0] == 7, private=True)

    # --- bells --- #

    def bell(self) -> None:
        """Ring the warning bell (BEL), at DECSWBV's volume."""
        self._ring(self.volumes.warning[self.warning_bell_volume] if self.volumes else "high")

    def set_bell_volume(self, register: str, volume: int) -> None:
        """DECSWBV / DECSMBV — a volume of 0-8; anything else is ignored."""
        if 0 <= volume <= 8:
            setattr(self, register, volume)

    def _ring(self, volume: str) -> None:
        """Push the bell to the terminal (chrome) in the console's tone, and ask for the window."""
        modes = self.board.modes
        self.board.present(Bell(self.bell_hz, self.bell_ms, volume))
        if modes.bell_urgent:
            self.request_window("urgent")
        if modes.bell_raise:
            self.request_window("raise")

    def request_window(self, kind: str) -> None:
        """Present one window-manager action request; delivered, never stored."""
        self.board.present(WindowRequest(kind))

    def reset_margin_bell(self) -> None:
        """Re-arm the xterm margin bell after its mode changes."""
        self._margin_bell_latch = None

    def check_margin_bell(self) -> None:
        """Ring once when a printable keystroke occurs in the right-margin zone."""
        if not self.board.modes.margin_bell or self.margin_bell_columns == 0:
            self._margin_bell_latch = None
            return
        cursor = self.board.cursor
        blitter = self.board.blitter
        inside_margins = (
            blitter.scroll_top <= cursor.y <= blitter.scroll_bottom
            and blitter.left_margin <= cursor.display_x <= blitter.right_margin
        )
        right = blitter.right_margin if inside_margins else self.board.width - 1
        in_zone = cursor.display_x >= max(0, right + 1 - self.margin_bell_columns)
        latch = (cursor.y, right)
        if not in_zone:
            self._margin_bell_latch = None
        elif self._margin_bell_latch != latch:
            self._margin_bell_latch = latch
            self._ring(self.volumes.margin[self.margin_bell_volume] if self.volumes else "high")

    # --- answerback --- #

    @property
    def answerback(self) -> str | None:
        """Configured answerback, or None while DECCANSM conceals it."""
        return None if self._answerback_concealed else self._answerback

    @answerback.setter
    def answerback(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError("answerback must be a string")
        self._answerback = self._saved_answerback = value
        self._answerback_concealed = False

    def load_answerback(self, operation: Operation) -> None:
        """DECLANS — the host loads a message of up to 30 characters, as hex pairs (VT510 RM). Any
        encoding but 1 is ignored, and so is a message that is not one."""
        encoding, data = operation.args
        if encoding == 1 and re.fullmatch(r"(?:[0-9A-Fa-f]{2}){0,30}", data):
            self._answerback = bytes.fromhex(data).decode("latin-1")
            self._answerback_concealed = False

    @property
    def answerback_concealed(self) -> bool:
        return self._answerback_concealed

    def set_answerback_concealed(self, concealed: bool) -> None:
        """Conceal irreversibly until a new message is assigned."""
        if concealed:
            self._answerback_concealed = True

    def send_answerback(self) -> None:
        """ENQ — transmit the stored secret without exposing it through the public getter."""
        if self._answerback:
            self.board.host.write(self._answerback, flush=True)

    # --- OSC desktop settings --- #

    def set_cwd(self, uri: str) -> None:
        """OSC 7 — the working directory the shell reports; VTE's goes through its termprops."""
        self.cwd = uri
        self.board.present(CwdChanged(uri))

    def handle_pointer_shape(self, operation: Operation) -> None:
        """OSC 22 — the requested mouse-pointer shape."""
        self.pointer_shape = operation.args[0]
        self.board.present(PointerShapeChanged(self.pointer_shape))

    def kitty_pointer_shape(self, operation: Operation) -> None:
        """OSC 22, kitty's: > pushes names, < pops one, = (or no operator) sets the top, ? asks about names.

        Each screen has its own stack; the pointer is the top of the active screen's, or the chrome's own.
        """
        text = operation.args[0]
        op, names = (text[0], text[1:]) if text[:1] in ("<", ">", "=", "?") else ("=", text)
        stack = self._pointers[self.board.blitter.in_alt_screen]
        if op == "?":
            settings = {**_POINTER_SETTINGS, "__current__": (stack[-1] if stack else "") or "0"}
            answers = ("1" if name in _CSS_POINTERS else settings.get(name, "0") for name in names.split(","))
            self.board.reply(f"\x1b]22;{','.join(answers)}\x1b\\")
            return
        if op == "<":
            del stack[-1:]
        else:
            for name in names.split(","):
                shape = _POINTERS.get(name, "" if not name else None)  # an empty name is the chrome's own
                if shape is None or (op == ">" and not name):
                    continue  # kitty logs a name it does not know, and pushes no empty one
                if op == ">" or not stack:
                    del stack[: max(0, len(stack) + 1 - _POINTER_STACK)]
                    stack.append(shape)
                else:
                    stack[-1] = shape
        self.show_pointer()

    def show_pointer(self) -> None:
        """Present the active screen's pointer shape (kitty's), if it changed."""
        if KITTY_POINTER_SHAPES not in self.board.model.provides:
            return  # xterm's one shape does not change with the screen
        stack = self._pointers[self.board.blitter.in_alt_screen]
        shape = stack[-1] if stack else ""
        if shape != self.pointer_shape:
            self.pointer_shape = shape
            self.board.present(PointerShapeChanged(shape))

    # --- Hold Screen --- #

    @property
    def holding(self) -> bool:
        """Whether Hold Screen has frozen the screen."""
        return self._held is not None

    @property
    def can_hold(self) -> bool:
        """Whether there is XOFF support to hold with: No XOFF (no receive flow control) disables the
        hold (VT420 RM appendix B)."""
        return self.board.comm.line.receive_flow_control != FlowControl.NONE

    def hold_screen(self, hold: bool | None = None) -> None:
        """Hold Screen: freeze the screen, the host's data waiting in the input buffer, or release it
        and let the data appear, with XON if an XOFF went. F1 (Hold) toggles; the VT220's Ctrl-S
        holds (True) and Ctrl-Q releases (False)."""
        if hold is None:
            hold = self._held is None
        if hold == (self._held is not None):
            return
        if hold:
            if not self.can_hold:
                return
            self._held = bytearray()
        else:
            held, self._held = bytes(self._held), None
            self.board.feed_host_data(held)
            self.send_xon()
        self._tell_hold()

    def hold(self, data: bytes) -> None:
        """Keep the host's data while the screen is held."""
        self._held += data
        self.input_waiting(len(self._held))

    def input_waiting(self, count: int) -> None:
        """The input buffer holds count characters unread. At the XOFF point, 64 characters or DECSFC's
        high threshold, 768, XON/XOFF flow control sends XOFF, once."""
        line = self.board.comm.line
        point = 64 if line.flow_threshold == FlowThreshold.LOW else 768
        software = line.receive_flow_control in _SOFTWARE
        if software and not self._xoff_sent and count >= point:
            self._xoff_sent = True
            self.board.host.flow_control("\x13")  # XOFF (DC3)

    def send_xon(self) -> None:
        """The input buffer was read: XON, if an XOFF went."""
        if self._xoff_sent:
            self._xoff_sent = False
            self.board.host.flow_control("\x11")  # XON (DC1)

    def _tell_hold(self) -> None:
        indicator = tell_keyboard_indicators(self.board.modes)
        if indicator is not None:
            self.board.present(indicator)

    def reset(self, hard: bool = True, *, disconnect: bool = True) -> None:
        """kitty empties its pointer stacks at RIS and DECSTR; foot gives the app-id back at both. RIS
        sets setterm's bell back (vt.c, reset_terminal), and clears the transmit buffer and a held
        screen's input buffer, with XON, as Clear Comm does (VT420 RM appendix B). The VT420 and VT510,
        "When performing a RIS, the terminal sends XOFF to the host to stop communication. When the RIS
        is complete, the terminal sends XON", in the same breath as its disconnect: DECSR's has none."""
        if hard:
            self.bell_hz, self.bell_ms = _BELL_HZ, _BELL_MS
            self._answerback = self._saved_answerback
            self.board.host.clear()
            held, self._held = self._held is not None, None
            line = self.board.comm.line
            software = line.receive_flow_control in _SOFTWARE
            if disconnect and self.board.model.ris_flow_control and software and not self._xoff_sent:
                self._xoff_sent = True
                self.board.host.flow_control("\x13")  # XOFF (DC3)
            self.send_xon()
            if held:
                self._tell_hold()
        for stack in self._pointers:
            stack.clear()
        self.show_pointer()
        self._show_app_id(None)

    def konsole_profile(self, operation: Operation) -> None:
        """OSC 50, Konsole's: CursorShape=n and BlinkingCursorEnabled=b change the cursor, each from the
        default (DECSCUSR 0's blinking block) unless given. Anything else is xterm's font."""
        items = dict(item.partition("=")[::2] for item in operation.args[0].split(";"))
        if "CursorShape" not in items and "BlinkingCursorEnabled" not in items:
            self.handle_font(operation)
            return
        style = _KONSOLE_CURSORS.get(items.get("CursorShape", "0")[:1], 1)
        blinking = items.get("BlinkingCursorEnabled", "true").lower()
        if blinking in ("false", "0"):
            style += 1  # DECSCUSR's steady form of the shape
        self.board.cursor.set_cursor_style(style)

    def set_x_property(self, operation: Operation) -> None:
        """OSC 3 — name=value sets a property of the window, a bare name deletes it (xterm's ChangeXprop)."""
        name, equals, value = operation.args[0].partition("=")
        self.board.present(XPropertyChanged(name, value if equals else None))

    def set_app_id(self, operation: Operation) -> None:
        """OSC 176 — foot's app-id, which the window is grouped and given its icon by. Empty gives it back
        to the chrome; text that is not all printable is refused; past 2048 bytes it is cut (foot's
        term_set_app_id). foot's query, ? , is not answered: foot turned it off (its issue 1894)."""
        data = operation.args[0]
        if data == "?" or not data.isprintable():
            return
        self._show_app_id(data.encode()[:2048].decode(errors="ignore") or None)

    def _show_app_id(self, app_id: str | None) -> None:
        if app_id != self.app_id:
            self.app_id = app_id
            self.board.present(AppIdChanged(app_id))

    def handle_font(self, operation: Operation) -> None:
        """OSC 50 — set the font, or answer a query (data == '?') with the current one."""
        data = operation.args[0]
        if data == "?":
            self.board.answer_osc(operation, f"50;{self.font}")
        else:
            self.font = data
            self.board.present(FontChanged(data))

    def urxvt_font(self, operation: Operation) -> None:
        """OSC 710 to 713, urxvt's fonts (URxvt_font): the text's, then bold, italic and bold italic
        text's. ? asks, and is answered with the number asked by and no name: only with its insecure
        option, off by default, would it say."""
        number, data = operation.args
        if data == "?":
            self.board.answer_osc(operation, f"{number};")
            return
        style = _URXVT_FONTS[max(number - 710, 0)]
        if style == "normal":
            self.font = data
        self.board.present(FontChanged(data, style))

    def urxvt_view(self, operation: Operation) -> None:
        """OSC 720 ; n and 721 ; n, urxvt's: the view n lines up into the saved lines, or down; a
        number of none (atoi's 0) erases the saved lines (scr_page, scr_erase_savelines)."""
        number, data = operation.args
        lines = atoi(data)
        if lines:
            self.board.present(ViewScrollRequest(-lines if number == 720 else lines))
        elif self.board.display.keeps_scrollback:
            self.board.present(ScrollbackCleared())

    def urxvt_locale(self, operation: Operation) -> None:
        """OSC 701 ; locale, urxvt's: the child's characters are read in its codeset from then on
        (set_locale, next_char). ? asks, and is answered with no name, as urxvt does without its
        insecure option. Not done: the rest of a read the OSC came in, which bittty has read in the
        old locale before it parses; the keys, which urxvt sends in the locale too; and IUTF8, which it
        sets on the tty for a UTF-8 one."""
        data = operation.args[0]
        if data == "?":
            self.board.answer_osc(operation, "701;")
        else:
            self.board.printer.decode_as(_codeset(data))

    def urxvt_cell_info(self, operation: Operation) -> None:
        """OSC 776 ; ?, urxvt's: the cell's width and height in pixels and its baseline, the font's
        ascent (URxvt_cellinfo), as the chrome has said them (TerminalCaps), else 0, as CSI 16 t."""
        if operation.args[0] == "?":
            width, height = self.board.caps.cell_px or (0, 0)
            self.board.answer_osc(operation, f"776;{width};{height};{self.board.caps.cell_baseline or 0}")

    def handle_clipboard(self, operation: Operation) -> None:
        """OSC 52 — set the clipboard, or answer a query with its current contents."""
        selection, payload = operation.args
        sel = selection or "c"
        if payload == "?":
            encoded = base64.b64encode(self.clipboard.get(sel, "").encode()).decode("ascii")
            self.board.answer_osc(operation, f"52;{sel};{encoded}")
            return
        try:
            self.clipboard[sel] = base64.b64decode(payload).decode("utf-8", errors="replace")
        except ValueError:
            return  # ignore malformed base64
        self.board.present(ClipboardChanged(sel, self.clipboard[sel]))

    # --- XTWINOPS --- #

    def handle_window_op(self, operation: Operation) -> None:
        """XTWINOPS — window manipulation requests and reports; a terminal (chrome) actuates them."""
        params = operation.args[0]

        op = param(params, 0, 0)
        board = self.board
        if min(op, 24) not in board.model.window_ops:
            return
        if op == 1:  # de-iconify
            self.window_iconified = False
            self._present_window_state()
        elif op == 2:  # iconify
            self.window_iconified = True
            self._present_window_state()
        elif op == 3:  # move window to (x, y)
            self.window_position = (param(params, 1, 0), param(params, 2, 0))
            self._present_window_state()
        elif op in (5, 6, 7):  # raise / lower / refresh
            self.request_window({5: "raise", 6: "lower", 7: "refresh"}[op])
        elif op == 4:  # resize the window to height;width in pixels
            self._resize_in_pixels(param(params, 1), param(params, 2))
        elif op == 8:  # resize the text area to rows;columns
            self._resize_in_cells(param(params, 1), param(params, 2))
        elif op == 9:  # 0 restore, 1 maximize, 2 maximize vertically, 3 horizontally
            self.window_maximized = ("", "both", "vertically", "horizontally")[min(param(params, 1, 0), 3)]
            self._present_window_state()
        elif op == 10:  # fullscreen (0 off, 1 on, 2 toggle)
            self.window_fullscreen = (
                (not self.window_fullscreen) if param(params, 1, 0) == 2 else param(params, 1, 0) == 1
            )
            self._present_window_state()
        elif op == 11:  # report iconify state
            board.reply(f"\x1b[{2 if self.window_iconified else 1}t")
        elif op == 13:  # report window position
            x, y = self.window_position
            board.reply(f"\x1b[3;{x};{y}t")
        elif op == 14:  # report the text area's size in pixels, or with 2 the window's
            w, h = self._window_px() if param(params, 1, 0) == 2 else self._text_px()
            board.reply(f"\x1b[4;{h};{w}t")
        elif op == 15:  # report the screen's size in pixels
            w, h = board.caps.screen_px or self._window_px()
            board.reply(f"\x1b[5;{h};{w}t")
        elif op == 16:  # report cell size in pixels (from TerminalCaps)
            w, h = board.caps.cell_px or (0, 0)
            board.reply(f"\x1b[6;{h};{w}t")
        elif op == 18:  # report the text area's size in characters
            board.reply(f"\x1b[8;{board.height};{board.width}t")
        elif op == 19:  # report the screen's size in characters
            width, height = self._screen_cells() or (board.width, board.height)
            board.reply(f"\x1b[9;{height};{width}t")
        elif op in (20, 21):  # report the icon label or the window title
            title = board.title.icon_title if op == 20 else board.title.title
            label = board.title.reported(title) if board.model.reports_titles else ""
            report = f"\x1b]{'Ll'[op - 20]}{label}"
            if URXVT_CONTROLS in board.model.provides:  # ended with \234, a byte whatever the locale
                board.host.transmit(report, b"\x9c", flush=True)
            else:
                board.reply(report + "\x1b\\")
        elif op == 22:  # save titles (0 both, 1 icon, 2 window) on the stack, or in slot Ps3
            board.title.push(param(params, 1, 0), param(params, 2, 0))
        elif op == 23:  # restore them from the stack, or from slot Ps3
            board.title.pop(param(params, 1, 0), param(params, 2, 0))
        elif op >= 24:  # DECSLPP — resize to Ps (>= 24) lines
            self._resize_from_host(board.width, op)

    def set_screen_lines(self, operation: Operation) -> None:
        """DECSNLS — the host sets the lines per screen, 1 to 255 as xterm takes them (the VT420's
        are 24, 36, 48 and 72, and their pages)."""
        lines = operation.args[0]
        if 1 <= lines <= 255:
            self._resize_from_host(self.board.width, lines)

    def set_scroll_speed(self, operation: Operation) -> None:
        """DECSSCLS — Smooth 2 (0 to 3, or none), Smooth 4, twice as fast (4 to 8), or jump (9)."""
        speed = operation.args[0]
        if not 0 <= speed <= 9:
            return
        modes = self.board.modes
        modes.set_mode(4, speed < 9, private=True)
        modes.fast_scroll = 4 <= speed <= 8
        modes.reconcile(tell_smooth_scroll)

    def load_time_of_day(self, operation: Operation) -> None:
        """DECLTOD — the hour, 0 to 23, and the minutes, 0 to 59, for the chrome's clock."""
        hour, minute = operation.args
        if hour <= 23 and minute <= 59:
            self.board.present(TimeOfDayLoaded(hour, minute))

    def scroll_speed_status(self) -> str:
        """DECSSCLS's setting for DECRQSS: the first parameter of its speed's range."""
        modes = self.board.modes
        return "9" if not modes.smooth_scroll else "4" if modes.fast_scroll else "0"

    def _text_px(self) -> tuple[int, int]:
        """The text area's size in pixels, (width, height): its cells, when the venue's are known."""
        board = self.board
        if board.caps.cell_px is None:
            return board.caps.window_px or (0, 0)
        cell_width, cell_height = board.caps.cell_px
        return board.width * cell_width, board.height * cell_height

    def _window_px(self) -> tuple[int, int]:
        """The window's size in pixels: the venue's, where the chrome draws the board."""
        return self.board.caps.window_px or self._text_px()

    def _screen_cells(self) -> tuple[int, int] | None:
        """The screen's size in cells, (columns, rows), when the venue's screen and cells are known."""
        caps = self.board.caps
        if caps.screen_px is None or caps.cell_px is None:
            return None
        return caps.screen_px[0] // caps.cell_px[0], caps.screen_px[1] // caps.cell_px[1]

    def _resize_in_cells(self, rows: int | None, columns: int | None) -> None:
        """XTWINOPS 8, as xterm 407 takes it: a size left out stays as it is, and 0 is the screen's."""
        board, screen = self.board, self._screen_cells()
        if rows == 0:
            rows = screen[1] if screen else None
        if columns == 0:
            columns = screen[0] if screen else None
        self._resize_from_host(board.width if columns is None else columns, board.height if rows is None else rows)

    def _resize_in_pixels(self, height: int | None, width: int | None) -> None:
        """XTWINOPS 4: the text area as many cells as fit the pixels; left out stays, 0 is the screen's.
        Without the venue's cell size there is no telling, and nothing changes."""
        caps = self.board.caps
        if caps.cell_px is None:
            return
        (cell_width, cell_height), (now_width, now_height) = caps.cell_px, self._text_px()
        screen_width, screen_height = caps.screen_px or (None, None)
        width = now_width if width is None else screen_width if width == 0 else width
        height = now_height if height is None else screen_height if height == 0 else height
        if width is not None and height is not None:
            self._resize_from_host(width // cell_width, height // cell_height)

    def _resize_from_host(self, width: int, height: int) -> None:
        """Apply a resize the *child* asked for, within the host-request ceiling.

        XTWINOPS 8 and DECSLPP take their dimensions straight off the wire, so
        `CSI 8;99999;99999 t` would otherwise allocate a ten-billion-cell grid
        and take the embedding application down with it. A resize reported by
        the chrome is a physical fact and goes through Board.resize unbounded.
        """
        self.board.resize(
            max(1, min(width, constants.MAX_HOST_COLUMNS)),
            max(1, min(height, constants.MAX_HOST_ROWS)),
        )

    def _present_window_state(self) -> None:
        self.board.present(
            WindowStateChanged(
                self.window_iconified, self.window_maximized, self.window_fullscreen, self.window_position
            )
        )

    # --- linux setterm --- #

    def handle_setterm(self, operation: Operation) -> None:
        """linux `setterm` CSI Ps ; Pn ] — the console's hardware registers, as vt.c's setterm_command
        sets them: the timeouts top out at an hour, and a tone without its Pn goes back to the default.
        16, the cursor's blink interval, has nowhere to go: the chrome blinks it at its own rate."""
        params = operation.args[0]
        op, arg = param(params, 0, 0), param(params, 1)
        board = self.board
        if op == 1:
            board.style.set_attribute_color("underline", arg or 0)
        elif op == 2:
            board.style.set_attribute_color("half_bright", arg or 0)
        elif op == 8:
            board.style.set_default()  # make current attributes the default
        elif op == 9:
            self.blank_timeout = min(arg or 0, 60)
            board.modes.reconcile(tell_crt)
        elif op == 10:
            self.bell_hz = _BELL_HZ if arg is None else arg
        elif op == 11:
            self.bell_ms = _BELL_MS if arg is None else arg if arg < 2000 else 0
        elif op == 12:
            board.present(ConsoleRequest("switch", arg or 0))
        elif op == 13:
            board.present(ConsoleRequest("unblank", 0))  # the blanking is the chrome's timer to stop
        elif op == 14:
            self.vesa_powerdown = min(arg or 0, 60)
        elif op == 15:
            board.present(ConsoleRequest("previous", 0))
