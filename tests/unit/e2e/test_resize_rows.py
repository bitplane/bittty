"""Fewer rows, and more: what leaves the screen, and what comes back.

xterm 407, shrunk under a shell's prompt (`seq 3000`, then 24 rows to 18), keeps the prompt
and the rows above it: rows leave at the top into history, as many as keep the cursor's row
on the screen, and the rest are cut below the cursor. A terminal that reflows does the same.
Grown again (24 to 22 to 24) it shows what it showed before: history comes back down onto
the top of the screen, and the prompt moves down with the rows under it.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, XTERM
from bittty.present import RowsScrolledOff
from bittty.terminals import Terminal
from bittty.terminals.scrollback import MemoryScrollback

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


def _kept(height=4, width=10):
    board = Board(width=width, height=height, model=XTERM)
    board.host.attach(MemoryConnection())
    terminal = Terminal(board, MemoryScrollback())
    terminal.attach()
    return board, terminal


def test_more_rows_bring_history_back_down_and_the_cursor_with_its_rows():
    board, terminal = _kept()
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\n5\r\n$ ")
    board.resize(10, 6)
    assert _screen(board) == (["1", "2", "3", "4", "5", "$"], (5, 2))
    assert terminal.scrollback.end == terminal.scrollback.first


@pytest.mark.parametrize("model", [XTERM, BITTTY], ids=["xterm", "bittty"])
def test_fewer_rows_then_as_many_again_show_what_was_shown(model):
    board = Board(width=10, height=4, model=model)
    board.host.attach(MemoryConnection())
    Terminal(board, MemoryScrollback()).attach()
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\n5\r\n$ ")
    before = _screen(board)
    board.resize(10, 2)
    board.resize(10, 4)
    assert _screen(board) == before


def test_only_whole_lines_come_back():
    board, terminal = _kept(width=4)
    board.feed_host_data(b"abcdefgh\r\n1\r\n2\r\n3\r\n4")  # "abcdefgh" wrapped across two rows of history
    board.resize(4, 5)
    assert _screen(board) == (["1", "2", "3", "4", ""], (3, 1))  # one free row: no room for its two
    assert terminal.scrollback.line(terminal.scrollback.end - 1).text == "abcdefgh"


def test_the_head_of_a_line_still_arriving_comes_back_joined_to_its_tail():
    board, terminal = _kept(height=2, width=5)
    board.feed_host_data(b"x\r\nabcdefghijkl")
    assert terminal.scrollback.open
    board.resize(5, 4)
    assert _screen(board) == (["x", "abcde", "fghij", "kl"], (3, 2))
    assert [board.blitter.current_page.is_line_wrapped(y) for y in range(4)] == [False, True, True, False]
    assert not terminal.scrollback.open


def test_rows_come_back_only_into_blank_rows_below_the_cursor():
    board, terminal = _kept()
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\n5\r\n6\x1b[1;1H")
    board.resize(10, 5)
    assert _screen(board) == (["2", "3", "4", "5", "6"], (1, 0))


def test_the_alternate_screen_brings_nothing_back():
    board, terminal = _kept()
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\n5\x1b[?1049h\x1b[Hx")
    board.resize(10, 6)
    assert _screen(board) == (["x", "", "", "", "", ""], (0, 1))
    assert len(terminal.scrollback.width(10)) == 1


def test_a_view_on_rows_that_came_back_returns_to_the_screen():
    board, terminal = _kept()
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\n5\r\n$ ")
    terminal.scroll_view(-2)
    board.resize(10, 6)
    assert terminal.view_offset() == 0
