"""xterm's Tektronix 4014 mode (DECTEK, mode 38): a second terminal behind the first, with its own
grammar, that draws on a storage tube. The ENQ answers were captured from xterm 407, each case in an
xterm of its own; the status byte and the alpha cursor's address show where every movement left it."""

import pytest

from bittty import Board, KeyEvent, MemoryConnection
from bittty.model import BITTTY, VT220, XTERM
from bittty.present import Bell, TekModeChanged, TitleChanged
from bittty.tek import Lettering, Vector
from tests.unit.helpers import Recorder

E, GS, US, RS, FS = "\x1b", "\x1d", "\x1f", "\x1e", "\x1c"
ENQ, VT_MODE, PAGE = E + "\x05", E + "\x03", E + "\x0c"


def addr(x, y):
    """A 4014 address: high y, low y, high x, low x."""
    return chr(0x20 | y >> 7 & 31) + chr(0x60 | y >> 2 & 31) + chr(0x20 | x >> 7 & 31) + chr(0x40 | x >> 2 & 31)


def addr12(x, y):
    """The 12-bit form, its extra byte after the high y."""
    extra = (y & 3) << 2 | x & 3
    return (
        chr(0x20 | y >> 7 & 31)
        + chr(0x60 | extra)
        + chr(0x60 | y >> 2 & 31)
        + chr(0x20 | x >> 7 & 31)
        + chr(0x40 | x >> 2 & 31)
    )


def _board(model=XTERM):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    return board, wire, recorder


def _tek(body, model=XTERM):
    board, wire, recorder = _board(model)
    board.feed_host_data(("\x1b[?38h" + body).encode())
    return board, wire, recorder


@pytest.mark.parametrize(
    ("body", "answer"),
    [
        ("", "4  7,"),  # power on: the top left of the first line, large characters
        ("AB", "4 <7,"),
        ("AB \b", "4 <7,"),
        (E + "9A", "4 ,7,"),  # the four character sizes
        (E + ":A", "4 (7,"),
        (E + ";A", "4 '7,"),
        ("AB\r", "4  7,"),
        ("AB\n", "4 <66"),
        ("\x0b", "60   "),  # up from the top: the second margin, at the bottom
        ("\n" * 35, "60 7,"),  # down from the bottom: the second margin, at the top
        ("\n" * 70, "4  7,"),
        ("X" * 75, "4 .66"),  # 74 to a line
        ("\b", "6?>  "),
        ("\t", "4 .7,"),
        (GS + addr(1000, 2000) + US, "4':/4"),
        (GS + addr(1000, 2000) + addr(1200, 1500) + US, "4),+7"),
        (GS + addr12(1001, 2003) + US, "4':/4"),  # the answer is in 10 bits
        (GS + addr(1000, 2000) + chr(0x20 | 5) + chr(0x40 | 3) + US, "4'#%4"),  # bytes left out keep their value
        (FS + addr(100, 200) + US, "4 9!2"),
        (E + FS + "J" + addr(300, 400) + US, '4"+#$'),  # the intensity byte first
        (RS + "P" + "D" * 3 + "A" * 2 + "F" + US, "4  7-"),
        (RS + " " + "E" * 4 + US, "4 !7-"),
        ("AB" + PAGE, "4  7,"),
        (E + ";" + PAGE, "4  7,"),
        (E + "\x18" + "ABC", "4  7,"),  # bypass: the text goes unprinted
        (E + "\n" + "A", "4  7,"),  # ESC LF is nothing, and the A after it ends the escape
        (GS + addr(1000, 2000) + ENQ + US, "4':/44':/4"),
    ],
)
def test_enq_answers_the_status_and_where_the_cursor_is(body, answer):
    _, wire, _ = _tek(body + ENQ + VT_MODE)
    assert "".join(wire.data) == answer


def test_esc_etx_goes_back_to_the_vt_grammar_mid_read():
    _, wire, recorder = _tek("hello" + VT_MODE + "\x1b[5n\x1b[?38$p")
    assert wire.data == ["\x1b[0n", "\x1b[?38;2$y"]  # back in VT mode, so mode 38 reads reset
    assert recorder.of(TekModeChanged) == [TekModeChanged(True), TekModeChanged(False)]


def test_the_text_screen_is_left_as_it_was():
    board, _, _ = _board()
    board.feed_host_data(b"text\x1b[?38hTEK\x1b\x03more")
    assert board.capture_text().splitlines()[0] == "textmore"


def test_a_terminal_without_it_has_no_mode_38():
    board, wire, recorder = _tek("hello\x1b[?38$p", VT220)
    assert wire.data == ["\x1b[?38;0$y"] and not recorder.of(TekModeChanged)
    assert board.capture_text().startswith("hello")


@pytest.mark.parametrize("model", [XTERM, BITTTY])
def test_text_and_vectors_stay_on_the_tube(model):
    board, _, _ = _tek("AB" + GS + addr(100, 200) + addr(300, 400) + addr(500, 400) + US + "C", model)
    assert board.tek.drawn == [
        Lettering(0, 2992, 0, "AB"),
        Vector(100, 200, 300, 400, 0),  # the first address moves, the next ones draw
        Vector(300, 400, 500, 400, 0),
        Lettering(500, 400, 0, "C"),  # alpha mode writes where the beam was left
    ]


def test_line_types_and_points():
    board, _, _ = _tek(E + "a" + GS + addr(0, 0) + addr(8, 8) + E + "`" + FS + addr(40, 40))
    assert board.tek.drawn == [Vector(0, 0, 8, 8, 1), Vector(40, 40, 40, 40, 0)]


def test_gs_bel_draws_from_where_the_beam_is():
    board, _, _ = _tek(GS + "\x07" + addr(100, 100))
    assert board.tek.drawn == [Vector(0, 2992, 100, 100, 0)]


def test_incremental_plot_draws_a_step_at_a_time_with_the_pen_down():
    board, _, _ = _tek(RS + "A" + "P" + "A" * 2 + " " + "A")
    assert board.tek.drawn == [Vector(1, 2992, 2, 2992, 0), Vector(2, 2992, 3, 2992, 0)]


def test_page_wipes_the_tube():
    board, _, _ = _tek("AB" + PAGE + "C")
    assert board.tek.drawn == [Lettering(0, 2992, 0, "C")]


def test_an_address_split_across_reads_is_whole():
    board, _, _ = _tek(GS + addr(100, 200) + addr(300, 400)[:2])
    board.feed_host_data(addr(300, 400)[2:].encode())
    assert board.tek.drawn == [Vector(100, 200, 300, 400, 0)]


def test_bel_rings_and_osc_sets_the_title():
    board, _, recorder = _tek("\x07" + E + "]2;plot\x07")
    assert recorder.of(Bell) and recorder.of(TitleChanged)[-1].title == "plot"


def test_gin_answers_the_key_and_where_the_crosshair_is():
    """ESC SUB shows the crosshair; the next key goes back with its address, and the crosshair goes."""
    board, wire, _ = _tek(E + "\x1a")
    assert board.tek.gin
    board.display.input_crosshair(1000, 2000)
    board.display.input_key(KeyEvent("x", text="x"))
    board.display.input_key(KeyEvent("y", text="y"))
    assert wire.data == ["x':/4", "y"] and not board.tek.gin


def test_enq_in_gin_answers_the_crosshair_without_a_status():
    board, wire, _ = _tek(E + "\x1a")
    board.display.input_crosshair(1000, 2000)
    board.feed_host_data(ENQ.encode())
    assert wire.data == ["':/4"] and not board.tek.gin
