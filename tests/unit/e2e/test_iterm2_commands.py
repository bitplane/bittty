"""iTerm2's OSC 1337 commands other than files, as its VT100Terminal.m reads them: a key, and a
value after the first =."""

import base64

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.model import BITTTY, XTERM
from bittty.present import ScrollbackCleared, UserVarChanged, WindowRequest
from tests.unit.helpers import Recorder

ST = "\x1b\\"


def _board(model=BITTTY, height=5):
    board = Board(width=20, height=height, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    return board, wire, recorder


def _feed(board, *parts):
    board.feed_host_data("".join(parts).encode())


def osc(text):
    return f"\x1b]1337;{text}{ST}"


def _rows(board):
    return [board.blitter.current_page.get_line_text(y).rstrip() for y in range(board.height)]


def test_set_user_var():
    board, _, recorder = _board()
    _feed(board, osc("SetUserVar=IS_NVIM=" + base64.b64encode(b"true").decode()), osc("SetUserVar=empty="))
    assert recorder.of(UserVarChanged) == [UserVarChanged("IS_NVIM", "true"), UserVarChanged("empty", "")]


def test_a_user_var_that_is_not_base64_is_ignored():
    board, _, recorder = _board()
    _feed(board, osc("SetUserVar=name=not base64!"))
    assert recorder.of(UserVarChanged) == []


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("yes", "urgent"),
        ("true", "urgent"),
        ("1", "urgent"),
        ("once", "urgent-once"),
        ("no", "not-urgent"),
        ("0", "not-urgent"),
        ("", "not-urgent"),
        ("flash", "flash"),
        ("fireworks", "fireworks"),
    ],
)
def test_request_attention(value, kind):
    board, _, recorder = _board()
    _feed(board, osc(f"RequestAttention={value}"))
    assert recorder.of(WindowRequest) == [WindowRequest(kind)]


def test_steal_focus():
    board, _, recorder = _board()
    _feed(board, osc("StealFocus"))
    assert recorder.of(WindowRequest) == [WindowRequest("focus")]


def test_report_cell_size():
    """In points, height first, and the scale; a venue's pixels at a scale of 1."""
    board, wire, _ = _board()
    board.set_caps(TerminalCaps(cell_px=(7, 15)))
    _feed(board, osc("ReportCellSize"))
    assert wire.data == ["\x1b]1337;ReportCellSize=15;7;1\x1b\\"]


@pytest.mark.parametrize(("value", "shape"), [("0", "block"), ("1", "bar"), ("2", "underline"), ("x", "block")])
def test_cursor_shape(value, shape):
    board, _, _ = _board()
    board.cursor.shape = "underline" if shape == "block" else "block"
    _feed(board, osc(f"CursorShape={value}"))
    assert board.cursor.shape == shape


def test_clear_scrollback_keeps_the_cursors_row():
    """iTerm2's Clear Buffer: history and the screen go but the line being typed on."""
    board, _, recorder = _board()
    _feed(board, "one\r\ntwo\r\n$ ls")
    _feed(board, osc("ClearScrollback"))
    assert _rows(board) == ["$ ls", "", "", "", ""]
    assert (board.cursor.x, board.cursor.y) == (4, 0)
    assert recorder.of(ScrollbackCleared) == [ScrollbackCleared()]


def test_clear_scrollback_keeps_a_prompt_being_typed_at():
    board, _, _ = _board()
    _feed(board, "out\r\n", "\x1b]133;A\x1b\\", "line 1\r\n$ ", "\x1b]133;B\x1b\\", "ls")
    _feed(board, osc("ClearScrollback"))
    assert _rows(board) == ["line 1", "$ ls", "", "", ""]
    assert board.cursor.y == 1


def test_other_models_ignore_them():
    board, wire, recorder = _board(XTERM)
    _feed(board, osc("RequestAttention=yes"), osc("ReportCellSize"))
    assert recorder.of(WindowRequest) == [] and wire.data == []
