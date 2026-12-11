"""Hold Screen: F1 (Hold) freezes the screen, and XOFF stops the host while it is held.

VT320 UU chapter 3: "This key freezes data on the screen, so you can read it ... Pressing Hold
Screen again releases the screen, so new data can appear." The data waits in the terminal's input
buffer. VT420 RM appendix B: with XON/XOFF flow control, the terminal sends XOFF when the buffer
reaches the XOFF point (64 characters, or DECSFC's high threshold, 768) and XON when "You press the
F1 (Scroll Lock) Hold key to release the screen". "Selecting No XOFF also disables the F1 (Scroll
Lock) Hold key function." A hard reset clears the buffer and sends XON (Clear Comm). The Scroll
Lock LED shows the hold. The host's XON and XOFF act as they arrive, held or not: the VT420's DUART
interrupt sets and clears its XOFF-received flag (firmware 23-068E9-00, 0x0300).

On the VT220 (RM table 3-5), Ctrl-S and Ctrl-Q send DC3 and DC1 "only if XOFF support is disabled.
If XOFF support is enabled, then CTRL-S is a "hold screen" local function and CTRL-Q is an "unhold
screen" local function." The later manuals do not say so, and theirs send DC3 and DC1.
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import VT220, VT320, VT420, VT510, XTERM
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


# --- the VT220's Ctrl-S and Ctrl-Q --- #

CTRL = KeyModifiers.CTRL


def _ctrl(board, key, mods=CTRL):
    board.display.input_key(KeyEvent(key, mods))


def test_the_vt220s_ctrl_s_holds_and_ctrl_q_releases():
    board, wire = _board(VT220)
    _ctrl(board, "s")
    _ctrl(board, "s", CTRL | KeyModifiers.SHIFT)
    board.feed_host_data(b"held")
    assert board.capture_text().strip() == ""
    _ctrl(board, "q")
    assert board.capture_text().strip() == "held"
    _ctrl(board, "q")
    assert "".join(wire.data) == ""


def test_the_vt220s_ctrl_s_and_hold_screen_are_one_hold():
    board, wire = _board(VT220)
    _ctrl(board, "s")
    board.feed_host_data(b"x" * 64)
    _hold(board)
    assert "".join(wire.data) == XOFF + XON
    assert board.capture_text().startswith("x")


def test_the_vt220s_ctrl_s_and_ctrl_q_send_nothing():
    board, _ = _board(VT220)
    assert (board.keyboard.sends(KeyEvent("s", CTRL)), board.keyboard.sends(KeyEvent("q", CTRL))) == (b"", b"")
    board.feed_host_data(b"shown")
    assert board.capture_text().strip() == "shown"


@pytest.mark.parametrize("later", [VT320, VT420, VT510, XTERM], ids=lambda model: model.name)
def test_later_terminals_send_dc3_and_dc1(later):
    board, _ = _board(later)
    assert (board.keyboard.sends(KeyEvent("s", CTRL)), board.keyboard.sends(KeyEvent("q", CTRL))) == (b"\x13", b"\x11")


def test_the_hosts_xoff_acts_as_it_arrives_while_the_screen_is_held():
    board, wire = _board(VT420)
    _hold(board)
    board.feed_host_data(b"\x1b[5n" + XOFF.encode())
    _hold(board)
    assert "".join(wire.data) == ""
    board.feed_host_data(XON.encode())
    assert "".join(wire.data) == "\x1b[0n"


def test_held_data_waits_behind_a_waiting_report():
    board, wire = _board(VT420)
    board.feed_host_data(XOFF.encode() + b"\x1b[5n\x1b[5nafter")
    _hold(board)
    board.feed_host_data(b"held")
    board.feed_host_data(XON.encode())
    assert board.capture_text().strip() == ""
    _hold(board)
    assert board.capture_text().strip() == "afterheld"
