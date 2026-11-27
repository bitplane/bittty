from bittty import Board
from bittty.constants import ESC


def test_csi_cup_cursor_position(board: Board):
    """Test CSI H (CUP - Cursor Position) with parameters."""
    parser = board.parser
    parser.feed(f"{ESC}[10;20H")  # ESC[10;20H -> move to row 10, col 20
    assert board.cursor.x == 19  # 0-based
    assert board.cursor.y == 9  # 0-based


def test_csi_cup_cursor_position_no_params(board: Board):
    """Test CSI H (CUP) with no parameters (defaults to 1;1)."""
    parser = board.parser
    parser.feed(f"{ESC}[H")  # ESC[H -> move to row 1, col 1
    assert board.cursor.x == 0
    assert board.cursor.y == 0


def test_csi_cuu_cursor_up(board: Board):
    """Test CSI A (CUU - Cursor Up) with parameter."""
    parser = board.parser
    board.cursor.y = 10
    parser.feed(f"{ESC}[5A")  # ESC[5A -> move up 5 rows
    assert board.cursor.y == 5


def test_csi_cuu_cursor_up_no_param(board: Board):
    """Test CSI A (CUU) with no parameter (defaults to 1)."""
    parser = board.parser
    board.cursor.y = 10
    parser.feed(f"{ESC}[A")  # ESC[A -> move up 1 row
    assert board.cursor.y == 9


def test_csi_cud_cursor_down(board: Board):
    """Test CSI B (CUD - Cursor Down) with parameter."""
    parser = board.parser
    board.cursor.y = 10
    parser.feed(f"{ESC}[5B")  # ESC[5B -> move down 5 rows
    assert board.cursor.y == 15


def test_csi_cuf_cursor_forward(board: Board):
    """Test CSI C (CUF - Cursor Forward) with parameter."""
    parser = board.parser
    board.cursor.x = 10
    parser.feed("\x1b[5C")  # ESC[5C -> move forward 5 columns
    assert board.cursor.x == 15


def test_csi_cub_cursor_backward(board: Board):
    """Test CSI D (CUB - Cursor Backward) with parameter."""
    parser = board.parser
    board.cursor.x = 10
    parser.feed("\x1b[5D")  # ESC[5D -> move backward 5 columns
    assert board.cursor.x == 5


def test_csi_ed_erase_in_display(board: Board):
    """Test CSI J (ED - Erase in Display) with parameter."""
    parser = board.parser
    board.blitter.write_text("text")
    parser.feed("\x1b[2J")  # ESC[2J -> clear entire screen
    content = "".join("".join(char for _, char in line) for line in board.get_content())
    assert content.strip() == ""
    # ED 2 erases without moving the cursor (xterm behaviour).
    assert board.cursor.x == 4
    assert board.cursor.y == 0


def test_csi_el_erase_in_line(board: Board):
    """Test CSI K (EL - Erase in Line) with parameter."""
    parser = board.parser
    board.blitter.write_text("some text")
    board.cursor.x = 4
    parser.feed("\x1b[0K")  # ESC[0K -> clear from cursor to end of line
    line = "".join(char for _, char in board.blitter.current_page.get_content()[0])
    assert line.startswith("some")
    assert line.strip() == "some"


def test_csi_ich_insert_characters(board: Board):
    """Test CSI @ (ICH - Insert Characters) with parameter."""
    parser = board.parser
    board.blitter.write_text("abcdef")
    board.cursor.x = 2
    parser.feed("\x1b[3@")  # ESC[3@ -> insert 3 spaces
    line = "".join(char for _, char in board.blitter.current_page.get_content()[0])
    assert line.startswith("ab   cde")


def test_csi_dch_delete_characters(board: Board):
    """Test CSI P (DCH - Delete Characters) with parameter."""
    parser = board.parser
    board.blitter.write_text("abcdef")
    board.cursor.x = 2
    parser.feed("\x1b[2P")  # ESC[2P -> delete 2 characters
    line = "".join(char for _, char in board.blitter.current_page.get_content()[0])
    assert line.startswith("abef")


def test_csi_il_insert_lines(board: Board):
    """Test CSI L (IL - Insert Lines) with parameter."""
    parser = board.parser
    board.blitter.write_text("line 1")
    board.cursor.line_feed()
    board.blitter.write_text("line 2")
    board.cursor.y = 0
    parser.feed("\x1b[2L")  # ESC[2L -> insert 2 lines
    content = board.get_content()
    assert "".join(char for _, char in content[0]).isspace()
    assert "".join(char for _, char in content[1]).isspace()
    assert "".join(char for _, char in content[2]).strip() == "line 1"


def test_csi_dl_delete_lines(board: Board):
    """Test CSI M (DL - Delete Lines) with parameter."""
    parser = board.parser
    board.blitter.write_text("line 1")
    board.cursor.line_feed()
    board.blitter.write_text("line 2")
    board.cursor.line_feed()
    board.blitter.write_text("line 3")
    board.cursor.y = 0
    parser.feed("\x1b[2M")  # ESC[2M -> delete 2 lines
    content = board.get_content()
    assert "".join(char for _, char in content[0]).strip() == "line 3"


def test_csi_su_scroll_up(board: Board):
    """Test CSI S (SU - Scroll Up) with parameter."""
    parser = board.parser
    board.blitter.write_text("line 1")
    parser.feed("\x1b[1S")  # ESC[1S -> scroll up 1 line
    content = board.get_content()
    assert "".join(char for _, char in content[0]).isspace()


def test_csi_sd_scroll_down(board: Board):
    """Test CSI T (SD - Scroll Down) with parameter."""
    parser = board.parser
    board.blitter.write_text("line 1")
    board.cursor.line_feed()
    board.blitter.write_text("line 2")
    parser.feed("\x1b[1T")  # ESC[1T -> scroll down 1 line
    content = board.get_content()
    assert "".join(char for _, char in content[0]).isspace()
    assert "".join(char for _, char in content[1]).strip() == "line 1"


def test_csi_decstbm_set_scroll_region(board: Board):
    """Test CSI r (DECSTBM - Set Top and Bottom Margins) with parameters."""
    parser = board.parser
    parser.feed("\x1b[5;15r")  # ESC[5;15r -> set scroll region from row 5 to 15
    assert board.blitter.scroll_top == 4
    assert board.blitter.scroll_bottom == 14


def test_csi_cha_cursor_horizontal_absolute(board: Board):
    """Test CSI G (CHA - Cursor Horizontal Absolute) with parameter."""
    parser = board.parser
    parser.feed("\x1b[10G")  # ESC[10G -> move cursor to column 10
    assert board.cursor.x == 9  # 0-based


def test_csi_vpa_vertical_position_absolute(board: Board):
    """Test CSI d (VPA - Vertical Position Absolute) with parameter."""
    parser = board.parser
    parser.feed("\x1b[5d")  # ESC[5d -> move cursor to row 5
    assert board.cursor.y == 4  # 0-based


def test_csi_ech_erase_character(board: Board):
    """Test CSI X (ECH - Erase Character)."""
    parser = board.parser
    board.blitter.write_text("before-text-after")
    board.cursor.x = 7
    parser.feed("\x1b[4X")  # Erase 4 characters
    line = "".join(char for _, char in board.blitter.current_page.get_content()[0])
    assert "before-    -after" in line


def test_csi_ech_erase_character_preserves_background_color(board: Board):
    """Test CSI X (ECH - Erase Character) preserves background color."""
    from bittty.style import parse_sgr_sequence

    parser = board.parser
    # Set background color to green and write some text
    parser.feed("\x1b[42mHELLO")  # Green background
    board.cursor.x = 1  # Position at 'E'
    parser.feed("\x1b[3X")  # Erase 3 characters (ELL)

    # Check that erased characters have green background
    row = board.blitter.current_page.get_content()[0]
    assert row[0] == (parse_sgr_sequence("\x1b[42m"), "H")  # Original H with green background
    assert row[1] == (parse_sgr_sequence("\x1b[42m"), " ")  # Erased E becomes space with green background
    assert row[2] == (parse_sgr_sequence("\x1b[42m"), " ")  # Erased L becomes space with green background
    assert row[3] == (parse_sgr_sequence("\x1b[42m"), " ")  # Erased L becomes space with green background
    assert row[4] == (parse_sgr_sequence("\x1b[42m"), "O")  # Original O with green background


def test_csi_decsc_and_decrc_save_restore_cursor(board: Board):
    """Test CSI s (DECSC) and CSI u (DECRC) for saving and restoring cursor."""
    parser = board.parser
    board.cursor.x = 15
    board.cursor.y = 10
    parser.feed("\x1b[s")  # Save cursor
    board.cursor.x = 0
    board.cursor.y = 0
    parser.feed("\x1b[u")  # Restore cursor
    assert board.cursor.x == 15
    assert board.cursor.y == 10


def test_csi_truly_unhandled_sequences(board: Board):
    """Test that truly unhandled CSI sequences are consumed and do not crash."""
    parser = board.parser

    unhandled_sequences = [
        "\x1b[1p",  # Device status queries
        "\x1b[2t",  # Window operations
        "\x1b[3^",  # Privacy Message
        "\x1b[6n",  # Device Status Report / Cursor Position Report
        "\x1b[c",  # Device Attributes
    ]

    for seq in unhandled_sequences:
        board.blitter.write_text("before")
        parser.feed(seq)
        board.blitter.write_text("after")
        line = "".join(char for _, char in board.blitter.current_page.get_content()[0])
        assert "beforeafter" in line.strip()
        board.blitter.clear_screen(2)  # Clear screen for next test


def test_csi_ech_does_not_move_the_cursor(board: Board):
    """ECH erases in place; the cursor must not advance."""
    parser = board.parser
    board.blitter.write_text("abcdefgh")
    board.cursor.x = 2
    parser.feed("\x1b[3X")
    assert board.blitter.current_page.get_line_text(0).startswith("ab   fgh")
    assert board.cursor.x == 2
