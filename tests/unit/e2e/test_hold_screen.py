"""Hold Screen: F1 (Hold) freezes the screen, and XOFF stops the host while it is held.

VT320 UU chapter 3: "This key freezes data on the screen, so you can read it ... Pressing Hold
Screen again releases the screen, so new data can appear." The data waits in the terminal's input
buffer. VT420 RM appendix B: with XON/XOFF flow control, the terminal sends XOFF when the buffer
reaches the XOFF point (64 characters, or DECSFC's high threshold, 768) and XON when "You press the
F1 (Scroll Lock) Hold key to release the screen". "Selecting No XOFF also disables the F1 (Scroll
Lock) Hold key function." A hard reset clears the buffer and sends XON (Clear Comm). The Scroll
Lock LED shows the hold.
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import VT220, VT420, VT510
from bittty.present import KeyboardIndicatorChanged
from tests.unit.helpers import Recorder

XOFF, XON = "\x13", "\x11"


@pytest.fixture(params=[VT220, VT420, VT510], ids=lambda model: model.name)
def model(request):
    return request.param


def _board(model, width=80):
    board = Board(width=width, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _hold(board):
    board.display.input_key(KeyEvent("f1"))


def test_hold_freezes_the_screen_until_released(model):
    board, _ = _board(model)
    _hold(board)
    board.feed_host_data(b"held")
    assert board.capture_text().strip() == ""
    _hold(board)
    assert board.capture_text().strip() == "held"


def test_xoff_at_the_xoff_point_and_xon_on_release(model):
    board, wire = _board(model)
    _hold(board)
    board.feed_host_data(b"x" * 63)
    assert "".join(wire.data) == ""
    board.feed_host_data(b"x")
    board.feed_host_data(b"x" * 100)
    assert "".join(wire.data) == XOFF
    _hold(board)
    assert "".join(wire.data) == XOFF + XON


def test_no_xon_when_no_xoff_went(model):
    board, wire = _board(model)
    _hold(board)
    board.feed_host_data(b"x" * 10)
    _hold(board)
    assert "".join(wire.data) == ""


def test_decsfcs_high_threshold():
    board, wire = _board(VT510)
    board.feed_host_data(b"\x1b[1;2;1;2*s")
    _hold(board)
    board.feed_host_data(b"x" * 767)
    assert "".join(wire.data) == ""
    board.feed_host_data(b"x")
    assert "".join(wire.data) == XOFF


def test_no_xoff_disables_hold():
    board, wire = _board(VT510)
    board.feed_host_data(b"\x1b[1;2;4*s")
    _hold(board)
    board.feed_host_data(b"seen" + b"x" * 100)
    assert board.capture_text().startswith("seen")
    assert "".join(wire.data) == ""


def test_a_hard_reset_clears_the_buffer_and_sends_xon():
    board, wire = _board(VT510)
    _hold(board)
    board.feed_host_data(b"lost" + b"x" * 100)
    board.display.input_key(KeyEvent("f3", KeyModifiers.CTRL))  # Hard Reset
    assert "".join(wire.data) == XOFF + XON
    board.feed_host_data(b"new")
    assert board.capture_text().strip() == "new"


def test_asking_what_f1_sends_does_not_hold(model):
    board, _ = _board(model)
    assert board.keyboard.sends(KeyEvent("f1")) == b""
    board.feed_host_data(b"shown")
    assert board.capture_text().strip() == "shown"


def test_the_scroll_lock_led_shows_the_hold():
    board, _ = _board(VT510)
    chrome = Recorder()
    board.display.attach(chrome)
    _hold(board)
    _hold(board)
    assert [event.scroll_lock for event in chrome.of(KeyboardIndicatorChanged)] == [True, False]


def test_the_vt420s_ctrl_f1_holds_the_other_session():
    """bittty has one session, so nothing holds."""
    board, _ = _board(VT420)
    board.display.input_key(KeyEvent("f1", KeyModifiers.CTRL))
    board.feed_host_data(b"shown")
    assert board.capture_text().strip() == "shown"
