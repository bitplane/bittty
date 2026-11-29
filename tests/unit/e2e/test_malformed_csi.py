"""Malformed control sequences, as xterm 407 treats them.

A parameter byte after an intermediate, or a private marker after a parameter, makes the
whole control one to ignore (the DEC parser's CSI-ignore state), so `CSI - 1 A` is not
CUU -1. A parameter is ASCII digits: another script's digits are not a number, and the
parameter takes its default. Captured with a cursor report after each, from row 5, column 5.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import XTERM
from bittty.style import Color


@pytest.mark.parametrize(
    ("sequence", "report"),
    [
        ("\x1b[-1A", "\x1b[5;5R"),  # an intermediate, then a parameter: ignored, not up -1
        ("\x1b[+3C", "\x1b[5;5R"),
        ("\x1b[5;-1H", "\x1b[5;5R"),
        ("\x1b[2 3C", "\x1b[5;5R"),
        ("\x1b[3?C", "\x1b[5;5R"),  # a private marker after a parameter
        ("\x1b[3<C", "\x1b[5;5R"),
        ("\x1b[2;3-H", "\x1b[5;5R"),  # CSI Ps ; Ps - H is no control
        ("\x1b[٣C", "\x1b[5;6R"),  # ARABIC-INDIC DIGIT THREE is no number: CUF's default
    ],
)
def test_the_cursor_stays_put(sequence, report):
    board = Board(width=40, height=12, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f"\x1b[5;5H{sequence}\x1b[6n".encode())
    assert wire.data == [report]


def test_sgr_numbers_are_ascii():
    board = Board(model=XTERM)
    board.feed_host_data("\x1b[٣١m".encode())  # not SGR 31
    assert board.style.current.fg != Color("indexed", 1)
