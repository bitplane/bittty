"""Linux console fidelity: ESC ] P / ESC ] R palette, DECID, and its charset mappings."""

import pytest

from bittty import Board, KeyEvent, MemoryConnection
from bittty.present import Bell, ScrollbackCleared
from tests.unit.helpers import Recorder
from bittty.model import LINUX


def _term(**kwargs):
    board = Board(width=20, height=3, **kwargs)
    return board, board.parser


def test_linux_set_palette_entry():
    board, parser = _term(model=LINUX)
    parser.feed("\x1b]P4a0b0c0")  # set colour 4 to #a0b0c0 (no terminator)
    parser.feed("done")  # subsequent text must NOT be swallowed
    assert board.palette.colors[4] == (0xA0, 0xB0, 0xC0)
    assert board.blitter.current_page.get_line_text(0).startswith("done")


def test_linux_set_palette_split_across_feeds():
    board, parser = _term(model=LINUX)
    # Feed the sequence one byte at a time to exercise the wait-for-more path.
    for ch in "\x1b]P1ffffff":
        parser.feed(ch)
    parser.feed("X")
    assert board.palette.colors[1] == (255, 255, 255)
    assert board.blitter.current_page.get_line_text(0).startswith("X")


def test_linux_reset_palette():
    board, parser = _term(model=LINUX)
    parser.feed("\x1b]P200ff00")  # recolour entry 2
    assert board.palette.colors[2] == (0x00, 0xFF, 0x00)
    parser.feed("\x1b]R")  # reset the whole palette
    assert board.palette.colors[2] == (0, 170, 0)  # VGA green restored


def test_decid_answers_like_primary_da():
    board, parser = _term()
    transport = MemoryConnection()
    board.host.attach(transport)
    parser.feed("\x1bZ")  # DECID
    assert transport.data == ["\033[?62;1;2;4;6;7;8;9;15;18;21;22;23c"]  # bittty's DA1


def test_linux_recognises_the_ibm_pc_charset_designator():
    board, parser = _term(model=LINUX)
    parser.feed("\x1b(U")  # designate G0 -> IBM PC ROM
    assert board.charset.g_sets[0] == "U"


def test_the_palette_sets_the_default_text_colours():
    """VGA text has no colours but its palette's: default text is attribute 7 on 0 (vc_def_color),
    so ESC ] P changing entry 7 or 0 changes the default foreground or background."""
    board = Board(width=10, height=2, model=LINUX)
    board.feed_host_data(b"\x1b]P7ff0000\x1b]P0000080")
    assert (board.palette.foreground, board.palette.background) == ((255, 0, 0), (0, 0, 128))


def _line(board):
    return board.blitter.current_page.get_line_text(0)


@pytest.mark.parametrize("before", ["", "\x1b)B\x1bc", "\x1b)B\x1b8"])
def test_g1_holds_the_consoles_line_drawing_from_power_on(before):
    """vt.c, reset_terminal: G1 is GRAF_MAP, so a bare SO draws lines; RIS and DECRC unsaved put it back."""
    board, parser = _term(model=LINUX)
    parser.feed(before + "\x0eqx\x0f-")
    assert _line(board).startswith("─│-")


def test_the_consoles_own_graphics():
    """consolemap.c, GRAF_MAP: arrows over + , - ., a block over 0, a no-break space over _, control
    pictures over b-e and i, and a light shade over h."""
    board, parser = _term(model=LINUX)
    parser.feed("\x1b)0\x0e+,-.0_`abcdefghi\x0f")
    assert _line(board).startswith("→←↑↓█\xa0◆▒␉␌␍␊\xb0\xb1░␋")


def test_the_console_knows_no_uk_set():
    """vt.c, vc_setGx: only 0, B, U and K designate; ESC ( A leaves G0 as it was."""
    board, parser = _term(model=LINUX)
    parser.feed("\x1b(A#")
    assert _line(board).startswith("#")


def _linux(text, height=6):
    board = Board(width=20, height=height, model=LINUX)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    board.feed_host_data(text.encode())
    return board, wire, recorder


def _rows(board):
    return [board.blitter.current_page.get_line_text(row).rstrip() for row in range(board.blitter.rows)]


def test_the_dec_status_reports_answer_as_the_ansi_ones():
    """vt.c csi_DEC: CSI ? 5 n and ? 6 n answer as CSI 5 n and 6 n."""
    _, wire, _ = _linux("\x1b[2;3H\x1b[?5n\x1b[?6n")
    assert wire.data == ["\x1b[0n", "\x1b[2;3R"]


def test_ris_keeps_the_palette():
    """reset_terminal leaves the VGA's palette, which ESC ] R resets (terminfo's rs1 is ESC c ESC ] R)."""
    board, _, _ = _linux("\x1b]P200ff00\x1bc")
    assert board.palette.colors[2] == (0x00, 0xFF, 0x00)


def test_ris_sets_the_bell_back():
    board, _, recorder = _linux("\x1b[10;200]\x1b[11;50]\x1bc\x07")
    assert recorder.of(Bell)[-1] == Bell(750, 125, "high")


def test_decarm_stops_the_keys_repeating():
    """csi_DEC_hl 8: the keyboard's VC_REPEAT (setterm --repeat off sends CSI ? 8 l)."""
    board, wire, _ = _linux("\x1b[?8l")
    board.display.input_key(KeyEvent("a", event_type="repeat", text="a"))
    assert wire.data == []


def test_the_alternate_screen_empties_the_scrollback():
    """enter_alt_screen clears with CSI 3 J, which flushes the scrollback (vt.c csi_J)."""
    board, _, recorder = _linux("main\x1b[?1049h")
    assert (_rows(board)[0], recorder.of(ScrollbackCleared)) == ("", [ScrollbackCleared()])
    board.feed_host_data(b"\x1b[?1049l")
    assert _rows(board)[0] == "main"


def test_bracketed_paste():
    board, wire, _ = _linux("\x1b[?2004h")
    board.display.input_paste("hi")
    assert wire.text == "\x1b[200~hi\x1b[201~"


def test_decrc_leaves_origin_mode_alone():
    """save_cur and restore_cur copy vc->state, which holds no vc_decom."""
    board, _, _ = _linux("\x1b[3;5r\x1b7\x1b[?6h\x1b8")
    assert board.modes.origin_mode


@pytest.mark.parametrize(
    ("text", "rows"),
    [
        # Above the top margin, IL still scrolls from the cursor's row to the bottom margin.
        ("a\r\nb\r\nc\r\nd\r\ne\r\nf\x1b[3;4r\x1b[1;1H\x1b[L", ["", "a", "b", "c", "e", "f"]),
        # Below the bottom margin, nothing.
        ("a\r\nb\r\nc\r\nd\r\ne\r\nf\x1b[1;3r\x1b[5;1H\x1b[L", ["a", "b", "c", "d", "e", "f"]),
        # A count reaching the bottom keeps a line: IL moves it to the bottom, DL to the cursor's row.
        ("a\r\nb\r\nc\r\nd\r\ne\r\nf\x1b[1;1H\x1b[9L", ["", "", "", "", "", "a"]),
        ("a\r\nb\r\nc\r\nd\r\ne\r\nf\x1b[2;1H\x1b[9M", ["a", "f", "", "", "", ""]),
        ("abc\x1b[1;3H\x1b[L", ["", "abc", "", "", "", ""]),
    ],
)
def test_insert_and_delete_lines_as_vt_c(text, rows):
    board, _, _ = _linux(text)
    assert _rows(board) == rows


def test_insert_lines_leaves_the_column():
    board, _, _ = _linux("abc\x1b[1;3H\x1b[LX")
    assert _rows(board)[0] == "  X"


def test_decaln_erases_with_e_and_changes_nothing_else():
    """vt.c ESC # 8: csi_J with E as the erase character; the cursor and the region stay."""
    board, _, _ = _linux("\x1b[2;5r\x1b[44m\x1b[3;4H\x1b#8")
    assert (_rows(board), board.cursor.y, board.cursor.x) == (["E" * 20] * 6, 2, 3)
    assert (board.blitter.scroll_top, board.blitter.scroll_bottom) == (1, 4)
    assert board.blitter.current_page.get_cell(0, 0)[0].bg == board.style.current.bg
