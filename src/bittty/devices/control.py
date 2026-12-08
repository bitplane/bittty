"""Control operation handler for the current board state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Device

if TYPE_CHECKING:
    from .board import Board


class ControlDevice(Device):
    """Applies C0 and simple control operations to the current board implementation."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.cursor = board.cursor
        self.charset = board.charset
        self.handlers = {
            "C0_BS": lambda op: self.cursor.backspace(),
            "C0_HT": lambda op: self.cursor.horizontal_tab(),
            "C0_LF": lambda op: self.cursor.line_feed(print_trigger="\n"),
            "C0_VT": lambda op: self.cursor.line_feed(print_trigger="\x0b"),
            "C0_FF": lambda op: self.cursor.line_feed(print_trigger="\x0c"),
            "C0_CR": lambda op: self.cursor.carriage_return(),
            "C0_CRLF": lambda op: self.carriage_return_line_feed(),
            "C0_SO": lambda op: self.charset.locking_shift(1),
            "C0_SI": lambda op: self.charset.locking_shift(0),
            "C0_DEL": lambda op: None,
            "IND": lambda op: self.cursor.line_feed(),
            "RI": lambda op: self.cursor.reverse_index(),
            "ST": lambda op: None,
            "NEL": lambda op: self.next_line(),
            "HTS": lambda op: self.cursor.set_tab_stop(),
            "S7C1T": lambda op: setattr(self.board, "c1_eightbit", False),
            "S8C1T": lambda op: setattr(self.board, "c1_eightbit", True),
            "ANSI_LEVEL": lambda op: self.charset.select_ansi_level(op.args[0]),
            # VT52 mode's own controls (the rest reuse the ANSI operations)
            "VT52_CUP": lambda op: self.cursor.vt52_position(*op.args),
            "VT52_IDENTIFY": lambda op: self.board.reply("\x1b/Z"),  # a VT52 emulated by a VT100
            "VT52_GRAPHICS": lambda op: self.charset.vt52_graphics(op.args[0]),
            "VT52_EXIT": lambda op: self.board.modes.set_mode(2, True, private=True),
        }

    def carriage_return_line_feed(self) -> None:
        """CR+LF as one fused token (the parser batches the pair)."""
        self.cursor.carriage_return()
        self.cursor.line_feed(print_trigger="\n")

    def next_line(self) -> None:
        """NEL — index, then carriage return: from right of the margins it returns after declining to scroll."""
        self.cursor.line_feed()
        self.cursor.carriage_return()
