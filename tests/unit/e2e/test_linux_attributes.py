"""The linux console's character attributes, as drivers/tty/vt/vt.c keeps them.

csi_m reads SGR into the console's state; build_attr folds that into a VGA attribute byte:
16 foreground colours, 8 background ones and a blink bit. Bold is the bright foreground.
"""

import pytest

from bittty import Board
from bittty.model import LINUX
from bittty.style import Color, Style


def _cell(sequence, model=LINUX):
    """The style the console wrote X in."""
    board = Board(width=40, height=3, model=model)
    board.parser.feed(sequence + "X")
    return board.blitter.current_page.get_cell(board.cursor.x - 1, 0)[0]


def _colours(sequence):
    style = _cell(sequence)
    return (style.fg and style.fg.value, style.bg and style.bg.value)


@pytest.mark.parametrize(
    ("sequence", "fg", "bg"),
    [
        ("\x1b[31m", 1, None),
        ("\x1b[1;31m", 9, None),  # bold is the intensity bit: bright red
        ("\x1b[1m", 15, None),  # and the console's own white turns bright
        ("\x1b[91m", 9, None),  # SGR 90-97 are a colour and bold
        ("\x1b[1;2m", 8, None),  # bold and half-bright are one setting: the last wins
        ("\x1b[2;1m", 15, None),
        ("\x1b[1;4m", 14, None),  # bright cyan: bold flips the underline colour too
        ("\x1b[104m", None, 4),  # a background has no intensity: 100-107 are the dark ones
        ("\x1b[31;7m", 0, 1),  # reverse swaps the hues
        ("\x1b[1;31;7m", 8, 1),  # but the intensity bit stays put, so bold reverse red is grey on red
    ],
)
def test_the_attribute_byte(sequence, fg, bg):
    assert _colours(sequence) == (fg, bg)


def test_only_colours_and_blink_reach_the_screen():
    style = _cell("\x1b[1;2;3;4;7m")
    assert not (style.bold or style.dim or style.italic or style.underline or style.reverse)


def test_blink_is_the_background_bit():
    style = _cell("\x1b[5;44m")
    assert (style.blink, style.bg) == (True, Color("indexed", 4))


@pytest.mark.parametrize(
    ("sequence", "fg", "bg"),
    [
        ("\x1b[38;5;196m", 9, None),  # rgb_foreground: the hue of each channel past half the brightest,
        ("\x1b[38;2;0;0;128m", 4, None),  # and bold when the brightest is past 0xaa
        ("\x1b[38;2;50;50;50m", 8, None),  # a dark grey is black made bright
        ("\x1b[38;5;1;1m", 9, None),
        ("\x1b[1;38;5;1m", 1, None),  # an extended colour sets the intensity, so it undoes the bold
        ("\x1b[48;5;15m", None, 7),  # rgb_background: each channel's top bit, so never bright
        ("\x1b[48;2;255;100;0m", None, 1),
        ("\x1b[38:5:2m", 2, None),  # a colon separates after 38, 48 or 58
        ("\x1b[58:5:4m", 6, None),  # 58 is no command: its arguments are read as SGRs (5 blink, 4 underline)
    ],
)
def test_colours_come_down_to_sixteen(sequence, fg, bg):
    assert _colours(sequence) == (fg, bg)


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[31;4:3m",  # a colon anywhere else lands in csi-ignore
        "\x1b[" + "1;" * 16 + "31m",  # as does a seventeenth parameter
    ],
)
def test_the_whole_sgr_is_ignored(sequence):
    assert _cell(sequence) == Style()


def test_sgr_21_is_underline():
    assert _colours("\x1b[21m") == (6, None)


@pytest.mark.parametrize(
    ("sequence", "fg", "bg"),
    [
        ("\x1b[4m\x1b[8]", 6, None),  # setterm 8 keeps the byte: the underline's colour, not the underline
        ("\x1b[4m\x1b[8]\x1b[24m", 6, None),
        ("\x1b[31;7m\x1b[8]\x1b[27m", 0, 1),  # reversed for good
        ("\x1b[1m\x1b[8]\x1b[22m", 15, None),  # bright for good
        ("\x1b[34;41m\x1b[8]\x1b[32;42m\x1b[39;49m", 4, 1),  # SGR 39 and 49 take the default's colours
        ("\x1b[34;41m\x1b[8]\x1b[1m", 12, 1),
        ("\x1b[34m\x1b[8]\x1bc", 4, None),  # reset_terminal leaves the default alone
    ],
)
def test_setterm_8_makes_the_written_colours_the_default(sequence, fg, bg):
    assert _colours(sequence) == (fg, bg)


def test_blink_made_the_default_blinks_until_blink_flips_it():
    assert _cell("\x1b[5m\x1b[8]").blink
    assert not _cell("\x1b[5m\x1b[8]\x1b[5m").blink  # build_attr XORs the blink bit


def test_erasing_paints_the_default_background():
    board = Board(width=4, height=2, model=LINUX)
    board.parser.feed("\x1b[44m\x1b[8]\x1b[0m\x1b[2J")
    assert board.blitter.current_page.get_cell(0, 0)[0].bg == Color("indexed", 4)


def test_bittty_keeps_its_attributes():
    style = _cell("\x1b[1;4;38;5;196m", Board().model)
    assert (style.bold, style.underline, style.fg) == (True, True, Color("indexed", 196))
