"""DECSCLM (mode 4): smooth scroll, "at a maximum rate of six lines per second" (VT100 user guide).
Scrolling is the chrome's to animate; the board keeps the mode and tells it through on_smooth_scroll,
with the lines a second. The VT320, VT420 and VT510 power on smooth; xterm 407 jumps (captured).

The VT510's DECSSCLS sets the speed: Smooth 2, nine lines a second, for 0 to 3 or none; Smooth 4,
eighteen, for 4 to 8; and jump for 9. "DECSCLM can change the scroll speed between Smooth 2 and Jump
scroll" (VT510 RM)."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import LINUX, VT100, VT320, VT420, VT510, XTERM
from bittty.present import SmoothScrollChanged
from tests.unit.helpers import Recorder


def _run(sequence, model):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    events = [(e.enabled, e.lines_per_second) for e in recorder.events if isinstance(e, SmoothScrollChanged)]
    return wire.data, events


@pytest.mark.parametrize(("model", "status"), [(XTERM, 2), (VT100, 2), (VT320, 1), (VT420, 1), (VT510, 1)])
def test_power_on(model, status):
    assert Board(model=model).modes.mode_status(True, 4) == status


def test_the_chrome_hears_each_change():
    replies, events = _run("\x1b[?4h\x1b[?4h\x1b[?4$p\x1b[?4l", XTERM)
    assert replies == ["\x1b[?4;1$y"] and events == [(True, 6), (False, 6)]


def test_decstr_keeps_it_and_ris_restores_it():
    replies, _ = _run("\x1b[?4h\x1b[!p\x1b[?4$p\x1bc\x1b[?4$p", XTERM)
    assert replies == ["\x1b[?4;1$y", "\x1b[?4;2$y"]


def test_the_linux_console_has_no_smooth_scroll():
    assert Board(model=LINUX).modes.mode_status(True, 4) == 0


def test_the_vt510_scrolls_nine_lines_a_second():
    assert _run("\x1b[?4l\x1b[?4h", VT510)[1][-1] == (True, 9)


@pytest.mark.parametrize(
    ("speed", "event", "status"),
    [("", (True, 9), 1), ("3", (True, 9), 1), ("4", (True, 18), 1), ("8", (True, 18), 1), ("9", (False, 9), 2)],
)
def test_decsscls_sets_the_speed(speed, event, status):
    replies, events = _run(f"\x1b[?4l\x1b[{speed} p\x1b[?4$p", VT510)
    assert (events[-1], replies) == (event, [f"\x1b[?4;{status}$y"])


def test_decsclm_selects_smooth_2_and_jump():
    _, events = _run("\x1b[4 p\x1b[?4l\x1b[?4h", VT510)
    assert events[-2:] == [(False, 9), (True, 9)]


@pytest.mark.parametrize(("speed", "reported"), [("2", "0"), ("6", "4"), ("9", "9")])
def test_decrqss_reports_the_speed(speed, reported):
    replies, _ = _run(f"\x1b[{speed} p\x1bP$q p\x1b\\", VT510)
    assert replies == [f"\x1bP0$r{reported} p\x1b\\"]  # the VT510's DECRPSS calls a valid request 0


def test_ris_restores_smooth_2_and_decstr_keeps_the_speed():
    assert _run("\x1b[4 p\x1b[!p", VT510)[1][-1] == (True, 18)
    assert _run("\x1b[4 p\x1bc", VT510)[1][-1] == (True, 9)


@pytest.mark.parametrize("model", [XTERM, VT420])
def test_only_the_vt510_has_decsscls(model):
    replies, events = _run("\x1b[?4h\x1b[9 p\x1b[?4$p", model)
    assert replies == ["\x1b[?4;1$y"] and events[-1] == (True, 6)
