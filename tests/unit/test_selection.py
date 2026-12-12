"""The selection: what a human marks over history and the screen, and the text it copies."""

import pytest

from bittty import Board, MemoryConnection
from bittty.terminals import Terminal
from bittty.terminals.scrollback import MemoryScrollback
from bittty.terminals.selection import CELL, LINE, WORD, Selection

# What xterm 407 copied, driven headless through XTest at 20x6 with Ubuntu's app-defaults charClass:
# (press, release) cells for a drag, or the cell clicked twice (WORD) or three times (LINE).
SCREEN = b"hello world\r\nabcdefghijklmnopqrstuvwxyz0123\r\nfoo/bar.txt  x-y--z"
XTERM = [
    ((0, 0), (0, 19), CELL, "hello world\n"),
    ((0, 0), (1, 0), CELL, "hello world\n"),
    ((1, 0), (2, 9), CELL, "abcdefghijklmnopqrstuvwxyz012"),
    ((0, 6), (3, 2), CELL, "world\nabcdefghijklmnopqrstuvwxyz0123\nfo"),
    ((0, 14), (1, 3), CELL, "abc"),
    ((3, 5), None, WORD, "foo/bar.txt"),
    ((3, 16), None, WORD, "x-y--z"),
    ((3, 11), None, WORD, "  "),
    ((0, 15), None, WORD, ""),
    ((2, 2), None, WORD, "abcdefghijklmnopqrstuvwxyz0123"),
    ((3, 13), (3, 16), WORD, "x-y--z"),
    ((2, 3), None, LINE, "abcdefghijklmnopqrstuvwxyz0123\n"),
    ((0, 3), None, LINE, "hello world\n"),
    ((0, 3), (3, 1), LINE, "hello world\nabcdefghijklmnopqrstuvwxyz0123\nfoo/bar.txt  x-y--z\n"),
]


def _terminal(width=20, height=6, scrollback=None):
    board = Board(width=width, height=height)
    board.host.attach(MemoryConnection())
    terminal = Terminal(board, MemoryScrollback() if scrollback is None else scrollback)
    terminal.attach()
    return board, terminal


@pytest.mark.parametrize("anchor, head, unit, text", XTERM)
def test_text_comes_out_as_xterm_copies_it(anchor, head, unit, text):
    board, terminal = _terminal()
    board.feed_host_data(SCREEN)
    terminal.select(anchor, head, unit)
    assert terminal.selected_text() == text


@pytest.mark.parametrize("anchor, head, unit, text", XTERM)
def test_text_scrolled_into_history_comes_out_the_same(anchor, head, unit, text):
    board, terminal = _terminal()
    board.feed_host_data(b"\r\n" * 6 + SCREEN + b"\r\n" * 8)  # a row keeps its number: SCREEN starts on row 6
    assert len(terminal.scrollback.width(20)) > 10
    terminal.select((anchor[0] + 6, anchor[1]), head and (head[0] + 6, head[1]), unit)
    assert terminal.selected_text() == text


def test_the_selection_stays_on_its_text_as_the_screen_scrolls_into_history():
    board, terminal = _terminal()
    board.feed_host_data(SCREEN)
    terminal.select((3, 5), unit=WORD)
    board.feed_host_data(b"\r\nmore\r\n" * 5)
    assert terminal.selected_text() == "foo/bar.txt"


def test_a_line_still_arriving_joins_its_head_in_history_to_its_tail_on_the_screen():
    board, terminal = _terminal(width=10, height=2)
    board.feed_host_data(b"x\r\nabcdefghijklmnopqrstuvwxy")
    assert terminal.scrollback.open
    terminal.select((2, 6), unit=WORD)
    assert terminal.selected_text() == "abcdefghijklmnopqrstuvwxy"
    terminal.select((3, 0), unit=LINE)
    assert terminal.selected_text() == "abcdefghijklmnopqrstuvwxy\n"


def test_the_selection_stays_on_its_text_as_history_is_forgotten():
    board, terminal = _terminal(height=3, scrollback=MemoryScrollback(20))
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\nfoo bar\r\n")
    terminal.select((4, 4), unit=WORD)
    board.feed_host_data(b"5\r\n6\r\n7\r\n8\r\n9\r\n")
    assert terminal.scrollback.first > 0
    assert terminal.selected_text() == "bar"


def test_a_selection_whose_rows_are_all_forgotten_is_gone():
    board, terminal = _terminal(height=2, scrollback=MemoryScrollback(4))
    board.feed_host_data(b"1\r\n2\r\n")
    terminal.select((0, 0), (0, 1))
    board.feed_host_data(b"3\r\n4\r\n5\r\n6\r\n")
    assert terminal.selection is None


def test_a_selection_partly_forgotten_keeps_what_is_left():
    selection = Selection((1, 3), (4, 2), 20).moved(-2)
    assert (selection.start, selection.end) == ((0, 0), (2, 2))


def test_ed_3_clears_the_selection():
    board, terminal = _terminal()
    board.feed_host_data(SCREEN)
    terminal.select((0, 0), (0, 5))
    board.feed_host_data(b"\x1b[3J")
    assert terminal.selection is None


def test_a_change_of_width_clears_the_selection():
    board, terminal = _terminal()
    board.feed_host_data(SCREEN)
    terminal.select((0, 0), (0, 5))
    board.display.resize(30, 6)
    assert terminal.selection is None
    assert terminal.selected_text() == ""


def test_a_block_copies_each_rows_columns_trimmed():
    board, terminal = _terminal()
    board.feed_host_data(SCREEN)
    terminal.select((3, 5), (0, 2), block=True)
    assert terminal.selected_text() == "llo\ncde\nwxy\no/b"


@pytest.mark.parametrize(
    "block, spans",
    [(False, [None, (3, 20), (0, 20), (0, 5), None]), (True, [None, (3, 5), (3, 5), (3, 5), None])],
    ids=["stream", "block"],
)
def test_a_venue_highlights_the_columns_a_row_has_selected(block, spans):
    board, terminal = _terminal()
    terminal.select((1, 3), (3, 5), block=block)
    assert [terminal.selection.span(row) for row in range(5)] == spans


def test_a_click_selects_nothing():
    board, terminal = _terminal()
    board.feed_host_data(SCREEN)
    terminal.select((0, 2))
    assert terminal.selection.span(0) is None
    assert terminal.selected_text() == ""


def test_selecting_into_a_wide_glyph_takes_all_of_it():
    board, terminal = _terminal()
    board.feed_host_data("漢字abc".encode())
    terminal.select((0, 1), (0, 4))
    assert terminal.selected_text() == "漢字"
    terminal.select((0, 1), unit=WORD)
    assert terminal.selected_text() == "漢字abc"
    assert terminal.selection.span(0) == (0, 7)


def test_on_a_double_width_line_a_cell_is_two_columns():
    board, terminal = _terminal()
    board.feed_host_data(b"\x1b#6abc def")
    terminal.select((0, 2), (0, 4))
    assert terminal.selected_text() == "b"
    terminal.select((0, 9), unit=WORD)
    assert terminal.selection.span(0) == (8, 14)
    assert terminal.selected_text() == "def"


def test_without_word_characters_punctuation_breaks_words_and_a_run_of_one_is_a_word():
    board, terminal = _terminal()
    terminal.word_characters = ""
    board.feed_host_data(SCREEN)
    terminal.select((3, 5), unit=WORD)
    assert terminal.selected_text() == "bar"
    terminal.select((3, 16), unit=WORD)
    assert terminal.selected_text() == "--"


def test_a_terminal_without_a_store_selects_over_the_screen():
    board = Board(width=20, height=6)
    board.host.attach(MemoryConnection())
    terminal = Terminal(board)
    terminal.attach()
    board.feed_host_data(SCREEN)
    terminal.select((1, 0), (2, 3))
    assert terminal.selected_text() == "abcdefghijklmnopqrstuvw"
