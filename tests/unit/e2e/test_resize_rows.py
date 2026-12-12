"""Fewer rows: what leaves the screen.

xterm 407, shrunk under a shell's prompt (`seq 3000`, then 24 rows to 18), keeps the prompt
and the rows above it: rows leave at the top into history, as many as keep the cursor's row
on the screen, and the rest are cut below the cursor. A terminal that reflows does the same.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, XTERM
from bittty.present import RowsScrolledOff

from tests.unit.helpers import Recorder


def _board(model, height=4):
    board = Board(width=10, height=height, model=model)
    board.host.attach(MemoryConnection())
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    return board, recorder


def _screen(board):
    page = board.blitter.current_page
    return [page.get_line_text(y).rstrip() for y in range(page.height)], (board.cursor.y, board.cursor.x)


def _history(recorder):
    return [
        "".join(char for _, char in line.cells).rstrip()
        for event in recorder.of(RowsScrolledOff)
        for line in event.lines
    ]


@pytest.mark.parametrize("model", [XTERM, BITTTY], ids=["xterm", "bittty"])
def test_rows_leave_at_the_top_to_keep_the_cursors_row(model):
    board, recorder = _board(model)
    board.feed_host_data(b"1\r\n2\r\n3\r\n$ ")
    board.resize(10, 2)
    assert _screen(board) == (["3", "$"], (1, 2))
    assert _history(recorder) == ["1", "2"]


@pytest.mark.parametrize("model", [XTERM, BITTTY], ids=["xterm", "bittty"])
def test_rows_below_the_cursor_are_cut_first(model):
    board, recorder = _board(model)
    board.feed_host_data(b"1\r\n$ \x1b[4;1Hlow\x1b[2;3H")
    board.resize(10, 3)
    assert _screen(board) == (["1", "$", ""], (1, 2))
    assert _history(recorder) == []


def test_the_alternate_screen_keeps_the_cursors_row_and_sends_nothing_to_history():
    board, recorder = _board(XTERM)
    board.feed_host_data(b"\x1b[?1049h1\r\n2\r\n3\r\n4")
    board.resize(10, 2)
    assert _screen(board) == (["3", "4"], (1, 1))
    assert _history(recorder) == []
