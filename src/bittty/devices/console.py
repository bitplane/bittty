"""The console: the registers of the box the terminal lives in.

Window state (XTWINOPS), the linux console's setterm registers, the bells, the
answerback message, and the desktop settings a child sets by OSC (clipboard,
working directory, pointer shape, font). A terminal (chrome) actuates them: from
the present events, or for the screen saver and cursor timings, by reading them
off the display port when it arms its timers.
"""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from .. import constants
from ..options import KITTY_POINTER_SHAPES, KONSOLE_CURSOR, LINUX_SETTERM
from ..operations import param
from ..present import (
    Bell,
    ClipboardChanged,
    ConsoleRequest,
    CwdChanged,
    FontChanged,
    Notification,
    PointerShapeChanged,
    PromptMark,
    WindowRequest,
    WindowStateChanged,
)
from .base import Device
from .modes import tell_crt

if TYPE_CHECKING:
    from ..operations import Operation
    from .board import Board

# The linux console's power-on tone and cursor blink (vt.c).
_BELL_HZ, _BELL_MS, _CURSOR_BLINK_MS = 750, 125, 200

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

# Konsole's OSC 50 cursor shapes (Enum::CursorShapeEnum): block, I-beam, underline; as DECSCUSR's blinking style.
_KONSOLE_CURSORS = {0: 1, 1: 5, 2: 3}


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
        # XTWINOPS window state; a windowing terminal actuates these.
        self.window_iconified: bool = False
        self.window_maximized: bool = False
        self.window_fullscreen: bool = False
        self.window_position: tuple[int, int] = (0, 0)
        # linux console setterm hardware registers; a chrome with a display and speaker actuates these.
        self.blank_timeout: int = board.model.blank_timeout  # minutes without a key before the screen blanks; 0 never
        self.vesa_powerdown: int = 0  # minutes more before the monitor powers down; 0 never
        self.bell_hz: int = _BELL_HZ
        self.bell_ms: int = _BELL_MS
        self.cursor_blink_ms: int | None = None  # None: the chrome's own rate
        self.warning_bell_volume: int = 8  # DECSWBV (0-8)
        self.margin_bell_volume: int = 0  # DECSMBV (0-8)
        self.margin_bell_columns = margin_bell_columns
        self._margin_bell_latch: tuple[int, int] | None = None
        self._answerback: str = ""
        self._answerback_concealed = False
        self.handlers = {
            "C0_BEL": lambda op: self.bell(),
            "C0_ENQ": lambda op: self.send_answerback(),
            "XTWINOPS": self.handle_window_op,
            "OSC_CLIPBOARD": self.handle_clipboard,
            "OSC_CWD": self.handle_cwd,
            "OSC_NOTIFY": self.handle_notify,
            "OSC_SHELL_MARK": self.handle_shell_mark,
            "OSC_POINTER_SHAPE": self.handle_pointer_shape,
            "OSC_FONT": self.handle_font,
        }
        if KITTY_POINTER_SHAPES in board.model.provides:
            self.handlers["OSC_POINTER_SHAPE"] = self.kitty_pointer_shape
        if KONSOLE_CURSOR in board.model.provides:
            self.handlers["OSC_FONT"] = self.konsole_profile
        self.volumes = board.model.bell_volumes
        if self.volumes:
            self.handlers["DECSWBV"] = lambda op: self.set_bell_volume("warning_bell_volume", op.args[0])
            self.handlers["DECSMBV"] = lambda op: self.set_bell_volume("margin_bell_volume", op.args[0])
        if LINUX_SETTERM in board.model.provides:
            self.handlers["LINUX_SETTERM"] = self.handle_setterm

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
        self._answerback = value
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

    def handle_cwd(self, operation: Operation) -> None:
        """OSC 7 — record the reported working directory."""
        self.cwd = operation.args[0]
        self.board.present(CwdChanged(self.cwd))

    def handle_notify(self, operation: Operation) -> None:
        """OSC 9 / 777 / 99 — a desktop notification; delivered, never stored."""
        self.board.present(Notification(operation.args[0]))

    def handle_shell_mark(self, operation: Operation) -> None:
        """OSC 133 — a shell-integration prompt/command mark; delivered, never stored."""
        self.board.present(PromptMark(operation.args[0], self.board.cursor.y))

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

    def reset(self, hard: bool = True) -> None:
        """kitty empties its pointer stacks at RIS and DECSTR."""
        for stack in self._pointers:
            stack.clear()
        self.show_pointer()

    def konsole_profile(self, operation: Operation) -> None:
        """OSC 50, Konsole's: CursorShape=n and BlinkingCursorEnabled=b change the cursor, each from the
        default (DECSCUSR 0's blinking block) unless given. Anything else is xterm's font."""
        items = dict(item.partition("=")[::2] for item in operation.args[0].split(";"))
        if "CursorShape" not in items and "BlinkingCursorEnabled" not in items:
            self.handle_font(operation)
            return
        shape = items.get("CursorShape", "0")[:1]
        style = _KONSOLE_CURSORS.get(int(shape) if shape.isdigit() else 0, 1)
        blinking = items.get("BlinkingCursorEnabled", "true").lower()
        if blinking in ("false", "0"):
            style += 1  # DECSCUSR's steady form of the shape
        self.board.cursor.set_cursor_style(style)

    def handle_font(self, operation: Operation) -> None:
        """OSC 50 — set the font, or answer a query (data == '?') with the current one."""
        data = operation.args[0]
        if data == "?":
            self.board.reply(f"\x1b]50;{self.font}\x07")
        else:
            self.font = data
            self.board.present(FontChanged(data))

    def handle_clipboard(self, operation: Operation) -> None:
        """OSC 52 — set the clipboard, or answer a query with its current contents."""
        selection, payload = operation.args
        sel = selection or "c"
        if payload == "?":
            encoded = base64.b64encode(self.clipboard.get(sel, "").encode()).decode("ascii")
            self.board.reply(f"\x1b]52;{sel};{encoded}\x07")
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
        elif op == 8 and len(params) >= 3:  # resize text area to rows;cols
            self._resize_from_host(params[2] or board.width, params[1] or board.height)
        elif op == 9:  # maximize (0 restore, 1 maximize)
            self.window_maximized = param(params, 1, 0) == 1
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
        elif op in (14, 15):  # report window / screen size in pixels (from TerminalCaps)
            w, h = board.caps.window_px or (0, 0)
            board.reply(f"\x1b[{4 if op == 14 else 5};{h};{w}t")
        elif op == 16:  # report cell size in pixels (from TerminalCaps)
            w, h = board.caps.cell_px or (0, 0)
            board.reply(f"\x1b[6;{h};{w}t")
        elif op in (18, 19):  # report text-area / screen size in characters
            board.reply(f"\x1b[{8 if op == 18 else 9};{board.height};{board.width}t")
        elif op == 20:  # report icon label
            board.reply(f"\x1b]L{board.title.reported(board.title.icon_title)}\x1b\\")
        elif op == 21:  # report window title
            board.reply(f"\x1b]l{board.title.reported(board.title.title)}\x1b\\")
        elif op == 22:  # save title to the stack
            board.title.push()
        elif op == 23:  # restore title from the stack
            board.title.pop()
        elif op >= 24:  # DECSLPP — resize to Ps (>= 24) lines
            self._resize_from_host(board.width, op)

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
        sets them: the timeouts top out at an hour, and a tone without its Pn goes back to the default."""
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
        elif op == 16:
            self.cursor_blink_ms = arg if arg is not None and 50 <= arg <= 65535 else _CURSOR_BLINK_MS
