"""DECLTOD (VT510 RM): "loads the time of day into the terminal's memory. When loaded, the time of day
is displayed in the Status line if the Status line is enabled." The status line is the chrome's to
draw, so the board tells it the time, and the chrome keeps the clock."""

import pytest

from bittty import Board
from bittty.model import VT420, VT510, XTERM
from bittty.present import TimeOfDayLoaded
from tests.unit.helpers import Recorder


def _loaded(sequence, model=VT510):
    board = Board(model=model)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    return [(e.hour, e.minute) for e in recorder.events if isinstance(e, TimeOfDayLoaded)]


@pytest.mark.parametrize(
    ("sequence", "loaded"),
    [("13;45", (13, 45)), ("", (8, 0)), ("0;59", (0, 59)), ("23", (23, 0)), (";30", (8, 30))],
)
def test_decltod_loads_the_time(sequence, loaded):
    """Each parameter defaults: the hour to 8 and the minutes to 00, "indicating 8:00 a.m."."""
    assert _loaded(f"\x1b[{sequence},p") == [loaded]


@pytest.mark.parametrize("sequence", ["24;0", "12;60"])
def test_a_time_that_is_not_one_is_ignored(sequence):
    assert _loaded(f"\x1b[{sequence},p") == []


@pytest.mark.parametrize("model", [XTERM, VT420])
def test_only_the_vt510_has_a_clock(model):
    assert _loaded("\x1b[13;45,p", model) == []
