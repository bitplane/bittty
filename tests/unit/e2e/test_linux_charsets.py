"""The linux console's character sets, as drivers/tty/vt/vt.c and consolemap.c read them.

The console decodes UTF-8 (vc_utf, on by default), and then no G-set applies. It reads each byte
alone through the 256-character map G0 or G1 holds when UTF-8 is off (ESC % @), and whenever it
shows controls (vc_disp_ctrl: SO, CSI 3 h, SGR 11 and 12). Which C0 controls act depends on the
same two things (vc_is_control). A code no font has is shown by its place in the font, the IBM
PC's, when the console is reading bytes; U+F000 to U+F0FF name that place directly.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import LINUX
from bittty.present import Bell
from bittty.style import Color
from tests.unit.helpers import Recorder

E = b"\x1b"
LATIN_1 = E + b"%@"  # UTF-8 off


def _run(data: bytes):
    board = Board(width=20, height=3, model=LINUX)
    board.host.attach(MemoryConnection())
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(data)
    return board, recorder


def _row(data: bytes, row=0) -> str:
    board, _ = _run(data)
    return board.blitter.current_page.get_line_text(row).rstrip()


@pytest.mark.parametrize(
    ("data", "row"),
    [
        # In UTF-8 no G-set applies, ESC ( 0 nor ESC ( U.
        (E + b"(0q" + E + b"(Ux", "qx"),
        ("é".encode(), "é"),
        # SO reads bytes through G1, line drawing from power-on: é's two bytes are Ã and ©.
        (b"\x0eq" + "é".encode() + b"\x0f" + "é".encode(), "─Ã©é"),
        # With UTF-8 off every byte is G0's: Latin-1, the IBM PC's, or the user's map, by default the font's.
        (LATIN_1 + b"\xe9", "é"),
        (LATIN_1 + E + b"(U\xc9\xcd\xbb", "╔═╗"),
        (LATIN_1 + E + b"(K\xc9A", "╔A"),
        (LATIN_1 + E + b"(0q\xe9", "─é"),
        # ESC % G (or 8) turns UTF-8 back on, and so does RIS.
        (LATIN_1 + E + b"%G" + "é".encode(), "é"),
        (LATIN_1 + E + b"c" + "é".encode(), "é"),
        # C1 bytes are no font's: read as bytes, they show the font's glyph in their place.
        (LATIN_1 + b"\x85\x9a", "àÜ"),
        # In UTF-8 a C1 code point shows the replacement character, and does nothing.
        ("a\u0085b\u008dc".encode(), "a�b�c"),
        # The font's places, directly: the IBM PC's, the first 256 of them.
        ("".encode(), "╔☺�"),
        # A bad sequence is one replacement character, however long (vc_translate_unicode).
        (b"\xc0\x80A\xe2\x80B\xed\xa0\x80C\xf4\x90\x80\x80D\x80E", "�A�B�C�D�E"),
    ],
)
def test_bytes_are_read_as_the_console_reads_them(data, row):
    assert _row(data) == row


@pytest.mark.parametrize(
    ("data", "row", "rings"),
    [
        # Showing controls, all but NUL BS LF SO SI CR FF and ESC are characters: none in G1's map.
        (b"1\x0e\t2\x0b3\x07\x18\x1a4\x0f5", "12345", False),
        (b"1" + E + b"[3h\t2\x073\x01" + E + b"[3l\x07", "123", True),
        # The IBM PC's map has a glyph for each, DEL too (SGR 11), and SGR 12 sets the top bit first.
        (E + b"[11m\x01\x03\x07\x7f" + E + b"[10m\x01", "☺♥•⌂", False),
        (E + b"[12mA\x01" + E + b"[10mA", "┴üA", False),
        # With UTF-8 off and controls not shown, those that act are NUL, BEL to SI, CAN, SUB and ESC.
        (LATIN_1 + E + b"(U\x01\x07\x10", "☺▶", True),
        (LATIN_1 + b"a\x01b", "ab", False),
    ],
)
def test_which_controls_act(data, row, rings):
    board, recorder = _run(data)
    assert board.blitter.current_page.get_line_text(0).rstrip() == row
    assert bool(recorder.of(Bell)) == rings


def test_sgr_11_puts_the_ibm_pc_map_in_g0s_place_until_g0_is_designated():
    """vc_setGx changes the map in use when the set it designates is the one in use."""
    assert _row(E + b"[11m\x01q" + E + b"(0\x01q") == "☺q─"


@pytest.mark.parametrize(
    ("data", "row"),
    [
        (E + b")U" + E + b"7" + E + b")0" + E + b"8\x0eq\x0f", "q"),  # DECRC restores the G-sets
        (E + b"(U" + E + b"7" + E + b"[3h" + E + b"8\x01", "☺"),  # and leaves controls shown
    ],
)
def test_save_and_restore(data, row):
    assert _row(data) == row


@pytest.mark.parametrize(
    ("data", "row", "red"),
    [
        ("\u009b31mX".encode(), "X", True),  # in UTF-8, U+009B is CSI
        (b"\x9b31mX", "�31mX", False),  # the byte 0x9B is a bad sequence
        (LATIN_1 + b"\x9b31mX", "X", True),  # read as bytes, it is CSI
        (LATIN_1 + "\u009b31mX".encode(), "ÂX", True),  # and U+009B is 0xC2, Â, then CSI
    ],
)
def test_0x9b_is_csi_where_the_console_reads_it(data, row, red):
    board, _ = _run(data)
    page = board.blitter.current_page
    assert page.get_line_text(0).rstrip() == row
    assert (page.get_cell(len(row) - 1, 0)[0].fg == Color("indexed", 1)) == red
