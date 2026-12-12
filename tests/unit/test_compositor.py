"""What the compositor gives any terminal (chrome) to draw: rows of cells in the colours to draw them
in, only those changed, and where the venue's own cursor goes."""

from bittty import Board, TerminalCaps
from bittty.model import VT340, XTERM
from bittty.style import Color
from bittty.terminals.base import Terminal
from bittty.terminals.compositor import Compositor

TRUECOLOR = TerminalCaps(color_depth="truecolor")


def _compositor(model, caps=TRUECOLOR):
    terminal = Terminal(Board(width=10, height=3, model=model))
    terminal.attach()
    terminal.set_caps(caps)
    return terminal.board, Compositor(terminal)


def _text(cells):
    return "".join(char for _, char in cells)


def test_the_first_frame_draws_every_row_and_the_next_only_those_changed():
    board, compositor = _compositor(XTERM)
    board.feed_host_data(b"one\r\ntwo")
    assert [_text(row).rstrip() for row in compositor.frame(10, 3).rows.values()] == ["one", "two", ""]
    board.feed_host_data(b"\x1b[3;1Hsix")
    assert {y: _text(row).rstrip() for y, row in compositor.frame(10, 3).rows.items()} == {2: "six"}


def test_a_row_is_drawn_to_the_venues_width_in_the_boards_colours():
    board, compositor = _compositor(XTERM)
    row = compositor.frame(10, 3).rows[0]
    assert len(row) == 10 and row[0][0].bg == Color("rgb", XTERM.palette.background)


def test_an_xterm_leaves_the_cursor_to_the_venue():
    board, compositor = _compositor(XTERM)
    board.feed_host_data(b"\x1b[2;3H")
    assert compositor.frame(10, 3).cursor == (2, 1)


def test_a_vt340_draws_its_cursor_into_the_row_in_the_partners():
    board, compositor = _compositor(VT340)
    board.feed_host_data(b"\x1b[2;3H")
    frame = compositor.frame(10, 3)
    assert frame.cursor is None
    assert frame.rows[1][2][0].bg == Color("rgb", (117, 117, 117))


def test_the_cells_beside_a_drawn_cursor_keep_the_boards_colours():
    board, compositor = _compositor(VT340)
    board.feed_host_data(b"\x1b[2;3H")
    row = compositor.frame(10, 3).rows[1]
    assert [style.bg for style, _ in row[1:4]] == [Color("rgb", (0, 0, 0)), Color("rgb", (117, 117, 117))] + [
        Color("rgb", (0, 0, 0))
    ]


def test_a_vt340s_blinking_text_asks_for_a_frame_when_its_phase_changes():
    board, compositor = _compositor(VT340)
    board.feed_host_data(b"\x1b[5mX\x1b[25m\x1b[3;1H")
    assert compositor.frame(10, 3).rows[0][0][0].bg == Color("rgb", (0, 0, 0))
    assert compositor.tick(compositor.blink_ms / 1000)
    assert compositor.frame(10, 3).rows[0][0][0].bg == Color("rgb", (117, 117, 117))


def test_an_xterm_never_asks_for_a_frame_to_blink():
    board, compositor = _compositor(XTERM)
    board.feed_host_data(b"\x1b[5mX")
    compositor.frame(10, 3)
    assert not compositor.tick(compositor.blink_ms / 1000)
    assert compositor.frame(10, 3).rows == {}


def test_while_the_tube_is_up_it_covers_every_row_and_there_is_no_cursor():
    board, compositor = _compositor(XTERM)
    board.feed_host_data(b"\x1b[?38h")  # DECTEK
    assert compositor.show_tek(True, 10, 3)
    frame = compositor.frame(10, 3)
    assert frame.tek and frame.cursor is None and sorted(frame.rows) == [0, 1, 2]
