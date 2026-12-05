"""GNU screen and tmux as terminals: the strings they read their own way, and their controls.

What they did was seen in screen 4.9.1 and tmux 3.6a, each run alone and read back (the window's
title, and the screen by hardcopy and capture-pane); their sources say why (screen's ansi.c,
tmux's input.c)."""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import SCREEN, TMUX
from bittty.present import CursorBlinkChanged, TitleChanged, WindowRequest
from tests.unit.helpers import Recorder

E, ST = "\x1b", "\x1b\\"


def _run(model, text):
    board = Board(width=80, height=6, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(text.encode())
    return board, wire, recorder


def _rows(board):
    return [board.blitter.current_page.get_line_text(row).rstrip() for row in range(3)]


def _title(recorder):
    titles = recorder.of(TitleChanged)
    return titles[-1].title if titles else None


# (what was sent, the title after, the first rows after); None: the title never changed.
@pytest.mark.parametrize(
    ("model", "text", "title", "rows"),
    [
        # screen ends an OSC at any control but ^E, which goes unperformed.
        (SCREEN, E + "]2;ab\nzz\x07after", "ab", ["zzafter", "", ""]),
        (SCREEN, E + "]2;abc\x18xyz", "abc", ["xyz", "", ""]),
        (SCREEN, E + "]2;abc" + E + "Dxyz", None, ["", "", ""]),  # ESC D is in the string, which goes on
        # Its other strings end only at ST; ESC k drops the controls.
        (SCREEN, E + "kname\x07more" + ST + "after", "namemore", ["after", "", ""]),
        (SCREEN, E + "kna\x0eme" + ST + "after", "name", ["after", "", ""]),
        (SCREEN, E + "kname\x18after", None, ["", "", ""]),
        (SCREEN, E + '"kaname' + ST + "after", "kaname", ["after", "", ""]),  # ESC " is ESC k
        (SCREEN, E + "!global msg" + ST + "after", None, ["after", "", ""]),  # a message to every display
        # tmux drops controls inside an OSC; BEL, CAN, SUB and any ESC end it, and it is performed.
        (TMUX, E + "]2;ab\nzz\x07after", "abzz", ["after", "", ""]),
        (TMUX, E + "]2;a\x0eb\x07after", "ab", ["after", "", ""]),
        (TMUX, E + "]2;abc\x18xyz", "abc", ["xyz", "", ""]),
        (TMUX, E + "]2;abc\x1axyz", "abc", ["xyz", "", ""]),
        (TMUX, E + "]2;abc" + E + "Dxyz", "abc", ["", "xyz", ""]),  # and the ESC begins the next
        # Its ESC k is a string too, but allow-rename is off: the name goes nowhere.
        (TMUX, E + "kname\x07more" + ST + "after", None, ["after", "", ""]),
        (TMUX, E + "kname\x18after", None, ["after", "", ""]),
        (TMUX, E + "!global msg" + ST + "after", None, ["lobal msgafter", "", ""]),  # no string: ESC ! g
    ],
)
def test_strings_end_as_the_multiplexer_ends_them(model, text, title, rows):
    board, _, recorder = _run(model, text)
    assert (_title(recorder), _rows(board)) == (title, rows)


@pytest.mark.parametrize(
    ("text", "rows"),
    [
        ("ab\x0ccd", ["abcd", "", ""]),  # FF does nothing (Special has no case for it)
        ("abc" + E + "[H" + E + "[3J", ["", "", ""]),  # ED above 2 is ED 0
        ("abcdef" + E + "[1;3H" + E + "[3K", ["ab", "", ""]),  # EL takes its mode modulo 3
        ("x" * 80 + "\tY", ["x" * 80, " " * 8 + "Y", ""]),  # a tab at the margin goes to the next line first
        ("ab\r\ncd" + E + "[2^", ["", "", "ab"]),  # CSI ^ scrolls down, as ISO 6429 spells SD
        ("main" + E + "[?1049halt", ["mainalt", "", ""]),  # the alternate screens are off (altscreen off)
    ],
)
def test_screens_controls(text, rows):
    board, _, _ = _run(SCREEN, text)
    assert _rows(board) == rows


def test_screens_visual_bell():
    _, _, recorder = _run(SCREEN, E + "g")
    assert recorder.of(WindowRequest) == [WindowRequest("flash")]


def test_screen_reports_its_line_as_a_vt100_does():
    _, wire, _ = _run(SCREEN, E + "[x" + E + "[1x")
    assert wire.data == [E + "[2;1;1;112;112;1;0x", E + "[3;1;1;112;112;1;0x"]


def test_screen_hides_the_cursor_as_a_97801_does():
    board, _, _ = _run(SCREEN, E + "[6p")
    assert not board.modes.cursor_visible
    board.feed_host_data(f"{E}[7p".encode())
    assert board.modes.cursor_visible


@pytest.mark.parametrize("model", [SCREEN, TMUX])
def test_mode_34_reset_makes_the_cursor_very_visible(model):
    """cvvis, which both send to the terminal outside as its terminfo says: xterm's blinks it."""
    _, _, recorder = _run(model, E + "[34l" + E + "[34h")
    assert recorder.of(CursorBlinkChanged) == [CursorBlinkChanged(True), CursorBlinkChanged(False)]


def test_tmux_never_turns_modify_other_keys_on():
    """extended-keys is off by default, and input.c then drops XTMODKEYS."""
    board, wire, _ = _run(TMUX, E + "[>4;2m")
    board.display.input_key(KeyEvent("a", KeyModifiers.CTRL))
    assert wire.data == ["\x01"]
