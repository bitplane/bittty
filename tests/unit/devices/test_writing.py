import pytest

from bittty import Board
from bittty.style import parse_sgr_sequence

RED = parse_sgr_sequence("\x1b[31m")


def test_without_autowrap_the_last_column_takes_each_character():
    board = Board(width=5, height=5)
    board.modes.auto_wrap = False
    board.cursor.x = 4
    board.cursor.y = 0
    board.blitter.write_text("a")
    assert board.cursor.display_x == 4
    board.blitter.write_text("b")
    assert board.cursor.display_x == 4
    assert board.blitter.current_page.get_line_text(0) == "    b"


def test_without_autowrap_a_cursor_past_the_edge_writes_the_last_column():
    board = Board(width=5, height=5)
    board.modes.auto_wrap = False
    board.cursor.x = 5  # Set cursor beyond width
    board.cursor.y = 0
    board.blitter.write_text("X")
    assert board.cursor.display_x == 4  # Should be clamped to width - 1
    assert board.blitter.current_page.get_line_text(0) == "    X"


@pytest.mark.parametrize(
    ("width", "insert", "before", "x", "after"),
    [
        (10, False, "", 0, "X         "),
        (10, False, "12345", 0, "X2345     "),
        (10, False, "12345", 2, "12X45     "),
        (10, False, "abc", 3, "abcX      "),
        (10, False, "0123456789", 5, "01234X6789"),
        (10, False, "abc", 5, "abc  X    "),
        (10, True, "", 0, "X         "),
        (10, True, "0123456789", 0, "X012345678"),
        (10, True, "12345", 2, "12X345    "),
        (10, True, "0123456789", 5, "01234X5678"),
        (10, True, "012345678", 9, "012345678X"),
        (10, True, "abc", 5, "abc  X    "),
        (5, True, "12345", 2, "12X34"),
    ],
    ids=[
        "overwrite-empty-line",
        "overwrite-at-start",
        "overwrite-in-text",
        "overwrite-just-past-text",
        "overwrite-in-middle",
        "overwrite-beyond-text",
        "insert-into-empty-line",
        "insert-at-start",
        "insert-in-text",
        "insert-in-middle",
        "insert-at-last-column",
        "insert-beyond-text",
        "insert-pushes-off-the-edge",
    ],
)
def test_a_styled_character_overwrites_or_inserts_at_the_cursor(width, insert, before, x, after):
    board = Board(width=width, height=5)
    board.modes.insert_mode = insert
    board.blitter.current_page.set(0, 0, before)
    board.cursor.x = x
    board.cursor.y = 0
    board.parser.feed("\x1b[31mX")
    assert board.blitter.current_page.get_line_text(0) == after
    assert board.blitter.current_page.get_cell(x, 0) == (RED, "X")


def test_long_print_run_wraps_across_lines():
    """A single PRINT run longer than the width wraps instead of truncating."""
    board = Board(width=10, height=5)
    board.parser.feed("A" * 25)

    page = board.blitter.current_page
    assert page.get_line_text(0) == "A" * 10
    assert page.get_line_text(1) == "A" * 10
    assert page.get_line_text(2) == "A" * 5 + " " * 5
    assert board.cursor.y == 2
    assert board.cursor.x == 5


def test_long_print_run_scrolls_at_the_bottom():
    """Wrapping a long run on the last line scrolls the screen."""
    board = Board(width=10, height=3)
    board.cursor.y = 2
    board.parser.feed("B" * 15)

    page = board.blitter.current_page
    assert page.get_line_text(1) == "B" * 10
    assert page.get_line_text(2) == "B" * 5 + " " * 5
    assert board.cursor.y == 2


def test_long_print_run_without_autowrap_clips_to_last_column():
    """With autowrap off, overflow collapses into the last column (last char wins)."""
    board = Board(width=5, height=3)
    board.modes.auto_wrap = False
    board.parser.feed("abcdefgh")

    page = board.blitter.current_page
    assert page.get_line_text(0) == "abcdh"
    assert page.get_line_text(1).strip() == ""
    assert board.cursor.display_x == 4
