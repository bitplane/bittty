"""Macros: DECDMAC (DCS Pid;Pdt;Pen ! z D...D ST), DECINVM (CSI Pid * z), DECMSR and DECCKSR.

Behaviour from the VT510 reference manual. xterm 407 reports no macro space and a
zero checksum and stores nothing; its replies are the xterm fixtures here.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, LINUX, VT510, XTERM


def define(body, pid=1, pdt=0, pen=0):
    return f"\x1bP{pid};{pdt};{pen}!z{body}\x1b\\"


def invoke(pid=1):
    return f"\x1b[{pid}*z"


def _run(sequence, model=VT510):
    board = Board(width=40, height=5, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return board, wire


def _text(board):
    return board.blitter.current_page.get_line_text(0).rstrip()


@pytest.mark.parametrize("model", [VT510, BITTTY])
@pytest.mark.parametrize(
    ("sequence", "text"),
    [
        (define("hello") + invoke(), "hello"),
        (define("ab") + invoke() + invoke(), "abab"),
        (define("414243", pen=1) + invoke(), "ABC"),
        (define("!3;41;42", pen=1) + invoke(), "AAAB"),  # a repeat sequence
        (define("!;41;", pen=1) + invoke(), "A"),  # which repeats once by default
        (define("1b5b334358", pen=1) + invoke(), "   X"),  # control functions, hex-encoded
        (define("a\rb") + invoke(), "ab"),  # controls cannot be sent as text
        (define("a") + define("") + invoke(), ""),  # redefining deletes the old macro
        (define("a", pid=2) + define("b", pdt=1) + invoke(2) + invoke(), "b"),  # Pdt 1 deletes them all first
        (invoke(5) + "X", "X"),  # undefined: ignored
        (define("q", pid=63) + invoke(63), "q"),
        (define("q", pid=64) + invoke(64), ""),  # out of range: ignored
        ("\x1bP;;!zdef\x1b\\" + invoke(0), "def"),  # defaults: macro 0, as text
        (define("72" + invoke().encode().hex(), pen=1) + invoke(), "r"),  # a macro cannot invoke itself
        (
            define("x", pid=2) + define("79" + invoke(2).encode().hex(), pen=1) + invoke(),
            "yx",
        ),  # but can invoke another
        (define("414", pen=1) + invoke(), ""),  # malformed hex: ignored
        (define("4G41", pen=1) + invoke(), ""),
        (define("a", pdt=2) + invoke(), ""),  # unknown Pdt or Pen: ignored
        (define("a", pen=2) + invoke(), ""),
        (define("a") + "\x1bc" + invoke(), ""),  # RIS clears macros
        (define("a") + "\x1b[!p" + invoke(), "a"),  # DECSTR does not
    ],
)
def test_macros(model, sequence, text):
    assert _text(_run(sequence, model)[0]) == text


def test_what_a_macro_does_stays_done():
    board, _ = _run(define("1b5b316d", pen=1) + invoke() + "X")
    assert board.blitter.current_page.get_cell(0, 0)[0].bold is True


@pytest.mark.parametrize(
    ("sequence", "reply"),
    [
        ("\x1b[?62n", "\x1b[0384*{"),  # 6 Kbytes, in 16-byte units
        (define("hello") + "\x1b[?62n", "\x1b[0383*{"),
        (define("a" * 7000) + "\x1b[?62n", "\x1b[0384*{"),  # too big: not stored
        (define("!65535;41;", pen=1) + "\x1b[?62n", "\x1b[0384*{"),  # nor its expansion
        ("\x1b[?63n", "\x1bP0!~0000\x1b\\"),
        (define("hello") + "\x1b[?63;7n", "\x1bP7!~FDEC\x1b\\"),  # 16-bit negated sum of the stored bytes
    ],
)
def test_macro_reports(sequence, reply):
    _, wire = _run(sequence)
    assert wire.data == [reply]


@pytest.mark.parametrize(
    ("sequence", "reply"),
    [
        ("\x1b[?62n", "\x1b[0000*{"),
        ("\x1b[?63;1n", "\x1bP1!~0000\x1b\\"),
        ("\x1b[?63;65535n", "\x1bP65535!~0000\x1b\\"),
        (define("hello") + "\x1b[?62n", "\x1b[0000*{"),
    ],
)
def test_xterm_has_no_macro_space(sequence, reply):
    """Captured from xterm 407."""
    board, wire = _run(sequence + invoke(), XTERM)
    assert wire.data == [reply]
    assert _text(board) == ""


def test_a_terminal_without_macros_does_not_report():
    _, wire = _run("\x1b[?62n\x1b[?63n", LINUX)
    assert wire.data == []
