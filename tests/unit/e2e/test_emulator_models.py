"""Emulator models grabbed from real terminfo + a live tmux DA query."""

import pytest

from bittty import Board, MemoryConnection, constants
from bittty.keyboard import KeyEvent
from bittty.model import BITTTY, GNOME, KITTY, LINUX, SCREEN, TMUX, URXVT, XTERM, get_model


def _term(model):
    board = Board(width=80, height=24, model=model)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


def test_tmux_reports_its_device_attributes():
    """tmux's input.c: DA1 is a VT100 with AVO; one built with images adds 4, sixel, which it then
    draws itself, and this model does not. DA2 is type 84, 'T'."""
    _, parser, transport = _term(TMUX)
    parser.feed("\x1b[c\x1b[>c")
    assert transport.data == ["\x1b[?1;2c", "\x1b[>84;0;0c"]


def test_gnome_reports_its_live_device_attributes():
    _, parser, transport = _term(GNOME)
    parser.feed("\x1b[c")  # DA1 — verified against gnome-terminal (VTE 0.84)
    parser.feed("\x1b[>c")  # DA2 — type 61, firmware 8400 = VTE version
    assert transport.data == ["\x1b[?61;1;21;22;28c", "\x1b[>61;8400;1c"]


def test_kitty_reports_its_live_device_attributes():
    _, parser, transport = _term(KITTY)
    parser.feed("\x1b[c")  # DA1 — captured from kitty
    parser.feed("\x1b[>c")  # DA2 — firmware 4000 = kitty 0.40
    assert transport.data == ["\x1b[?62;52;c", "\x1b[>1;4000;45c"]


def test_screen_secondary_da_type():
    _, parser, t = _term(SCREEN)
    parser.feed("\x1b[>c")
    assert t.data == ["\x1b[>83;0;0c"]  # 'S'


def test_screen_function_keys_use_ss3_like_xterm():
    board, _, transport = _term(SCREEN)
    board.display.input_key(KeyEvent("f1"))  # F1
    assert transport.data == [f"{constants.ESC}OP"]


def test_urxvt_function_keys_use_tilde_codes():
    board, _, transport = _term(URXVT)
    board.display.input_key(KeyEvent("f1"))  # F1 — rxvt sends CSI 11~, not SS3
    assert transport.data == [f"{constants.ESC}[11~"]


def test_screen_home_key_is_vt220_style():
    board, _, transport = _term(SCREEN)
    board.display.input_key(KeyEvent("home"))  # screen: CSI 1~ (not xterm's CSI H)
    assert transport.data == [f"{constants.ESC}[1~"]


def test_urxvt_home_key():
    board, _, transport = _term(URXVT)
    board.display.input_key(KeyEvent("home"))  # rxvt: CSI 7~
    assert transport.data == [f"{constants.ESC}[7~"]


def test_xterm_now_encodes_the_editing_keypad():
    board, _, transport = _term(XTERM)
    board.display.input_key(KeyEvent("delete"))  # newly added to XTERM_KEYMAP from terminfo
    assert transport.data == [f"{constants.ESC}[3~"]


def test_get_model_resolves_term_names():
    assert get_model("tmux-256color") is TMUX
    assert get_model("screen-256color") is SCREEN
    assert get_model("rxvt-unicode-256color") is URXVT
    assert get_model("xterm-256color") is XTERM
    assert get_model("gnome-256color") is GNOME
    assert get_model("xterm-kitty") is KITTY  # kitty sets a distinctive TERM


def test_get_model_falls_back_through_prefixes():
    assert get_model("xterm-ghostty") is XTERM  # unknown suffix -> nearest family
    assert get_model("totally-unknown") is BITTTY  # -> native default
    assert get_model("") is BITTTY
    assert get_model(None) is BITTTY


# --- what stops CUU, CUD and VPR: a margin the cursor starts inside, or only origin mode's region --- #

REGION = "\x1b[5;10r\x1b[7;3H"  # rows 5-10, the cursor on row 7


def _row(model, sequence):
    board, parser, _ = _term(model)
    parser.feed(REGION + sequence)
    return board.cursor.y + 1


@pytest.mark.parametrize(
    ("model", "rows"),
    [
        (XTERM, (5, 10)),
        (TMUX, (5, 10)),  # screen-write.c screen_write_cursorup and _cursordown
        (SCREEN, (5, 10)),  # ansi.c CursorUp and CursorDown
        (GNOME, (5, 10)),  # vteseq.cc move_cursor_up and _down
        (URXVT, (5, 10)),  # screen.C scr_gotorc
        (KITTY, (1, 24)),  # screen.c screen_ensure_bounds: the margins only in origin mode
        (LINUX, (1, 24)),  # vt.c gotoxy, the same
    ],
)
def test_vertical_moves_and_the_scroll_region(model, rows):
    assert (_row(model, "\x1b[99A"), _row(model, "\x1b[99B")) == rows


@pytest.mark.parametrize(
    ("model", "row"),
    [
        (XTERM, 24),  # charproc.c: CUP to an offset
        (URXVT, 10),  # command.C: CUD
        (KITTY, 24),  # vt-parser.c: CUD
        (LINUX, 24),  # vt.c: CUD
    ],
)
def test_vpr(model, row):
    assert _row(model, "\x1b[99e") == row


@pytest.mark.parametrize("model", [KITTY, LINUX])
def test_origin_mode_holds_vertical_moves_in_the_region(model):
    assert (_row(model, "\x1b[?6h\x1b[3;1H\x1b[99A"), _row(model, "\x1b[?6h\x1b[3;1H\x1b[99E")) == (5, 10)
