"""Resize and host output share a chunk-boundary transaction.

The board calls its host cable from inside that transaction, so a cable that stalls
holds the board there while another thread tries to get in.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from bittty import Board
from bittty.connections import MemoryConnection


class StallingCable(MemoryConnection):
    """A cable that stalls the first time the board calls `method` on it, until released."""

    def __init__(self, method):
        super().__init__()
        self.method = method
        self.entered, self.release = Event(), Event()

    def stall(self, method):
        if method == self.method and not self.entered.is_set():
            self.entered.set()
            assert self.release.wait(2)

    def write(self, data):
        self.stall("write")
        return super().write(data)

    def resize(self, rows, cols):
        self.stall("resize")
        super().resize(rows, cols)


def _contend(cable, first, second):
    """Run first until it stalls in the cable, then second: second must wait for first to finish."""
    attempted, completed = Event(), Event()

    def contender():
        attempted.set()
        second()
        completed.set()

    with ThreadPoolExecutor(2) as pool:
        holding = pool.submit(first)
        try:
            assert cable.entered.wait(2)
            waiting = pool.submit(contender)
            assert attempted.wait(2)
            assert not completed.wait(0.05)
        finally:
            cable.release.set()
        holding.result(timeout=2)
        waiting.result(timeout=2)


@pytest.mark.parametrize("direct", [False, True])
def test_output_waits_for_both_pages_and_pty_resize(direct):
    board = Board(width=8, height=4)
    cable = StallingCable("resize")  # the last step: both pages are already resized
    board.host.attach(cable)

    def output():
        if direct:
            board.parser.feed("\x1b[6;12HX")
        else:
            board.feed_host_data(b"\x1b[6;12HX")
        assert cable.resizes == [(6, 12)]

    _contend(cable, lambda: board.resize(12, 6), output)
    assert board.blitter.primary_page.get_line_text(5).endswith("X")
    assert (board.blitter.alt_page.width, board.blitter.alt_page.height) == (12, 6)


def test_resize_waits_for_entire_output_chunk():
    board = Board(width=8, height=4)
    cable = StallingCable("write")  # the first cursor report, mid-chunk
    board.host.attach(cable)

    _contend(cable, lambda: board.feed_host_data(b"abc\x1b[6n\r\ndefgh\x1b[6n"), lambda: board.display.resize(4, 2))
    assert cable.data == ["\x1b[1;4R", "\x1b[2;6R"]  # the whole chunk at the old width


def test_host_resize_inside_feed_is_reentrant():
    board = Board(width=8, height=4)
    board.feed_host_data(b"\x1b[8;6;12t\x1b[6;12HX")
    assert (board.width, board.height) == (12, 6)
    assert board.blitter.current_page.get_line_text(5).endswith("X")


@pytest.mark.parametrize("size", [(0, 4), (8, 0), (-1, 4)])
def test_invalid_resize_leaves_state_unchanged(size):
    board = Board(width=8, height=4)
    with pytest.raises(ValueError, match="positive"):
        board.resize(*size)
    assert (board.width, board.height) == (8, 4)
    assert board.blitter.primary_page.width == 8
