"""The mouse vocabulary a chrome reports in, and xterm's numbering of its buttons on the wire."""

import pytest

from bittty import Board, KeyModifiers, MemoryConnection, MouseButton, MouseEvent
from bittty.mouse import button_from_xterm, xterm_button


def sgr_board(setup="\x1b[?1000h\x1b[?1006h"):
    board = Board(width=20, height=5)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.parser.feed(setup)
    return board, wire


@pytest.mark.parametrize(
    "button,code",
    [
        (MouseButton.LEFT, 0),
        (MouseButton.RIGHT, 2),
        (MouseButton.WHEEL_UP, 64),
        (MouseButton.WHEEL_RIGHT, 67),
        (MouseButton.BACK, 128),
        (MouseButton.BUTTON_11, 131),
    ],
)
def test_buttons_report_in_xterms_numbering(button, code):
    board, wire = sgr_board()
    board.display.input_mouse(MouseEvent(4, 2, "press", button))
    assert wire.data == [f"\x1b[<{code};4;2M"]


@pytest.mark.parametrize("button", list(MouseButton))
def test_xterm_numbering_reads_back(button):
    assert button_from_xterm(xterm_button(button)) is button


def test_xterm_code_three_names_no_button():
    assert button_from_xterm(3) is None


@pytest.mark.parametrize(
    "modifiers,bits",
    [(KeyModifiers.SHIFT, 4), (KeyModifiers.ALT, 8), (KeyModifiers.META, 8), (KeyModifiers.CTRL, 16)],
)
def test_modifiers_are_the_keyboards(modifiers, bits):
    board, wire = sgr_board()
    board.display.input_mouse(MouseEvent(1, 1, "press", MouseButton.LEFT, modifiers))
    assert wire.data == [f"\x1b[<{bits};1;1M"]


def test_a_wheel_notch_is_not_a_drag():
    board, wire = sgr_board("\x1b[?1002h\x1b[?1006h")
    board.display.input_mouse(MouseEvent(1, 1, "press", MouseButton.WHEEL_DOWN))
    board.display.input_mouse(MouseEvent(2, 1, "move"))
    assert wire.data == ["\x1b[<65;1;1M"]


def test_the_locator_ignores_the_wheel():
    board, wire = sgr_board("\x1b[1'z\x1b[1'{")  # locator on, report button downs
    board.display.input_mouse(MouseEvent(1, 1, "press", MouseButton.WHEEL_UP))
    board.display.input_mouse(MouseEvent(1, 1, "press", MouseButton.LEFT))
    assert wire.data == ["\x1b[2;4;1;1;1&w"]


@pytest.mark.parametrize(
    "event_type,button", [("press", None), ("release", None), ("move", MouseButton.LEFT), ("click", MouseButton.LEFT)]
)
def test_a_press_or_release_names_its_button_and_a_move_does_not(event_type, button):
    with pytest.raises(ValueError):
        MouseEvent(1, 1, event_type, button)
