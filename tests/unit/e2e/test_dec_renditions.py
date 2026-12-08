"""SGR on DEC's terminals: each has the parameters its manual lists, and some only above VT100 mode.

The VT100 and VT102 user guides list 0, 1, 4, 5 and 7. The VT220 RM (4.9.1) adds 22, 24, 25
and 27. EK-VT3XX-TP-002 (table 7-1) has 8 at every level, and 22 to 28 in VT300 mode only. The
VT420 user guide (ch. 9) has 22 to 27 in VT400 mode only, and no 8. The VT510 RM (table 5-16)
has 0 to 8 and 22 to 28, at every level. A parameter a terminal lacks does nothing; the others
in the same SGR still do."""

import pytest

from bittty import Board
from bittty.model import VT100, VT102, VT220, VT320, VT340, VT420, VT510
from bittty.style import Style

E = "\x1b"
ALL_ON = {"bold", "underline", "blink", "reverse", "conceal"}
TRIED = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "21", "53", "4:3", "31", "41")


def _after(model, sgr: str) -> Style:
    board = Board(width=80, height=24, model=model)
    board.feed_host_data(sgr.encode())
    return board.style.current


def _on(model, sgr: str) -> set[str]:
    style = _after(model, sgr)
    return {
        name for name in ("bold", "dim", "italic", "underline", "blink", "reverse", "conceal") if getattr(style, name)
    }


@pytest.mark.parametrize(
    ("model", "renditions"),
    [
        (VT100, {"1", "4", "5", "7"}),
        (VT102, {"1", "4", "5", "7"}),
        (VT220, {"1", "4", "5", "7"}),
        (VT320, {"1", "4", "5", "7", "8"}),
        (VT340, {"1", "4", "5", "7", "8"}),
        (VT420, {"1", "4", "5", "7"}),
        (VT510, {"1", "4", "5", "7", "8"}),
    ],
)
def test_what_each_dec_model_renders(model, renditions):
    assert {sgr for sgr in TRIED if _after(model, f"{E}[{sgr}m") != Style()} == renditions


@pytest.mark.parametrize(
    ("model", "level", "left"),
    [
        (VT100, "", ALL_ON - {"conceal"}),
        (VT220, "", set()),
        (VT220, "61", set()),  # its manual gives them no level
        (VT340, "", set()),
        (VT340, "61", ALL_ON),
        (VT420, "", set()),
        (VT420, "61", ALL_ON - {"conceal"}),
        (VT510, "61", set()),
    ],
)
def test_what_turns_renditions_off(model, level, left):
    select = f'{E}[{level}"p' if level else ""
    assert _on(model, f"{select}{E}[1;4;5;7;8m{E}[22;24;25;27;28m") == left


def test_the_parameters_a_terminal_has_still_apply_beside_those_it_lacks():
    assert _on(VT420, f"{E}[3;1;9;4;53m") == {"bold", "underline"}


def test_a_colour_s_arguments_are_parameters_of_their_own():
    """38 is nothing to a DEC terminal, so the 5 and 1 after it are blinking and bold."""
    assert _on(VT420, f"{E}[38;5;1m") == {"blink", "bold"}


def test_an_sgr_of_nothing_it_has_leaves_the_attributes_alone():
    assert _on(VT420, f"{E}[1m{E}[3m") == {"bold"}
