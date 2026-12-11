"""The window the board is shown in, as xterm models its X11 window: the host asks it to move,
resize, iconify, maximize or go fullscreen, and asks after its state and size (XTWINOPS, CSI Ps t).

A hardware terminal had no window: this is the desktop's. The device keeps what the host asked
for and tells the terminal (chrome), which moves its real window if it has one, and tells the
board its sizes in TerminalCaps for the reports. foot's app-id (OSC 176) names the window, and the
window-manager requests (raise, urgent, flash) go from here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..options import FOOT_WINDOW, URXVT_CONTROLS
from ..operations import Operation, param
from ..present import AppIdChanged, WindowRequest, WindowStateChanged
from .base import Device

if TYPE_CHECKING:
    from .board import Board

_MAXIMIZED = ("", "both", "vertically", "horizontally")  # XTWINOPS 9's Ps 0 to 3


class WindowDevice(Device):
    """Keeps xterm's window state and app-id, answers XTWINOPS, and asks the window manager for things."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.iconified = False
        self.maximized = ""  # "", or "both", "vertically" or "horizontally"
        self.fullscreen = False
        self.position: tuple[int, int] = (0, 0)
        self.app_id: str | None = None  # foot's OSC 176; None is the chrome's own
        self.handlers = {}
        if board.model.window_ops:
            self.handlers["XTWINOPS"] = self.window_op
        if FOOT_WINDOW in board.model.provides:
            self.handlers["OSC_APP_ID"] = self.set_app_id

    def request(self, kind: str) -> None:
        """One window-manager request (raise, lower, refresh, urgent, flash, focus); delivered, never stored."""
        self.board.present(WindowRequest(kind))

    def window_op(self, operation: Operation) -> None:
        """XTWINOPS: window manipulation requests and reports, those the model knows."""
        params = operation.args[0]
        op = param(params, 0, 0)
        board = self.board
        if min(op, 24) not in board.model.window_ops:
            return
        caps = board.caps
        if op in (1, 2):  # de-iconify, iconify
            self.iconified = op == 2
            self._present_state()
        elif op == 3:  # move the window to (x, y)
            self.position = (param(params, 1, 0), param(params, 2, 0))
            self._present_state()
        elif op == 4:  # resize the window to height;width in pixels
            self._resize_in_pixels(param(params, 1), param(params, 2))
        elif op in (5, 6, 7):  # raise, lower, refresh
            self.request({5: "raise", 6: "lower", 7: "refresh"}[op])
        elif op == 8:  # resize the text area to rows;columns
            self._resize_in_cells(param(params, 1), param(params, 2))
        elif op == 9:  # 0 restore, 1 maximize, 2 maximize vertically, 3 horizontally
            self.maximized = _MAXIMIZED[min(param(params, 1, 0), 3)]
            self._present_state()
        elif op == 10:  # fullscreen: 0 off, 1 on, 2 toggle
            how = param(params, 1, 0)
            self.fullscreen = not self.fullscreen if how == 2 else how == 1
            self._present_state()
        elif op == 11:  # report the iconify state
            board.reply(f"\x1b[{2 if self.iconified else 1}t")
        elif op == 13:  # report the window's position
            x, y = self.position
            board.reply(f"\x1b[3;{x};{y}t")
        elif op == 14:  # report the text area's size in pixels, or with 2 the window's
            w, h = self._window_px() if param(params, 1, 0) == 2 else caps.text_px(board.width, board.height)
            board.reply(f"\x1b[4;{h};{w}t")
        elif op == 15:  # report the screen's size in pixels
            w, h = caps.screen_px or self._window_px()
            board.reply(f"\x1b[5;{h};{w}t")
        elif op == 16:  # report the cell size in pixels
            w, h = caps.cell_px or (0, 0)
            board.reply(f"\x1b[6;{h};{w}t")
        elif op == 18:  # report the text area's size in characters
            board.reply(f"\x1b[8;{board.height};{board.width}t")
        elif op == 19:  # report the screen's size in characters
            width, height = caps.screen_cells() or (board.width, board.height)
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
        elif op >= 24:  # DECSLPP: resize to Ps (>= 24) lines
            board.resize_from_host(board.width, op)

    def set_app_id(self, operation: Operation) -> None:
        """OSC 176 — foot's app-id, which the window is grouped and given its icon by. Empty gives it back
        to the chrome; text that is not all printable is refused; past 2048 bytes it is cut (foot's
        term_set_app_id). foot's query, ? , is not answered: foot turned it off (its issue 1894)."""
        data = operation.args[0]
        if data == "?" or not data.isprintable():
            return
        self._show_app_id(data.encode()[:2048].decode(errors="ignore") or None)

    def reset(self, hard: bool = True) -> None:
        """foot gives the app-id back to the chrome at RIS and DECSTR."""
        self._show_app_id(None)

    def _show_app_id(self, app_id: str | None) -> None:
        if app_id != self.app_id:
            self.app_id = app_id
            self.board.present(AppIdChanged(app_id))

    def _window_px(self) -> tuple[int, int]:
        """The window's size in pixels: the venue's, where the chrome draws the board."""
        board = self.board
        return board.caps.window_px or board.caps.text_px(board.width, board.height)

    def _resize_in_cells(self, rows: int | None, columns: int | None) -> None:
        """XTWINOPS 8, as xterm 407 takes it: a size left out stays as it is, and 0 is the screen's."""
        board, screen = self.board, self.board.caps.screen_cells()
        if rows == 0:
            rows = screen[1] if screen else None
        if columns == 0:
            columns = screen[0] if screen else None
        board.resize_from_host(board.width if columns is None else columns, board.height if rows is None else rows)

    def _resize_in_pixels(self, height: int | None, width: int | None) -> None:
        """XTWINOPS 4: the text area as many cells as fit the pixels; left out stays, 0 is the screen's.
        Without the venue's cell size there is no telling, and nothing changes."""
        board = self.board
        caps = board.caps
        if caps.cell_px is None:
            return
        (cell_width, cell_height), (now_width, now_height) = caps.cell_px, caps.text_px(board.width, board.height)
        screen_width, screen_height = caps.screen_px or (None, None)
        width = now_width if width is None else screen_width if width == 0 else width
        height = now_height if height is None else screen_height if height == 0 else height
        if width is not None and height is not None:
            board.resize_from_host(width // cell_width, height // cell_height)

    def _present_state(self) -> None:
        self.board.present(WindowStateChanged(self.iconified, self.maximized, self.fullscreen, self.position))
