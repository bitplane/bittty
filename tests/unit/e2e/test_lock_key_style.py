"""The VT510's Lock key styles: DECSLCK, CSI Ps SP v.

VT510 RM 8.4.2: Caps Lock (Ps 0, 1 or none, the default): "Alphabetic keys send their shifted
character." Shift Lock (2): "All keys on the main key array send their shifted character." Reverse
Lock (3): "Pressing Shift temporarily reverses the effect of Caps Lock; that is, unshifted or
lowercase alphabetic characters are transmitted." DECRQSS reports the style.

The chrome reports its lock as KeyModifiers.CAPS_LOCK, which sets the terminal's (DECCAPSLK),
and the key's unshifted and shifted characters as key and shifted_key.
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import VT420, VT510

M = KeyModifiers
LOCK, SHIFT = M.CAPS_LOCK, M.SHIFT


def _board(model=VT510, style=b""):
    board = Board(width=10, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(style)
    return board, wire


def _types(board, key, shifted, mods, text):
    """What a main-array key sends, pressed, given the text the chrome's own lock and Shift made of
    it: the chrome's lock reaches the terminal's (DECCAPSLK) from real keys."""
    wire = board.host.connection
    wire.data.clear()
    board.display.input_key(KeyEvent(key, mods, text=text, shifted_key=shifted))
    return "".join(wire.data)


# (key, shifted, modifiers, the chrome's text) as a PC's keyboard types it: its Shift reverses the lock.
KEYS = [
    ("a", "A", LOCK, "A"),
    ("a", "A", LOCK | SHIFT, "a"),
    ("1", "!", LOCK, "1"),
    ("1", "!", LOCK | SHIFT, "!"),
    ("a", "A", M.NONE, "a"),
    ("1", "!", M.NONE, "1"),
]


@pytest.mark.parametrize(
    ("style", "sent"),
    [
        (b"", ["A", "A", "1", "!", "a", "1"]),
        (b"\x1b[0 v", ["A", "A", "1", "!", "a", "1"]),
        (b"\x1b[1 v", ["A", "A", "1", "!", "a", "1"]),
        (b"\x1b[2 v", ["A", "A", "!", "!", "a", "1"]),
        (b"\x1b[3 v", ["A", "a", "1", "!", "a", "1"]),
    ],
    ids=["default", "0", "caps", "shift", "reverse"],
)
def test_lock_styles(style, sent):
    board, _ = _board(style=style)
    assert [_types(board, *key) for key in KEYS] == sent


def test_decrqss_reports_the_style():
    board, wire = _board(style=b"\x1b[2 v\x1bP$q v\x1b\\")
    assert "".join(wire.data) == "\x1bP0$r2 v\x1b\\"


def test_an_unknown_style_is_ignored():
    board, _ = _board(style=b"\x1b[2 v\x1b[4 v")
    assert _types(board, "1", "!", LOCK, "1") == "!"


def test_ris_restores_caps_lock():
    board, _ = _board(style=b"\x1b[2 v\x1bc")
    assert _types(board, "1", "!", LOCK, "1") == "1"


def test_ctrl_keys_are_left_alone():
    board, wire = _board(style=b"\x1b[2 v")
    board.display.input_key(KeyEvent("a", LOCK | M.CTRL))
    assert "".join(wire.data) == "\x01"


def test_the_vt420_has_no_decslck():
    board, _ = _board(VT420, style=b"\x1b[2 v")
    assert [_types(board, *key) for key in KEYS] == ["A", "a", "1", "!", "a", "1"]
