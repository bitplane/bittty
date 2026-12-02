"""XTWINOPS window manipulation: state stored as console registers, plus reports."""

import pytest

from bittty import Board, MemoryConnection, constants
from bittty.caps import TerminalCaps
from bittty.present import WindowRequest
from tests.unit.helpers import Recorder


def _term(width=80, height=24):
    board = Board(width=width, height=height)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


def test_iconify_state():
    board, parser, _ = _term()
    parser.feed("\x1b[2t")  # iconify
    assert board.console.window_iconified is True
    parser.feed("\x1b[1t")  # de-iconify
    assert board.console.window_iconified is False


def test_move_and_report_position():
    board, parser, transport = _term()
    parser.feed("\x1b[3;120;40t")  # move window to (120, 40)
    assert board.console.window_position == (120, 40)
    parser.feed("\x1b[13t")  # report position
    assert transport.data[-1] == "\x1b[3;120;40t"


def test_report_iconify_state():
    board, parser, transport = _term()
    parser.feed("\x1b[11t")  # report — not iconified
    assert transport.data[-1] == "\x1b[1t"
    parser.feed("\x1b[2t\x1b[11t")  # iconify then report
    assert transport.data[-1] == "\x1b[2t"


def test_maximize_and_fullscreen():
    board, parser, _ = _term()
    parser.feed("\x1b[9;1t")  # maximize
    assert board.console.window_maximized == "both"
    parser.feed("\x1b[9;2t")  # maximize vertically
    assert board.console.window_maximized == "vertically"
    parser.feed("\x1b[9;3t")  # and horizontally
    assert board.console.window_maximized == "horizontally"
    parser.feed("\x1b[9;0t")  # restore
    assert board.console.window_maximized == ""
    parser.feed("\x1b[10;1t")  # fullscreen on
    assert board.console.window_fullscreen is True
    parser.feed("\x1b[10;2t")  # fullscreen toggle -> off
    assert board.console.window_fullscreen is False


def test_raise_lower_refresh_are_signals():
    board, parser, _ = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed("\x1b[5t\x1b[6t\x1b[7t")
    requests = [e for e in recorder.events if isinstance(e, WindowRequest)]
    assert requests == [WindowRequest("raise"), WindowRequest("lower"), WindowRequest("refresh")]


def test_report_window_title():
    board, parser, transport = _term()
    parser.feed("\x1b]2;hello\x07")  # set title
    parser.feed("\x1b[21t")  # report window title
    assert transport.data[-1] == "\x1b]lhello\x1b\\"


def test_resize_to_lines():
    board, parser, _ = _term()
    parser.feed("\x1b[40t")  # Ps >= 24 -> resize to 40 lines
    assert board.height == 40


# What xterm 407 answered under Xvfb, at 80x24 in a 6x13 font on a 1024x768 screen; its window,
# with its border, was 484x316.
XTERM_CAPS = TerminalCaps(cell_px=(6, 13), window_px=(484, 316), screen_px=(1024, 768))


def test_pixel_and_screen_reports_as_xterm_gives_them():
    board, parser, transport = _term()
    board.set_caps(XTERM_CAPS)
    parser.feed("\x1b[14t\x1b[14;2t\x1b[15t\x1b[16t\x1b[18t\x1b[19t")
    assert transport.data == [
        "\x1b[4;312;480t",  # the text area: its cells
        "\x1b[4;316;484t",  # the window
        "\x1b[5;768;1024t",  # the screen
        "\x1b[6;13;6t",
        "\x1b[8;24;80t",
        "\x1b[9;59;170t",  # the screen, in cells
    ]


def test_without_the_venues_cells_the_text_area_is_the_window():
    board, parser, transport = _term()
    board.set_caps(TerminalCaps(window_px=(640, 480)))
    parser.feed("\x1b[14t\x1b[15t\x1b[19t")
    assert transport.data == ["\x1b[4;480;640t", "\x1b[5;480;640t", "\x1b[9;24;80t"]


@pytest.mark.parametrize(
    ("resize", "size"),
    [
        ("\x1b[8;10t", (80, 10)),  # a size left out stays
        ("\x1b[8;;40t", (40, 24)),
        ("\x1b[8;12;0t", (170, 12)),  # 0 is the screen's (xterm 407 takes its border off)
        ("\x1b[8;0;50t", (50, 59)),
        ("\x1b[8t", (80, 24)),
        ("\x1b[4;200;300t", (50, 15)),  # pixels: as many cells as fit
        ("\x1b[4;;402t", (67, 24)),
        ("\x1b[4;0;0t", (170, 59)),
    ],
)
def test_resizing_as_xterm_does(resize, size):
    board, parser, _ = _term()
    board.set_caps(XTERM_CAPS)
    parser.feed(resize)
    assert (board.width, board.height) == size


def test_resizing_in_pixels_needs_the_cells_size():
    board, parser, _ = _term()
    parser.feed("\x1b[4;200;300t")
    assert (board.width, board.height) == (80, 24)


def _titles(board):
    return board.title.title, board.title.icon_title


def test_saving_one_title_restores_that_one():
    """xterm 407: a title the stack did not save stays as it is."""
    board, parser, _ = _term()
    parser.feed("\x1b]0;base\x07\x1b[22;2t\x1b]0;new\x07\x1b[23;0t")
    assert _titles(board) == ("base", "new")


def test_a_title_not_saved_comes_from_an_older_slot():
    board, parser, _ = _term()
    parser.feed("\x1b]1;i1\x07\x1b]2;w1\x07\x1b[22;1t\x1b]1;i2\x07\x1b]2;w2\x07\x1b[22;2t\x1b]0;zz\x07\x1b[23;0t")
    assert _titles(board) == ("w2", "i1")


def test_restoring_only_the_icon_title():
    board, parser, _ = _term()
    parser.feed("\x1b]0;saved\x07\x1b[22t\x1b]0;new\x07\x1b[23;1t")
    assert _titles(board) == ("new", "saved")


def test_a_slot_keeps_its_titles_when_read():
    board, parser, _ = _term()
    parser.feed("\x1b]0;s3\x07\x1b[22;0;3t\x1b]0;other\x07\x1b[23;0;3t")
    assert _titles(board) == ("s3", "s3")
    parser.feed("\x1b]0;x\x07\x1b[23;0;3t")
    assert _titles(board) == ("s3", "s3")


def test_slots_past_ten_go_round():
    board, parser, _ = _term()
    parser.feed("\x1b]0;s12\x07\x1b[22;0;12t\x1b]0;o\x07\x1b[23;0;2t")
    assert _titles(board) == ("s12", "s12")


def test_pixel_reports_from_terminal_caps():
    board, parser, transport = _term()
    board.set_caps(TerminalCaps(cell_px=(8, 16), window_px=(640, 480)))
    parser.feed("\x1b[14t")  # the text area in pixels: its cells
    assert transport.data[-1] == "\x1b[4;384;640t"
    parser.feed("\x1b[16t")  # cell size in pixels
    assert transport.data[-1] == "\x1b[6;16;8t"
    parser.feed("\x1b[15t")  # screen size in pixels: the window's, with no screen size known
    assert transport.data[-1] == "\x1b[5;480;640t"


def test_pixel_reports_zero_without_caps():
    board, parser, transport = _term()
    parser.feed("\x1b[16t")  # no caps pushed -> 0;0
    assert transport.data[-1] == "\x1b[6;0;0t"


def test_host_requested_resize_is_bounded():
    """XTWINOPS 8 and DECSLPP take dimensions off the wire.

    `CSI 8;99999;99999 t` asked for a ten-billion-cell grid and took the
    embedding process with it. The chrome's own resizes stay unbounded — those
    are physical facts, not requests from the child.
    """
    board = Board(width=80, height=24)

    board.parser.feed("\x1b[8;99999;99999t")
    assert (board.width, board.height) == (constants.MAX_HOST_COLUMNS, constants.MAX_HOST_ROWS)

    board.parser.feed("\x1b[999999999t")  # DECSLPP
    assert board.height == constants.MAX_HOST_ROWS

    # A chrome-reported resize is a physical fact and is not clamped.
    board.resize(2000, 1500)
    assert (board.width, board.height) == (2000, 1500)
