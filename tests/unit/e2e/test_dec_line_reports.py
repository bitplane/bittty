"""Small DEC reports and controls, with what xterm 407 answered as the reference: the locator's
DSRs (VT330), data integrity and sessions (VT420), the VT100's DECREQTPARM, DECSNLS (VT420),
and CSI ^, ECMA-48's misprinted SD, which xterm keeps."""

import pytest

from bittty import Board, MemoryConnection
from bittty.connections.serial_line import Parity, SerialLine
from bittty.model import KITTY, VT100, VT102, VT220, VT340, VT420, VT510, XTERM


def _run(sequence, model=XTERM, height=24):
    board = Board(width=20, height=height, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return board, wire


DSRS = "\x1b[?55n\x1b[?56n\x1b[?75n\x1b[?85n"


@pytest.mark.parametrize(
    ("model", "replies"),
    [
        (
            XTERM,
            ["\x1b[?50n", "\x1b[?57;1n", "\x1b[?70n", "\x1b[?83n"],
        ),  # (this xterm, built without a locator: 53, 57;0)
        (VT340, ["\x1b[?50n", "\x1b[?57;1n"]),  # a VT330/VT340: the locator, not the VT420's reports
        (VT420, ["\x1b[?70n", "\x1b[?83n"]),
        (VT510, ["\x1b[?70n", "\x1b[?83n"]),
        (VT220, []),
        (KITTY, []),
    ],
)
def test_locator_data_integrity_and_session_reports(model, replies):
    _, wire = _run(DSRS, model)
    assert wire.data == replies


@pytest.mark.parametrize("model", [VT100, VT102])
def test_decreqtparm_reports_the_line(model):
    """xterm 407 as a VT100 answers 2;1;1;128;128;1;0 and 3;... for 0 and 1, its line hard-wired at
    38400 baud; bittty's comes from its host line, 9600 baud (112) unless set."""
    _, wire = _run("\x1b[x\x1b[1x\x1b[2x", model)
    assert wire.data == ["\x1b[2;1;1;112;112;1;0x", "\x1b[3;1;1;112;112;1;0x"]


def test_decreqtparm_follows_the_lines_settings():
    board, wire = _run("", VT100)
    board.comm.line = SerialLine(transmit_baud=1200, receive_baud=300, data_bits=7, parity=Parity.EVEN)
    board.feed_host_data(b"\x1b[x")
    assert wire.data == ["\x1b[2;5;2;64;48;1;0x"]


def test_only_the_vt100s_answer_decreqtparm():
    _, wire = _run("\x1b[x", XTERM)
    assert wire.data == []


@pytest.mark.parametrize(("lines", "height"), [(36, 36), (1, 1), (255, 255), (0, 24), (256, 24)])
def test_decsnls_sets_the_lines_per_screen(lines, height):
    board, _ = _run(f"\x1b[{lines}*|", VT420)
    assert board.height == height


def test_decsnls_is_the_vt420s():
    board, _ = _run("\x1b[36*|", VT340)
    assert board.height == 24


@pytest.mark.parametrize(("model", "rows"), [(XTERM, ["", "a", "b"]), (VT420, ["a", "b", "c"])])
def test_csi_caret_scrolls_down_on_xterm(model, rows):
    board, _ = _run("a\r\nb\r\nc\x1b[^", model, height=3)
    assert [board.blitter.current_page.get_line_text(y).rstrip() for y in range(3)] == rows
