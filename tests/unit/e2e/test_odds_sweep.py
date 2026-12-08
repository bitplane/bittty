"""DECSACE attribute-change extent + OSC 5/6 special colours + OSC 15/16/18 Tektronix colours."""

from bittty import Board, MemoryConnection


def _term(width=6, height=3):
    board = Board(width=width, height=height)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


# --- DECSACE --- #


def test_deccara_stream_extent_is_the_default():
    """xterm 407 powers on with DECSACE 0: a DECCARA from (1,5) to (2,6) runs to the row end."""
    board, parser, _ = _term()
    parser.feed("\x1b[1;5;2;6;1$r")
    buf = board.blitter.current_page
    assert buf.get_cell(3, 0)[0].bold is None  # before the stream start
    assert buf.get_cell(5, 0)[0].bold is True  # past the rectangle's right edge
    assert buf.get_cell(0, 1)[0].bold is True  # onto the next row


def test_decsace_stream_extent_wraps():
    board, parser, _ = _term()
    parser.feed("\x1b[1*x")  # DECSACE 1 -> stream
    assert board.blitter.attr_change_extent == "stream"
    parser.feed("\x1b[1;2;2;3;1$r")  # from (r1,c2) to the row end, then (r2,c1) to (r2,c3)
    buf = board.blitter.current_page
    assert buf.get_cell(0, 0)[0].bold is None  # before the stream start
    assert buf.get_cell(5, 0)[0].bold is True  # wrapped past the right edge
    assert buf.get_cell(0, 1)[0].bold is True  # onto the next row
    assert buf.get_cell(2, 1)[0].bold is True
    assert buf.get_cell(3, 1)[0].bold is None  # stops at the stream end


def test_a_stream_is_still_a_rectangle_and_its_left_cannot_pass_its_right():
    """xterm 407 checks the rectangle before running the stream (ScrnMarkRectangle, validRect)."""
    board, parser, _ = _term()
    parser.feed("\x1b[1;5;2;2;1$r")
    assert all(board.blitter.current_page.get_cell(x, y)[0].bold is None for x in range(6) for y in range(3))


def test_decsace_selects_rectangle_only_with_2():
    board, parser, _ = _term()
    parser.feed("\x1b[2*x")
    assert board.blitter.attr_change_extent == "rectangle"
    parser.feed("\x1b[0*x")
    assert board.blitter.attr_change_extent == "stream"


def test_decsace_survives_decstr_but_not_ris():
    """xterm 407: DECRQSS *x answers 2 after DECSTR and 0 after RIS."""
    board, parser, _ = _term()
    parser.feed("\x1b[2*x\x1b[!p")
    assert board.blitter.attr_change_extent == "rectangle"
    parser.feed("\x1bc")
    assert board.blitter.attr_change_extent == "stream"


# --- OSC special / Tektronix colours --- #


def test_osc_5_special_colour_roundtrip():
    board, parser, transport = _term()
    parser.feed("\x1b]5;0;rgb:ffff/0000/0000\x07")  # special colour 0 (bold) = red
    assert board.palette.colour("bold") == (255, 0, 0)
    parser.feed("\x1b]5;0;?\x07")
    assert transport.data[-1] == "\x1b]5;0;rgb:ffff/0000/0000\x07"


def test_osc_6_special_colour_enable():
    board, parser, _ = _term()
    parser.feed("\x1b]6;1;1\x07")  # enable special colour 1
    assert board.palette.enabled["underline"] is True
    parser.feed("\x1b]6;1;0\x07")
    assert board.palette.enabled["underline"] is False


def test_osc_15_tek_foreground():
    board, parser, _ = _term()
    parser.feed("\x1b]15;rgb:1010/2020/3030\x07")  # Tektronix foreground
    assert board.palette.roles["tek_foreground"] == (0x10, 0x20, 0x30)
    parser.feed("\x1b]115\x07")  # reset it
    assert board.palette.roles["tek_foreground"] is None
