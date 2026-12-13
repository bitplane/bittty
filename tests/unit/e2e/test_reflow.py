"""Reflow on resize: soft-wrapped lines re-wrap to the new width.

gnome (VTE) and kitty always reflow the primary screen; bittty does under Contour's text reflow
mode (2028), on by default; xterm and the DEC terminals cut lines at the new width. The
alternate screen is never reflowed.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, GNOME, KITTY, VT510, XTERM


def _board(model=BITTTY, width=10, height=4):
    board = Board(width=width, height=height, model=model)
    board.host.attach(MemoryConnection())
    return board


def _screen(board):
    page = board.blitter.current_page
    return [page.get_line_text(y).rstrip() for y in range(page.height)], (board.cursor.y, board.cursor.x)


@pytest.mark.parametrize("model", [BITTTY, GNOME, KITTY])
def test_narrowing_rewraps(model):
    board = _board(model)
    board.feed_host_data(b"abcdefgh\r\nxy")
    board.resize(4, 4)
    assert _screen(board) == (["abcd", "efgh", "xy", ""], (2, 2))


@pytest.mark.parametrize(
    ("data", "lines"),
    [(b"abcdefghijklm\r\nxy", ["abcdefghijklm", "xy", "", ""]), (b"ab\r\ncd", ["ab", "cd", "", ""])],
    ids=["joining-what-wrapped", "keeping-hard-line-breaks"],
)
def test_widening(data, lines):
    board = _board()
    board.feed_host_data(data)
    board.resize(20, 4)
    assert _screen(board) == (lines, (1, 2))


def test_rows_that_no_longer_fit_leave_at_the_top():
    board = _board(height=3)
    board.feed_host_data(b"one\r\nabcdefgh\r\nxy")
    board.resize(4, 3)
    assert _screen(board) == (["abcd", "efgh", "xy"], (2, 2))


@pytest.mark.parametrize("model", [GNOME, KITTY])
def test_the_cursor_mid_line_keeps_its_character(model):
    board = _board(model)
    board.feed_host_data(("abcdefghij" + "klm\x1b[1;7H").encode())  # the cursor on "g"
    board.resize(4, 4)
    lines, (y, x) = _screen(board)
    assert lines == ["abcd", "efgh", "ijkl", "m"] and board.blitter.current_page.get_line_text(y)[x] == "g"


@pytest.mark.parametrize(
    ("data", "width", "cursor"),
    [(b"abcdefghij" + b"klm\x1b[1;7H", 4, (0, 3)), (b"abcdefghij" + b"klm", 20, (1, 3))],
    ids=["narrowing", "widening"],
)
def test_the_cursor_keeps_its_row_in_its_line(data, width, cursor):
    """bittty's reflow, as urxvt's: the cursor stays on the row of its line it was on, where a shell
    redrawing its prompt after the resize expects it, as on a terminal that cuts lines."""
    board = _board()
    board.feed_host_data(data)
    board.resize(width, 4)
    assert _screen(board)[1] == cursor


# bash 5.3.9 redrawing its prompt after each resize, captured from a real bash on a bittty board.
PROMPT = b"user@host:~/src/project$ "
REDRAWN = {10: b"\r\x1b[K\r" + PROMPT, 80: b"\r\x1b[K\r\x1b[A\x1b[K\r\x1b[A\x1b[K\r" + PROMPT}


def test_a_shell_redraws_its_prompt_cleanly_after_a_resize():
    board = _board(width=80, height=6)
    board.feed_host_data(b"one\r\ntwo\r\n" + PROMPT)
    board.resize(10, 6)
    board.feed_host_data(REDRAWN[10])
    assert _screen(board) == (["one", "two", "user@host:", "~/src/proj", "ect$", ""], (4, 5))
    board.resize(80, 6)
    board.feed_host_data(REDRAWN[80])
    assert _screen(board) == (["one", "two", "user@host:~/src/project$", "", "", ""], (2, 25))


def test_wide_characters_are_not_split():
    board = _board()
    board.feed_host_data("abc中def".encode())
    board.resize(4, 4)
    assert _screen(board)[0] == ["abc", "中de", "f", ""]


def test_the_rewrapped_rows_still_wrap():
    board = _board()
    board.feed_host_data(b"abcdefgh")
    board.resize(4, 4)
    board.resize(10, 4)
    assert _screen(board)[0] == ["abcdefgh", "", "", ""]


@pytest.mark.parametrize(
    ("model", "data"),
    [(XTERM, b"abcdefgh\r\nxy"), (VT510, b"abcdefgh\r\nxy"), (BITTTY, b"\x1b[?2028labcdefgh\r\nxy")],
    ids=["xterm", "vt510", "mode-2028-reset"],
)
def test_lines_are_cut_rather_than_rewrapped(model, data):
    board = _board(model)
    board.feed_host_data(data)
    board.resize(4, 4)
    assert _screen(board)[0] == ["abcd", "xy", "", ""]


def test_decrqm():
    board = _board()
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(b"\x1b[?2028$p\x1b[?2028l\x1b[?2028$p")
    assert wire.data == ["\x1b[?2028;1$y", "\x1b[?2028;2$y"]


def test_the_alternate_screen_is_cut():
    board = _board()
    board.feed_host_data(b"\x1b[?1049habcdefgh")
    board.resize(4, 4)
    assert _screen(board)[0] == ["abcd", "", "", ""]
