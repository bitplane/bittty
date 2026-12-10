"""XON/XOFF from the host: DC3 stops the terminal sending, DC1 starts it again.

VT220 RM: "DC3 ... If XOFF support is enabled, DC3 causes the terminal to stop transmitting
characters until a DC1 control character is received." VT420 RM appendix B: "When the terminal
receives XOFF, the terminal stops sending data (except XON and XOFF characters)." The VT220 to the
VT420 have one XOFF setting for both directions, "XOFF at 64" at the factory (the VT420's
"default XOFF point of 64"). The VT510's host line splits them, and its transmit flow control
is off at the factory; DECSFC turns it on. A hard reset clears the transmit buffer and the XOFF
received flag (Clear Comm, VT320 UU chapter 4).
"""

import pytest

from bittty import Board, KeyEvent, MemoryConnection
from bittty.model import VT220, VT320, VT420, VT510, XTERM

XOFF, XON = b"\x13", b"\x11"


@pytest.fixture(params=[VT220, VT320, VT420], ids=lambda model: model.name)
def model(request):
    return request.param


def _board(model):
    board = Board(width=20, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _sent(wire):
    return "".join(wire.data)


def _type(board, text):
    for char in text:
        board.display.input_key(KeyEvent(char, text=char))


def test_xoff_stops_the_keyboard_until_xon(model):
    board, wire = _board(model)
    board.feed_host_data(XOFF)
    _type(board, "ab")
    assert _sent(wire) == ""
    board.feed_host_data(XON)
    assert _sent(wire) == "ab"


def test_xoff_stops_reports_too(model):
    board, wire = _board(model)
    board.feed_host_data(XOFF + b"\x1b[5n")
    assert _sent(wire) == ""
    board.feed_host_data(b"text" + XON)
    assert _sent(wire) == "\x1b[0n"
    assert board.capture_text().strip() == "text"


def test_flow_controls_act_where_they_fall_in_a_chunk(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[5n" + XOFF + b"\x1b[5n" + XON + XOFF)
    assert _sent(wire) == "\x1b[0n\x1b[0n"
    _type(board, "a")
    assert _sent(wire) == "\x1b[0n\x1b[0n"


def test_xon_and_xoff_still_go_while_stopped(model):
    board, wire = _board(model)
    board.feed_host_data(XOFF)
    board.display.input_key(KeyEvent("f1"))  # Hold Screen
    board.feed_host_data(b"x" * 64)
    assert _sent(wire) == "\x13"


def test_a_hard_reset_clears_the_transmit_buffer(model):
    board, wire = _board(model)
    board.feed_host_data(XOFF)
    _type(board, "lost")
    board.feed_host_data(b"\x1bc")
    _type(board, "a")
    assert _sent(wire) == "a"


def test_the_vt510_obeys_only_when_decsfc_says_so():
    board, wire = _board(VT510)
    board.feed_host_data(XOFF)
    _type(board, "a")
    board.feed_host_data(b"\x1b[1;1;1*s" + XOFF)
    _type(board, "b")
    assert _sent(wire) == "a"
    board.feed_host_data(XON)
    assert _sent(wire) == "ab"


def test_xterm_ignores_them():
    board, wire = _board(XTERM)
    board.feed_host_data(XOFF)
    _type(board, "a")
    assert _sent(wire) == "a"
