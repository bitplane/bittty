import pytest

from bittty.constants import BEL, ESC


def test_bell_character(board):
    """Test that the BEL character (0x07) processes without causing visible changes."""
    parser = board.parser
    initial_cursor = (board.cursor.x, board.cursor.y)
    initial_text = board.blitter.current_page.get_line_text(0)

    parser.feed(BEL)

    # BEL should not cause visible terminal changes
    assert (board.cursor.x, board.cursor.y) == initial_cursor
    assert board.blitter.current_page.get_line_text(0) == initial_text


def test_escape_to_csi_entry(board):
    """Test transition from ESCAPE to CSI_ENTRY state."""
    parser = board.parser
    parser.feed(f"{ESC}[")  # ESC then [


def test_ris_reset_terminal(board):
    """Test RIS (Reset to Initial State) sequence."""
    parser = board.parser

    # Write some content and move cursor
    parser.feed("Hello World")
    parser.feed(f"{ESC}[5;10H")  # Move cursor to 5,10
    initial_content = board.blitter.current_page.get_line_text(0)
    assert "Hello World" in initial_content
    assert board.cursor.y == 4  # 0-indexed
    assert board.cursor.x == 9  # 0-indexed

    # Send RIS
    parser.feed(f"{ESC}c")  # ESC then c

    # Should reset cursor and clear screen
    assert board.cursor.x == 0
    assert board.cursor.y == 0
    # Screen should be cleared
    cleared_content = board.blitter.current_page.get_line_text(0)
    assert cleared_content.strip() == ""


def test_ind_index(board):
    """Test IND (Index) sequence."""
    parser = board.parser
    initial_y = board.cursor.y

    parser.feed("\x1bD")  # ESC then D (IND - Index)

    # Should move cursor down one line
    assert board.cursor.y == initial_y + 1


def test_ri_reverse_index_no_scroll(board):
    """Test RI (Reverse Index) sequence without scrolling."""
    parser = board.parser

    # Move cursor down a few lines first
    parser.feed("\x1b[6H")  # Move to line 6 (1-indexed)
    assert board.cursor.y == 5  # 0-indexed

    # Send reverse index
    parser.feed("\x1bM")  # ESC then M (RI)

    # Should move cursor up one line
    assert board.cursor.y == 4


def test_ri_reverse_index_with_scroll(board):
    """Test RI (Reverse Index) sequence with scrolling."""
    parser = board.parser

    # Cursor should start at 0,0
    assert board.cursor.y == 0

    # Write some content
    parser.feed("Line 1")
    parser.feed("\r\n")
    parser.feed("Line 2")
    parser.feed("\x1b[1H")  # Move cursor to top

    # Send reverse index from top - should cause scroll
    parser.feed("\x1bM")  # ESC then M (RI)

    # Cursor should remain at top
    assert board.cursor.y == 0


def test_ri_above_scroll_region_moves_without_scrolling(board):
    parser = board.parser
    page = board.blitter.current_page
    for y in range(board.height):
        page.set(0, y, str(y % 10))
    before = [page.get_line_text(y) for y in range(board.height)]

    parser.feed("\x1b[3;6r\x1b[2;1H\x1bM")

    assert board.cursor.y == 0
    assert [page.get_line_text(y) for y in range(board.height)] == before


def test_desc_save_cursor(board):
    """Test DECSC (Save Cursor) sequence."""
    parser = board.parser

    # Move cursor to a specific position
    parser.feed("\x1b[10;20H")  # Move to line 10, column 20
    assert board.cursor.y == 9  # 0-indexed
    assert board.cursor.x == 19  # 0-indexed

    # Save cursor
    parser.feed("\x1b7")  # ESC then 7 (DECSC)

    # Move cursor elsewhere
    parser.feed("\x1b[1;1H")  # Move to top-left
    assert board.cursor.y == 0
    assert board.cursor.x == 0


def test_decrc_restore_cursor(board):
    """Test DECRC (Restore Cursor) sequence."""
    parser = board.parser

    # Move and save cursor
    parser.feed("\x1b[5;15H")  # Move to specific position
    parser.feed("\x1b7")  # Save cursor

    # Move cursor elsewhere
    parser.feed("\x1b[20;5H")  # Move to different position
    assert board.cursor.y != 4
    assert board.cursor.x != 14

    # Restore cursor
    parser.feed("\x1b8")  # ESC then 8 (DECRC)

    # Should be back at saved position
    assert board.cursor.y == 4  # 0-indexed from line 5
    assert board.cursor.x == 14  # 0-indexed from column 15


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b$B",  # ISO-2022-JP: designate JIS X 0208 to G0
        "\x1b$(D",  # designate JIS X 0212 to G0: two intermediates
        "\x1b&@",  # ISO-2022-JP: announce a revision
        "\x1b#A",  # ESC # with a final that is no line size
        "\x1b%8",  # select a coding system bittty does not know
        "\x1b Z",  # ESC SP with a final that is no conformance level
    ],
)
def test_an_escape_sequence_with_intermediates_is_consumed_whole(board, sequence):
    """ECMA-35: ESC, intermediates (SP to /), a final (0 to ~). One bittty does not know does nothing."""
    board.parser.feed(f"a{sequence}b")
    assert board.blitter.current_page.get_line_text(0).rstrip() == "ab"


def test_intermediates_cut_off_at_the_end_of_a_chunk_wait_for_their_final(board):
    board.parser.feed("a\x1b$(")
    board.parser.feed("Db")
    assert board.blitter.current_page.get_line_text(0).rstrip() == "ab"
