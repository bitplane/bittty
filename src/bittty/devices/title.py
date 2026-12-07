"""Title operation handler for the current board state."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..options import SCREEN_TITLE, XTERM_EXTRAS
from ..present import TitleChanged
from .base import Device

if TYPE_CHECKING:
    from .board import Board

_HEX_LABEL = re.compile(r"(?:[0-9A-Fa-f]{2})*")
_UNTITLED = "Terminal"  # what the chrome shows until the child names the window
_SLOTS = 10


class TitleDevice(Device):
    """Owns terminal title state and applies title operations."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.title = _UNTITLED
        self.icon_title = _UNTITLED
        # XTWINOPS 22/23: xterm's ring of ten (window, icon) slots, None for a title not saved.
        self._slots: list[tuple[str | None, str | None]] = [(None, None)] * _SLOTS
        self._used = 0
        self.handlers = {
            "SET_ICON_AND_WINDOW_TITLE": lambda op: self.set_both(op.args[0]),
            "SET_ICON_TITLE": lambda op: self.set_icon_title(op.args[0]),
            "SET_WINDOW_TITLE": lambda op: self.set_title(op.args[0]),
        }
        # xterm title modes: set in hex, query in hex, set in UTF-8, query in UTF-8. The UTF-8
        # pair changes nothing here: bittty's labels are always Unicode.
        self.modes = [False] * 4
        if SCREEN_TITLE in board.model.provides:  # screen's ESC k; tmux reads it, then names nothing
            self.handlers["SCREEN_TITLE"] = lambda op: self.set_title(op.args[0])
        if XTERM_EXTRAS in board.model.provides:
            self.handlers["XTSMTITLE"] = lambda op: self._set_modes(op.args[0], True)
            self.handlers["XTRMTITLE"] = lambda op: self._set_modes(op.args[0], False)
            # Sun's OSC l and OSC L, which xterm still reads.
            self.handlers["SUN_WINDOW_TITLE"] = lambda op: self.set_title(op.args[0])
            self.handlers["SUN_ICON_TITLE"] = lambda op: self.set_icon_title(op.args[0])
            # XTTITLEPOS: how many titles are pushed, and the most the ring keeps.
            self.handlers["XTTITLEPOS"] = lambda op: board.reply(f"\x1b[{self._used};{_SLOTS}#S")

    def _set_modes(self, params, value: bool) -> None:
        """XTSMTITLE/XTRMTITLE; with no parameters xterm 407 changes nothing."""
        for feature in params:
            if feature is not None and 0 <= feature <= 3:
                self.modes[feature] = value

    def _label(self, text: str) -> str | None:
        """A label as the host sent it: hex-decoded in that mode, where bad hex is refused."""
        if not self.modes[0]:
            return text
        if not _HEX_LABEL.fullmatch(text):
            return None
        return bytes.fromhex(text).decode("utf-8", "replace")

    def reported(self, label: str) -> str:
        """A label as XTWINOPS 20/21 report it: the UTF-8 bytes in hex in that mode."""
        return label.encode("utf-8").hex().upper() if self.modes[1] else label

    def reset(self, hard: bool = True) -> None:
        """RIS clears the title modes; DECSTR keeps them."""
        if hard:
            self.modes = [False] * 4

    def _notify(self) -> None:
        self.board.present(TitleChanged(self.title, self.icon_title))

    def set_title(self, title: str) -> None:
        """Set terminal title."""
        self._set_labels(title, window=True, icon=False)

    def set_icon_title(self, icon_title: str) -> None:
        """Set terminal icon title."""
        self._set_labels(icon_title, window=False, icon=True)

    def set_both(self, title: str) -> None:
        """Set both the window title and the icon title."""
        self._set_labels(title, window=True, icon=True)

    def _set_labels(self, text: str, *, window: bool, icon: bool) -> None:
        label = self._label(text)
        if label is None:
            return
        if window:
            self.title = label
        if icon:
            self.icon_title = label
        self._notify()

    def untitle(self) -> None:
        """VTE's xterm.title reset: the window has no title of the child's."""
        if self.title != _UNTITLED:
            self.title = _UNTITLED
            self._notify()

    def push(self, which: int = 0, slot: int = 0) -> None:
        """XTWINOPS 22 — save the titles, as xterm 407 does: both (0), the icon's (1) or the
        window's (2), on a ring of ten (the eleventh push overwrites the first), or in slot 1-10."""
        item = (self.title if which in (0, 2) else None, self.icon_title if which in (0, 1) else None)
        if slot <= 0:
            slot, self._used = self._used + 1, self._used + 1
        self._slots[(slot - 1) % _SLOTS] = item

    def pop(self, which: int = 0, slot: int = 0) -> None:
        """XTWINOPS 23 — restore the titles pushed last, or those in slot 1-10, which stay there. A
        title the item did not save is taken from the nearest older slot that has one (xterm 407)."""
        if slot > 0:
            index = (slot - 1) % _SLOTS
        elif self._used > 0:
            self._used -= 1
            index = self._used % _SLOTS
        else:
            return
        window, icon = (self._older(index, part) for part in (0, 1))
        if slot <= 0:
            self._slots[index] = (None, None)
        if which in (0, 2) and window is not None:
            self.title = window
        if which in (0, 1) and icon is not None:
            self.icon_title = icon
        if which in (0, 1, 2):
            self._notify()

    def _older(self, index: int, part: int) -> str | None:
        """Part of slot `index` (0 the window's title, 1 the icon's), else of the nearest older slot."""
        saved = (self._slots[(index - n) % _SLOTS][part] for n in range(_SLOTS))
        return next((title for title in saved if title is not None), None)
