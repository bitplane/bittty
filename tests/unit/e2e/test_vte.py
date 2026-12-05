"""VTE, as GNOME Terminal runs it: what its source (0.84: modes.py, vte.cc, vteseq.cc) says."""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import GNOME

E, ST = "\x1b", "\x1b\\"
M = KeyModifiers


def _run(text=""):
    board = Board(width=20, height=4, model=GNOME)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(text.encode())
    return board, wire


@pytest.mark.parametrize(
    ("event", "sent"),
    [
        (KeyEvent("a", M.ALT, text="a"), E + "a"),
        (KeyEvent("backspace", M.ALT), E + "\x7f"),
        (KeyEvent("enter", M.ALT), E + "\r"),
        (KeyEvent("x", M.CTRL | M.ALT, text="x"), E + "\x18"),
    ],
)
def test_alt_sends_escape_from_power_on(event, sent):
    """Mode 1036 is on at power-on, and in VTE it is Alt's (vte.cc: XTERM_META_SENDS_ESCAPE, VTE_ALT_MASK)."""
    board, wire = _run()
    board.display.input_key(event)
    assert wire.text == sent


def test_1036_turns_alts_escape_off():
    board, wire = _run(E + "[?1036l")
    board.display.input_key(KeyEvent("a", M.ALT, text="a"))
    assert wire.text == "a"


@pytest.mark.parametrize(
    ("mode", "status"),
    [
        ("?1036", 1),
        ("?1007", 1),  # the wheel sends cursor keys on the alternate screen from power-on
        ("?1039", 4),
        ("?2026", 4),
        ("?2027", 4),
        ("?2048", 4),
        ("?1016", 4),
        ("20", 4),
        ("12", 3),
        ("?2", 3),
        ("?8", 3),
        ("?1046", 3),
    ],
)
def test_decrqm_reports_fixed_modes_as_permanent(mode, status):
    """modes.py: a mode without WRITABLE is permanently set (3) or reset (4), by its default."""
    _, wire = _run(f"{E}[{mode}$p")
    assert wire.data == [f"{E}[{mode};{status}$y"]


def test_tertiary_device_attributes():
    _, wire = _run(E + "[=c")
    assert wire.data == ["\x1bP!|7E565445" + ST]


def test_title_reports_are_empty():
    """vteseq.cc: the real labels are never reported (CVE-2003-0070)."""
    _, wire = _run(E + "]0;secret\x07" + E + "[20t" + E + "[21t")
    assert wire.data == [E + "]L" + ST, E + "]l" + ST]
