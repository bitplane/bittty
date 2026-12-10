"""XON/XOFF from the host: DC3 stops the terminal sending, DC1 starts it again.

VT220 RM: "DC3 ... If XOFF support is enabled, DC3 causes the terminal to stop transmitting
characters until a DC1 control character is received." VT420 RM appendix B: "When the terminal
receives XOFF, the terminal stops sending data (except XON and XOFF characters)." The VT220 to the
VT420 have one XOFF setting for both directions, "XOFF at 64" at the factory (the VT420's
"default XOFF point of 64"). The VT510's host line splits them, and its transmit flow control
is off at the factory; DECSFC turns it on. A hard reset clears the transmit buffer and the XOFF
received flag (Clear Comm, VT320 UU chapter 4).

On the VT220 and the VT3xx, XOFF locks the keyboard too: DC1 "clears DC3 (XOFF), causing the
terminal to continue transmitting characters (keyboard unlocks) unless KAM mode is currently set",
and resetting KAM "Unlocks the keyboard, unless it is locked by DC3" (VT220 RM); "When the terminal
receives XOFF ... The Wait indicator on the keyboard also turns on" (EK-VT3XX-TP-002). The VT420
keeps keystrokes in its keyboard buffer and locks only "If the keyboard data buffer overflows"
(VT420 RM appendix B), a size no manual gives. The VT420 and the VT510, "When performing a RIS,
the terminal sends XOFF to the host to stop communication. When the RIS is complete, the terminal
sends XON to resume communication."
"""

import pytest

from bittty import Board, KeyEvent, MemoryConnection
from bittty.model import VT220, VT320, VT340, VT420, VT510, XTERM
from bittty.present import KeyboardLockChanged
from tests.unit.helpers import Recorder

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


@pytest.mark.parametrize("locking", [VT220, VT320, VT340], ids=lambda model: model.name)
def test_xoff_locks_the_keyboard_until_xon(locking):
    board, wire = _board(locking)
    chrome = Recorder()
    board.display.attach(chrome)
    board.feed_host_data(XOFF)
    _type(board, "ab")
    board.feed_host_data(XON)
    _type(board, "c")
    assert _sent(wire) == "c"
    assert [e.locked for e in chrome.events if isinstance(e, KeyboardLockChanged)] == [True, False]


@pytest.mark.parametrize(("first", "second"), [(XOFF, b"\x1b[2h"), (b"\x1b[2h", XOFF)])
def test_kam_and_xoff_each_keep_the_keyboard_locked(first, second):
    board, wire = _board(VT220)
    board.feed_host_data(first + second + (b"\x1b[2l" if first == XOFF else XON))
    _type(board, "a")
    board.feed_host_data(XON if first == XOFF else b"\x1b[2l")
    _type(board, "b")
    assert _sent(wire) == "b"


def test_the_vt420_keeps_keystrokes_until_xon():
    board, wire = _board(VT420)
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
    board.feed_host_data(b"\x1b[5n" + XOFF + b"\x1b[5n")
    board.feed_host_data(b"\x1bc")
    _type(board, "a")
    assert _sent(wire).replace("\x13\x11", "") == "\x1b[0na"  # the VT420's RIS sends XOFF and XON


@pytest.mark.parametrize(("ris_model", "sent"), [(VT420, "\x13\x11"), (VT510, "\x13\x11"), (VT220, ""), (XTERM, "")])
def test_ris_sends_xoff_then_xon(ris_model, sent):
    board, wire = _board(ris_model)
    board.feed_host_data(b"\x1bc")
    assert _sent(wire) == sent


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
