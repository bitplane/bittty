"""Dark and light: CSI ? 996 n asks which the terminal's colours are, and under mode 2031 the
terminal says so whenever its own colours change (Contour's color-palette-update-notifications,
which kitty, Ghostty, VTE and tmux share)."""

import pytest

from bittty import Board, MemoryConnection, TerminalCaps
from bittty.model import BITTTY, KITTY, TMUX, XTERM

DARK, LIGHT = "\x1b[?997;1n", "\x1b[?997;2n"
LIGHT_THEME = TerminalCaps(colours=(("foreground", (0, 0, 0)), ("background", (255, 255, 255))))


def _board(model=BITTTY):
    board = Board(width=10, height=2, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


@pytest.mark.parametrize("model", [BITTTY, KITTY, TMUX])
def test_the_terminal_says_whether_its_colours_are_dark_or_light(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[?996n")
    board.set_caps(LIGHT_THEME)
    board.feed_host_data(b"\x1b[?996n")
    assert wire.data == [DARK, LIGHT]


def test_its_own_colours_not_the_childs():
    board, wire = _board()
    board.feed_host_data(b"\x1b]11;#ffffff\x07\x1b]10;#000000\x07\x1b[?996n")
    assert wire.data == [DARK]


@pytest.mark.parametrize("model", [BITTTY, TMUX])
def test_under_2031_a_change_of_the_terminals_colours_is_reported(model):
    board, wire = _board(model)
    board.set_caps(LIGHT_THEME)
    assert wire.data == []
    board.feed_host_data(b"\x1b[?2031h")
    board.feed_host_data(b"\x1b]11;#000000\x07")  # the child's change is not the terminal's
    board.set_caps(TerminalCaps(colours=(("background", (0, 0, 0)), ("foreground", (255, 255, 255)))))
    assert wire.data == [DARK]


def test_xterm_has_neither():
    board, wire = _board(XTERM)
    board.feed_host_data(b"\x1b[?996n\x1b[?2031h\x1b[?2031$p")
    board.set_caps(LIGHT_THEME)
    assert wire.data == ["\x1b[?2031;0$y"]
