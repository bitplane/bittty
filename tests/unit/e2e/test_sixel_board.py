"""Sixel images on the board, as xterm 407 (as a VT340, 40x12 cells of 6x13 pixels) placed them.

Each case starts at row 5, column 5 and ends with a cursor report, captured under Xvfb.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.model import VT220

ST = "\x1b\\"


def six(body, params=""):
    return f"\x1bP{params}q{body}{ST}"


def bands(n, sixel="~"):
    return "-".join([sixel * 10] * n)


def _board(model=None):
    board = Board(width=40, height=12, **({"model": model} if model else {}))
    board.set_caps(TerminalCaps(cell_px=(6, 13)))
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _report(sequence):
    board, wire = _board()
    board.feed_host_data((sequence + "\x1b[6n").encode())
    return wire.data[-1]


@pytest.mark.parametrize(
    ("sequence", "report"),
    [
        ("\x1b[5;5H" + six("#1" + bands(1)), "\x1b[5;5R"),  # the cursor ends on the image's last row
        ("\x1b[5;5H" + six("#1" + bands(2) + "-" + "@" * 10), "\x1b[5;5R"),  # 13 pixels: one row
        ("\x1b[5;5H" + six("#1" + bands(2) + "-" + "A" * 10), "\x1b[6;5R"),  # 14: two
        ("\x1b[5;5H" + six("#1" + bands(1) + "-" + "?" * 10), "\x1b[5;5R"),  # a blank band is no height
        ("\x1b[5;5H" + six('"1;1;10;40#1' + bands(1)), "\x1b[8;5R"),  # the declared size counts
        ("\x1b[5;5H" + six('"1;1;10;40'), "\x1b[4;5R"),  # an empty image leaves the cursor a row up
        ("\x1b[5;5H" + six(""), "\x1b[4;5R"),
        ("\x1b[11;5H" + six("#1" + bands(6)), "\x1b[11;5R"),  # each - scrolls once its band reaches the bottom
        ("\x1b[?80h\x1b[5;5H" + six("#1" + bands(1)), "\x1b[5;5R"),  # DECSDM: at the top left, the cursor stays
        ("\x1b[?8452h\x1b[5;5H" + six("#1" + "~" * 13), "\x1b[5;8R"),  # mode 8452: to the image's right
        ("\x1b[?8452h\x1b[5;35H" + six("#1" + "~" * 40), "\x1b[6;1R"),  # past the margin: the next line
        ("\x1b[5;35H" + six("#1" + "~" * 400), "\x1b[5;35R"),
        ("\x1b[5;5H" + six("#1!20~-!20~-!20~"), "\x1b[6;5R"),
        ("\x1b[3;8r\x1b[7;5H" + six("#1" + bands(4)), "\x1b[7;5R"),  # scrolling stays in the region
        ("\x1b[3;8r\x1b[?6h\x1b[2;2H" + six("#1" + bands(1)), "\x1b[2;2R"),
    ],
)
def test_the_cursor_after_an_image(sequence, report):
    assert _report(sequence) == report


def _placements(board):
    page = board.blitter.current_page
    return [(y, band.placement, band.row) for y, row in enumerate(page.bands) for band in row]


def test_the_image_is_placed_at_the_cursor():
    board, _ = _board()
    board.feed_host_data(("\x1b[5;5H" + six("#1" + bands(3))).encode())
    (first, placement, _), *rest = _placements(board)
    assert (first, placement.column, placement.cell) == (4, 4, (6, 13))
    assert (placement.image.width, placement.image.height) == (10, 18)
    assert [(y, row) for y, _, row in rest] == [(5, 1)]


def test_scrolling_takes_the_image_up_with_the_text():
    board, _ = _board()
    board.feed_host_data(("\x1b[11;5H" + six("#1" + bands(6))).encode())
    assert [(y, row) for y, _, row in _placements(board)] == [(8, 0), (9, 1), (10, 2)]


def test_sixel_display_mode_places_it_at_the_top_left():
    board, _ = _board()
    board.feed_host_data(("\x1b[?80h\x1b[5;5H" + six("#1" + bands(1))).encode())
    [(y, placement, _)] = _placements(board)
    assert (y, placement.column) == (0, 0)


def test_a_reset_takes_the_images_away():
    board, _ = _board()
    board.feed_host_data((six("#1" + bands(1)) + "\x1bc").encode())
    assert _placements(board) == []


def test_private_registers_start_afresh_and_shared_ones_carry_over():
    board, _ = _board()
    first, second = six("#1;2;100;0;0#1~"), six("#1~")
    board.feed_host_data((first + second).encode())
    assert _placements(board)[-1][1].image.rgba == bytes((51, 51, 204, 255)) * 6  # power-on blue
    board.feed_host_data(("\x1b[?1070l" + first + second).encode())
    assert _placements(board)[-1][1].image.rgba == bytes((255, 0, 0, 255)) * 6  # the first image's red


def test_without_a_cell_size_the_vt340s_is_used():
    board = Board(width=80, height=24)
    board.feed_host_data(six("~").encode())
    [(_, placement, _)] = _placements(board)
    assert placement.cell == (10, 20)


def test_bittty_says_it_has_sixel():
    board, wire = _board()
    board.feed_host_data(b"\x1b[c")
    assert ";4;" in wire.data[0]


def test_a_terminal_without_sixel_ignores_it():
    board, wire = _board(VT220)
    board.feed_host_data(("\x1b[5;5H" + six("#1" + bands(3)) + "\x1b[6n").encode())
    assert _placements(board) == [] and wire.data == ["\x1b[5;5R"]


def _image_board(after):
    """A 10x24 image (two cells by two rows) at the top left, then `after`."""
    board, _ = _board()
    board.feed_host_data(("\x1b[2;2H" + six("#1" + bands(4)) + after).encode())
    return board


def _erased(board):
    return {(y, frozenset(placement.erased)) for y, placement, _ in _placements(board)}


@pytest.mark.parametrize(
    ("after", "erased"),
    [
        ("", set()),
        ("\x1b[2;3HX", {(1, 0)}),  # text takes its cell, (column, row) of the image, out of it
        ("\x1b[3;3H\x1b[K", {(1, 1)}),  # and so does erasing: EL, ECH, ED
        ("\x1b[3;3H\x1b[3X", {(1, 1)}),
        ("\x1b[3;1H\x1b[J", {(0, 1), (1, 1)}),
    ],
)
def test_writing_and_erasing_take_cells_out_of_the_image(after, erased):
    board = _image_board(after)
    assert _erased(board) == {(1, frozenset(erased)), (2, frozenset(erased))}  # the same on both rows


def test_erasing_all_of_it_takes_the_image_away():
    assert _placements(_image_board("\x1b[2J")) == []
    assert _placements(_image_board("\x1b[2;2HABCD\x1b[3;2HABCD")) == []
