"""Linux console fidelity: ESC ] P / ESC ] R palette, DECID, and its charset mappings."""

import pytest

from bittty import Board, MemoryConnection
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
