import pytest

from bittty import Board
from bittty.model import SCREEN, TMUX, XTERM
from bittty.operations import Operation


def test_title_device_owns_title_state():
    board = Board(width=20, height=5)
    title = board.title

    title.set_title("Window")
    title.set_icon_title("Icon")

    assert title.title == "Window"
    assert title.icon_title == "Icon"
    assert board.title.title == "Window"
    assert board.title.icon_title == "Icon"


def test_title_device_handles_title_operations():
    board = Board(width=20, height=5)
    title = board.title

    board.handle_operation(Operation("SET_ICON_AND_WINDOW_TITLE", ("Both",), "\x1b]0;Both\x07"))
    assert (title.title, title.icon_title) == ("Both", "Both")

    board.handle_operation(Operation("SET_WINDOW_TITLE", ("Window",), "\x1b]2;Window\x07"))
    assert (title.title, title.icon_title) == ("Window", "Both")

    board.handle_operation(Operation("SET_ICON_TITLE", ("Icon",), "\x1b]1;Icon\x07"))
    assert (title.title, title.icon_title) == ("Window", "Icon")


@pytest.mark.parametrize(("model", "title"), [(SCREEN, "vim"), (TMUX, "Terminal")])
def test_screen_and_tmux_take_a_title_between_esc_k_and_st(model, title):
    """screen's ESC k title ESC \\ (oh-my-zsh and byobu send it when TERM is screen or tmux). tmux
    reads it too, but names nothing while allow-rename is off, as it is by default."""
    board = Board(width=20, height=5, model=model)
    board.parser.feed("\x1bkvim\x1b\\x")
    assert board.title.title == title
    assert board.blitter.current_page.get_line_text(0).rstrip() == "x"


def test_xterm_prints_what_follows_esc_k():
    board = Board(width=20, height=5, model=XTERM)
    board.parser.feed("\x1bkvim\x1b\\x")
    assert board.title.title == "Terminal"
    assert board.blitter.current_page.get_line_text(0).rstrip() == "vimx"
