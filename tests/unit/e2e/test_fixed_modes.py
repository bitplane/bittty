"""Modes a terminal knows but the host cannot change: DECRQM reports them permanently set (3)
or reset (4). xterm's are captured from xterm 407; the DEC terminals' from their user guides'
DECRQM tables (the ANSI modes of ECMA-48 that DEC never implemented, and DECHCCM)."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, VT320, VT420, VT510, XTERM


def _status(model, mode):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f"\x1b[{mode}$p\x1b[{mode}h\x1b[{mode}$p".encode())
    return wire.data


XTERM_FIXED = {
    **dict.fromkeys(["?8", "?10", "?11", "?16", "?46", "?53", "?59", "?60", "?61", "?64", "?68", "?73", "?81"], 4),
    "?14": 3,
    **dict.fromkeys(["1", "5", "7", "10", "11", "13", "14", "15", "16", "17", "18", "19"], 4),
}


@pytest.mark.parametrize(("mode", "status"), XTERM_FIXED.items())
def test_xterm_fixed_modes(mode, status):
    assert _status(XTERM, mode) == [f"\x1b[{mode};{status}$y"] * 2  # and setting it changes nothing


@pytest.mark.parametrize(
    "mode", [mode for mode, status in XTERM_FIXED.items() if status == 4 and mode not in ("?8", "?73")]
)
def test_bittty_reports_what_it_lacks_as_xterm_does(mode):
    """The modes xterm knows but cannot change, less DECARM and DECXRLM, which BITTTY has."""
    assert _status(BITTTY, mode) == [f"\x1b[{mode};4$y"] * 2


@pytest.mark.parametrize("mode", ["?95", "?1052", "?1053"])
def test_modes_xterm_does_not_know(mode):
    assert _status(XTERM, mode) == [f"\x1b[{mode};0$y"] * 2


@pytest.mark.parametrize("mode", ["?95", "?1052", "?1053"])
def test_bittty_keeps_them(mode):
    assert _status(BITTTY, mode)[0] != f"\x1b[{mode};0$y"


@pytest.mark.parametrize("model", [VT420, VT510])
@pytest.mark.parametrize("mode", ["1", "5", "7", "10", "11", "13", "14", "15", "16", "17", "18", "19", "?60"])
def test_vt420_permanently_reset_modes(model, mode):
    assert _status(model, mode) == [f"\x1b[{mode};4$y"] * 2


def test_vt320_horizontal_editing_is_permanently_reset():
    assert _status(VT320, "10") == ["\x1b[10;4$y"] * 2


@pytest.mark.parametrize(("mode", "status"), [("3", 2), ("?80", 2), ("?8452", 2), ("?1070", 1)])
def test_xterm_modes_the_host_cannot_set(mode, status):
    """CRM, and the sixel modes of a build without sixel (captured from xterm 407)."""
    assert _status(XTERM, mode) == [f"\x1b[{mode};{status}$y"] * 2


@pytest.mark.parametrize("model", [VT320, VT420, VT510])
def test_crm_is_set_up_only(model):
    """ "The host cannot change the setting of CRM. You can only change CRM from set-up." """
    assert _status(model, "3") == ["\x1b[3;2$y"] * 2


def test_the_more_fix_is_reported():
    """xterm's curses workaround (41) is off at power-on and the host can set it."""
    assert _status(XTERM, "?41") == ["\x1b[?41;2$y", "\x1b[?41;1$y"]


@pytest.mark.parametrize(("setup", "where"), [("", (1, 1)), ("\x1b[?41h", (1, 9))])
def test_the_more_fix_wraps_before_a_tab(setup, where):
    """A tab after a line exactly the screen's width: the leading tab is lost unless mode 41 wraps first."""
    board = Board(width=20, height=3, model=XTERM)
    board.feed_host_data((setup + "x" * 20 + "\tX").encode())
    row, column = where
    assert board.capture_text().splitlines()[1].index("X") == column - 1
    assert board.cursor.y == row
