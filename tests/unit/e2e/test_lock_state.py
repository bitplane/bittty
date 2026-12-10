"""The VT510 keeps its own Caps Lock and Num Lock: DECCAPSLK (?109) and DECNUMLK (?108).

"DECCAPSLK controls the state of the Caps Lock key on the PC keyboard"; "DECNUMLK controls the
state of the keyboard's Num Lock key" (VT510 RM). The chrome reports its own locks as KeyModifiers
flags: a change there sets the board's lock, as the host's control does, and what a key types
follows the board's lock, by DECSLCK's style. DECRQM and the LEDs report it.
"""

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import VT420, VT510
from bittty.present import KeyboardIndicatorChanged
from tests.unit.helpers import Recorder

M = KeyModifiers
LOCK, SHIFT = M.CAPS_LOCK, M.SHIFT


def _board(model=VT510):
    board = Board(width=10, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _types(board, key, mods=M.NONE, text=None, shifted=None):
    """What a key sends, pressed: the chrome's lock flags reach the board only from real keys."""
    wire = board.host.connection
    wire.data.clear()
    board.display.input_key(KeyEvent(key, mods, text=text or key, shifted_key=shifted))
    return "".join(wire.data)


def _mode(board, wire, number):
    wire.data.clear()
    board.feed_host_data(f"\x1b[?{number}$p".encode())
    return "".join(wire.data)


def test_the_host_locks_caps():
    board, _ = _board()
    board.feed_host_data(b"\x1b[?109h")
    assert (_types(board, "a", shifted="A"), _types(board, "a", SHIFT, "A", "A")) == ("A", "A")
    board.feed_host_data(b"\x1b[?109l")
    assert _types(board, "a", shifted="A") == "a"


def test_the_host_unlocks_what_the_chrome_locked():
    board, _ = _board()
    assert _types(board, "a", LOCK, "A", "A") == "A"
    board.feed_host_data(b"\x1b[?109l")
    assert _types(board, "a", LOCK, "A", "A") == "a"  # the chrome's lock has not changed since
    assert _types(board, "a", M.NONE, "a", "A") == "a"
    assert _types(board, "a", LOCK, "A", "A") == "A"  # it has now


def test_the_lock_follows_the_style():
    board, _ = _board()
    board.feed_host_data(b"\x1b[?109h\x1b[2 v")
    assert _types(board, "1", text="1", shifted="!") == "!"


def test_the_lock_keys_set_the_modes():
    board, wire = _board()
    board.display.input_key(KeyEvent("caps_lock", LOCK))
    board.display.input_key(KeyEvent("num_lock", LOCK | M.NUM_LOCK))
    assert (_mode(board, wire, 109), _mode(board, wire, 108)) == ("\x1b[?109;1$y", "\x1b[?108;1$y")
    board.display.input_key(KeyEvent("caps_lock", M.NUM_LOCK))
    assert (_mode(board, wire, 109), _mode(board, wire, 108)) == ("\x1b[?109;2$y", "\x1b[?108;1$y")


def test_the_lock_keys_send_nothing():
    board, wire = _board()
    board.display.input_key(KeyEvent("caps_lock", LOCK))
    assert "".join(wire.data) == ""


def test_the_leds_show_the_chromes_lock():
    board, _ = _board()
    chrome = Recorder()
    board.display.attach(chrome)
    board.display.input_key(KeyEvent("caps_lock", LOCK))
    assert chrome.of(KeyboardIndicatorChanged)[-1].caps_lock


def test_text_that_is_not_the_keys_is_left_alone():
    """AltGr's or a compose's text is the chrome's to make."""
    board, _ = _board()
    board.feed_host_data(b"\x1b[?109h\x1b[2 v")
    assert _types(board, "e", text="€", shifted="E") == "€"


def test_the_vt420_goes_by_the_chromes_lock():
    board, _ = _board(VT420)
    board.feed_host_data(b"\x1b[?109h")
    assert _types(board, "a", shifted="A") == "a"
