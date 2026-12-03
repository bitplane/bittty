"""foot's own OSCs (osc.c): 176 sets the Wayland app-id, 555 flashes the window."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, XTERM
from bittty.present import AppIdChanged, WindowRequest
from tests.unit.helpers import Recorder


def _events(sequence, model=BITTTY):
    board = Board(width=10, height=3, model=model)
    board.host.attach(wire := MemoryConnection())
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    return [e for e in recorder.events if isinstance(e, (AppIdChanged, WindowRequest))], wire


@pytest.mark.parametrize(
    ("sequence", "events"),
    [
        ("\x1b]176;editor\x1b\\", [AppIdChanged("editor")]),
        ("\x1b]176;editor\x1b\\\x1b]176;editor\x1b\\", [AppIdChanged("editor")]),  # the same is no change
        ("\x1b]176;editor\x1b\\\x1b]176;\x1b\\", [AppIdChanged("editor"), AppIdChanged(None)]),  # empty: foot's own
        ("\x1b]176;\x1b\\", []),
        ("\x1b]176;bad\x01id\x1b\\", []),  # not printable
        ("\x1b]176;editor\x1b\\\x1bc", [AppIdChanged("editor"), AppIdChanged(None)]),  # a reset: foot's again
        ("\x1b]176;editor\x1b\\\x1b[!p", [AppIdChanged("editor"), AppIdChanged(None)]),  # a soft one too
        ("\x1b]176;" + "a" * 3000 + "\x1b\\", [AppIdChanged("a" * 2048)]),
        ("\x1b]555\x1b\\", [WindowRequest("flash")]),
    ],
)
def test_foot_sets_the_app_id_and_flashes(sequence, events):
    assert _events(sequence)[0] == events


def test_the_app_id_query_is_not_answered():
    """foot 1.x: the query is disabled (#1894)."""
    events, wire = _events("\x1b]176;?\x1b\\")
    assert events == [] and wire.data == []


def test_they_are_foots():
    assert _events("\x1b]176;editor\x1b\\\x1b]555\x1b\\", XTERM)[0] == []
