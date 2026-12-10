"""CRT settings the chrome carries out: the board keeps them, reports them, and tells the chrome (on_crt).

DECCRTSM (97, VT510): the CRT saver blanks the screen after 30 minutes without activity, and
is enabled by default; it drives the same blank-timeout register as linux's setterm. DECOSCNM
(106, VT510): overscan, disabled by default. DECINLM (9, VT100): interlace, 480 scan lines
rather than 240, with "no increase in character resolution".
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import LINUX, VT100, VT510, XTERM
from bittty.present import CrtChanged
from tests.unit.helpers import Recorder


def _run(sequence, model):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return board, wire.data


@pytest.mark.parametrize(
    ("sequence", "timeout", "status"),
    [("", 30, 1), ("\x1b[?97l", 0, 2), ("\x1b[?97l\x1b[?97h", 30, 1), ("\x1b[?97l\x1bc", 0, 2)],  # a Set-Up setting
)
def test_crt_saver(sequence, timeout, status):
    board, replies = _run(sequence + "\x1b[?97$p", VT510)
    replies = [reply for reply in replies if reply not in "\x13\x11"]  # RIS's XOFF and XON
    assert board.console.blank_timeout == timeout and replies == [f"\x1b[?97;{status}$y"]


def test_the_linux_blank_timeout_is_the_same_register():
    board, _ = _run("\x1b[9;10]", LINUX)
    assert board.console.blank_timeout == 10


def test_overscan():
    board, replies = _run("\x1b[?106$p\x1b[?106h\x1b[?106$p", VT510)
    assert replies == ["\x1b[?106;2$y", "\x1b[?106;1$y"] and board.modes.overscan


def test_interlace():
    """The VT100's: it has no DECRQM to ask with."""
    board, _ = _run("\x1b[?9h", VT100)
    assert board.modes.interlace


def test_xterm_nine_is_still_its_mouse():
    board, _ = _run("\x1b[?9h", XTERM)
    assert not board.modes.interlace and board.mouse.protocol.name == "X10"


def _heard(sequence, model):
    board = Board(model=model)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    return recorder.of(CrtChanged)


def test_the_chrome_hears_each_crt_change():
    heard = _heard("\x1b[?106h\x1b[?106h\x1b[?97l", VT510)
    assert heard == [CrtChanged(False, True, 30), CrtChanged(False, True, 0)]
    assert _heard("\x1b[?9h", VT100) == [CrtChanged(True, False, 0)]


def test_ris_tells_the_chrome_the_power_on_settings():
    assert _heard("\x1b[?106h\x1bc", VT510)[-1] == CrtChanged(False, False, 30)


def test_a_terminal_without_crt_modes_is_told_nothing():
    assert _heard("\x1b[?9h\x1bc", XTERM) == []


def test_setterm_is_the_linux_consoles_not_the_vt510s():
    """Both drive the blank timeout, but CSI 9 ; 10 ] is no VT510 control: the CRT saver keeps 30 minutes."""
    board, _ = _run("\x1b[9;10]", VT510)
    assert board.console.blank_timeout == 30 and _heard("\x1b[9;10]", VT510) == []
