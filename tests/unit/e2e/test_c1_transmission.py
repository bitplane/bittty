"""S7C1T / S8C1T (and DECSCL's second parameter): how the terminal sends the controls in its replies.

With 8-bit transmission each ESC Fe introducer in a reply goes as its one-byte C1 control: CSI as
0x9B, DCS as 0x90, OSC as 0x9D, ST as 0x9C, raw bytes even in UTF-8 (xterm 407 does the same). The
answerback is the user's text, not a control, and stays as sent.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import VT220, XTERM


def _replies(sequence, model=XTERM):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return [part if isinstance(part, bytes) else part.encode() for part in wire.data]


@pytest.mark.parametrize(
    ("query", "seven_bit", "eight_bit"),
    [
        ("\x1b[6n", b"\x1b[1;1R", b"\x9b1;1R"),  # CPR
        ("\x1bP$qm\x1b\\", b"\x1bP1$r0m\x1b\\", b"\x901$r0m\x9c"),  # DECRQSS
        ("\x1b]10;?\x07", None, None),  # OSC colour query: compared by introducer below
    ],
)
def test_replies_follow_the_transmission_mode(query, seven_bit, eight_bit):
    seven = _replies(query)
    eight = _replies("\x1b G" + query)
    if seven_bit is None:
        assert seven[0].startswith(b"\x1b]10;") and eight[0].startswith(b"\x9d10;")
        assert seven[0][5:] == eight[0][4:]
    else:
        assert (seven, eight) == ([seven_bit], [eight_bit])


def test_s7c1t_returns_to_seven_bit():
    assert _replies("\x1b G\x1b F\x1b[6n") == [b"\x1b[1;1R"]


@pytest.mark.parametrize(("decscl", "expected"), [('\x1b[62;1"p', b"\x1b[1;1R"), ('\x1b[62;0"p', b"\x9b1;1R")])
def test_decscl_chooses_the_transmission(decscl, expected):
    assert _replies(decscl + "\x1b[6n", VT220) == [expected]
