"""kitty's CSI 22 J: the screen's lines go into the scrollback, then the screen is erased as ED 2
erases it (screen.c, screen_erase_in_display and screen_move_into_scrollback)."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, KITTY, XTERM
from bittty.present import RowsScrolledOff
from tests.unit.helpers import Recorder


def _run(sequence, model=KITTY):
    board = Board(width=10, height=4, model=model)
    board.host.attach(MemoryConnection())
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    scrolled = [line for event in recorder.of(RowsScrolledOff) for line in event.lines]
    return board, ["".join(char for _, char in line.cells).rstrip() for line in scrolled]


@pytest.mark.parametrize("model", [KITTY, BITTTY])
def test_the_screen_goes_into_the_scrollback_down_to_its_last_line_of_text(model):
    board, scrolled = _run("one\r\ntwo\r\n\r\n\x1b[2;3H\x1b[22J", model)
    assert scrolled == ["one", "two"]
    assert board.capture_text().strip() == ""
    assert (board.cursor.y, board.cursor.x) == (1, 2)  # where it was


@pytest.mark.parametrize(
    "setup",
    [
        "\x1b[2;3r",  # not with margins that keep lines out of the history
        "\x1b[?1049h",  # nor on the alternate screen
    ],
)
def test_nothing_goes_into_the_scrollback_but_the_screen_is_still_erased(setup):
    board, scrolled = _run(f"one\r\ntwo{setup}text\x1b[22J")
    assert scrolled == [] and board.capture_text().strip() == ""


def test_an_empty_screen_sends_nothing():
    assert _run("\x1b[22J")[1] == []


def test_22_is_kittys():
    board, scrolled = _run("one\x1b[22J", XTERM)
    assert scrolled == [] and board.capture_text().strip() == "one"
