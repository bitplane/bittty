"""linux `setterm` CSI...] directives as board hardware registers, and ESC[8]."""

import pytest

from bittty import Board
from bittty.model import LINUX
from bittty.present import Bell, ConsoleRequest
from bittty.style import Color
from tests.unit.helpers import Recorder


def _term():
    board = Board(width=20, height=3)
    return board, board.parser


def _bells(sequence):
    board, parser = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed(sequence + "\x07")
    return recorder.of(Bell)


@pytest.mark.parametrize(
    ("sequence", "pitch", "duration"),
    [
        ("", 750, 125),  # the console's power-on tone
        ("\x1b[10;440]\x1b[11;200]", 440, 200),
        ("\x1b[10;440]\x1b[10]", 750, 125),  # without its value, a tone goes back to the default
        ("\x1b[11;200]\x1b[11]", 750, 125),
        ("\x1b[11;2000]", 750, 0),  # two seconds or more is silence
    ],
)
def test_the_bell_rings_in_the_tone_setterm_sets(sequence, pitch, duration):
    assert _bells(sequence) == [Bell(pitch, duration)]


@pytest.mark.parametrize(
    ("sequence", "blank", "powerdown"),
    [("\x1b[9;5]\x1b[14;30]", 5, 30), ("\x1b[9;90]\x1b[14;61]", 60, 60), ("\x1b[9;5]\x1b[9]", 0, 0)],
)
def test_the_screen_saver_timeouts_are_on_the_port(sequence, blank, powerdown):
    """The chrome reads them when it arms its idle timer; linux tops them out at an hour."""
    board, parser = _term()
    parser.feed(sequence)
    assert (board.display.blank_timeout, board.display.powerdown_timeout) == (blank, powerdown)


@pytest.mark.parametrize(
    ("sequence", "ms"), [("", None), ("\x1b[16;250]", 250), ("\x1b[16;10]", 200), ("\x1b[16]", 200)]
)
def test_the_cursor_blink_rate_is_on_the_port(sequence, ms):
    """None leaves the chrome its own rate; out of range is linux's default, 200 ms."""
    board, parser = _term()
    parser.feed(sequence)
    assert board.display.cursor_blink_ms == ms


def test_setterm_unblank_is_a_request():
    board, parser = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed("\x1b[13]")
    assert recorder.of(ConsoleRequest) == [ConsoleRequest("unblank", 0)]


def test_setterm_console_switch_is_a_signal():
    board, parser = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed("\x1b[12;3]")  # bring console 3 to the front
    parser.feed("\x1b[15]")  # bring the previous console to the front
    requests = [e for e in recorder.events if isinstance(e, ConsoleRequest)]
    assert requests == [ConsoleRequest("switch", 3), ConsoleRequest("previous", 0)]


def test_setterm_8_sets_default_attributes_for_sgr_reset():
    board, parser = _term()
    parser.feed("\x1b[31m")  # red
    parser.feed("\x1b[8]")  # make red the default
    parser.feed("\x1b[34m")  # blue
    parser.feed("\x1b[0m")  # SGR reset -> back to the default (red), not blank
    assert board.style.current.fg == Color("indexed", 1)


def test_default_attributes_cleared_on_ris():
    board, parser = _term()
    parser.feed("\x1b[31m\x1b[8m")  # (harmless) then set default via ESC[8]
    parser.feed("\x1b[31m\x1b[8]")  # red as default
    parser.feed("\x1bc")  # RIS clears the default register
    parser.feed("\x1b[34m\x1b[0m")  # blue, then reset -> plain default, not red
    assert board.style.current.fg is None


def _ink(sequence, model=LINUX):
    """The style the console wrote X in."""
    board = Board(width=20, height=3, model=model)
    board.parser.feed(sequence + "X")
    return board.blitter.current_page.get_cell(board.cursor.x - 1, 0)[0]


@pytest.mark.parametrize(
    ("sequence", "fg"),
    [
        ("\x1b[4m", 6),  # underline is cyan
        ("\x1b[3m", 2),  # italic is green
        ("\x1b[2m", 8),  # half-bright is dark grey
        ("\x1b[3;4;2m", 2),  # italic first, then underline, then half-bright
        ("\x1b[31;4m", 6),  # the colour goes, not just the default one
        ("\x1b[1;5]\x1b[4m", 5),  # setterm 1 picks the underline colour
        ("\x1b[2;1]\x1b[2m", 1),  # setterm 2 the half-bright one
        ("\x1b[4m\x1b[1;4]", 4),  # and the pen changes at once
        ("\x1b[1;16]\x1b[4m", 6),  # there are 16 colours
        ("\x1b[1;4]\x1bc\x1b[4m", 4),  # a reset leaves the console's colours alone
        ("\x1b[31;4m\x1b[24m", 1),  # the attribute off, the colour is back
    ],
)
def test_a_colour_console_shows_attributes_as_colours(sequence, fg):
    """vt.c build_attr: VGA text has no underline, italic or half-bright, so the console swaps the
    foreground for a colour of its own, and the attribute itself never reaches screen memory."""
    style = _ink(sequence)
    assert style.fg == Color("indexed", fg)
    assert not (style.underline or style.italic or style.dim)


def test_bold_survives_the_swap():
    assert _ink("\x1b[1;4m").bold


def test_the_attribute_is_still_set():
    """The swap is in what is written, not in the attributes the host set and can save."""
    board = Board(model=LINUX)
    board.parser.feed("\x1b[31;4m")
    assert board.style.current.underline and board.style.current.fg == Color("indexed", 1)


def test_bittty_draws_its_own_underline():
    style = _ink("\x1b[1;5]\x1b[4m", Board().model)
    assert style.underline and style.fg is None
