"""Marks a shell puts in its output: FinalTerm's OSC 133 as the semantic-prompts spec extends it,
VS Code's OSC 633, iTerm2's SetMark and ConEmu's prompt (OSC 9 ; 12). Each is kept on the row it
was made on, at its column, and goes with the row into scrollback."""

import pytest

from bittty import Board, MemoryConnection
from bittty.marks import Mark
from bittty.model import BITTTY, KITTY, XTERM
from bittty.present import CwdChanged, MarkPlaced, RowsScrolledOff
from bittty.terminals.scrollback import ScrollbackLine
from bittty.video import PLAIN
from tests.unit.helpers import Recorder

ST = "\x1b\\"


def _board(model=BITTTY, width=20, height=4):
    board = Board(width=width, height=height, model=model)
    board.host.attach(MemoryConnection())
    recorder = Recorder()
    board.display.attach(recorder)
    return board, recorder


def _feed(board, *parts):
    board.feed_host_data("".join(parts).encode())


def osc(command):
    return f"\x1b]{command}{ST}"


def _marks(board, y):
    return board.blitter.current_page.marks[y]


@pytest.mark.parametrize(
    ("command", "mark"),
    [
        ("133;A", Mark("prompt")),
        ("133;A;aid=42;cl=m", Mark("prompt", (("aid", "42"), ("cl", "m")))),
        ("133;N;aid=42", Mark("prompt", (("aid", "42"),))),  # A that may end a command of the same aid first
        ("133;P;k=r", Mark("prompt", (("k", "r"),))),
        ("133;B", Mark("input")),
        ("133;I", Mark("input")),  # input to the end of the line
        ("133;C", Mark("output")),
        ("133;C;cmdline_url=ls%20-l", Mark("output", (("cmdline_url", "ls%20-l"),), command="ls -l")),
        ("133;C;cmdline=ls\\ -l", Mark("output", (("cmdline", "ls\\ -l"),), command="ls -l")),  # bash's %q
        ("133;D", Mark("end")),
        ("133;D;0", Mark("end", status="0")),
        ("133;D;1;err=", Mark("end", (("err", ""),), status="1")),
        ("633;A", Mark("prompt")),
        ("633;D;2", Mark("end", status="2")),
        ("633;E;ls\\x20-l\\x3b\\\\;n0nce", Mark("command", (("nonce", "n0nce"),), command="ls -l;\\")),
        ("633;SetMark;Id=a;Hidden", Mark("bookmark", (("Id", "a"), ("Hidden", "")))),
        ("1337;SetMark", Mark("bookmark")),
        ("9;12", Mark("prompt")),
    ],
)
def test_each_mark_is_kept_on_its_row_at_its_column(command, mark):
    board, recorder = _board()
    _feed(board, "\x1b[2;1H", osc(command))
    assert _marks(board, 1) == ((0, mark),)
    assert recorder.of(MarkPlaced) == [MarkPlaced(mark, 1, 0)]


@pytest.mark.parametrize(
    ("status", "options", "failed"),
    [
        (None, (), None),
        ("0", (), False),
        ("1", (), True),
        ("0", (("err", "CANCEL"),), True),
        ("1", (("err", ""),), False),
    ],
)
def test_whether_a_command_failed(status, options, failed):
    """The spec: err= wins over the exit status; any value but an empty one is a failure."""
    assert Mark("end", options, status=status).failed is failed


def test_an_option_by_name():
    mark = Mark("prompt", (("aid", "42"), ("k", "s")))
    assert (mark.option("k"), mark.option("cl"), mark.option("cl", "line")) == ("s", "", "line")


def test_a_whole_prompt():
    board, _ = _board()
    _feed(board, osc("133;A"), "$ ", osc("133;B"), "ls", "\r\n", osc("133;C"), "a b\r\n", osc("133;D;0"))
    assert [_marks(board, y) for y in range(3)] == [
        ((0, Mark("prompt")), (2, Mark("input"))),
        ((0, Mark("output")),),
        ((0, Mark("end", status="0")),),
    ]


def test_a_prompt_drawn_again_replaces_its_mark():
    board, _ = _board()
    _feed(board, osc("133;A"), "$ ", "\r", osc("133;A"), "$ ")
    assert _marks(board, 0) == ((0, Mark("prompt")),)


def test_erasing_where_a_mark_is_takes_it_away():
    board, _ = _board()
    _feed(board, osc("133;A"), "$ ", osc("133;B"), "\x1b[2G\x1b[K")
    assert _marks(board, 0) == ((0, Mark("prompt")),)
    _feed(board, "\r\x1b[K")
    assert _marks(board, 0) == ()


def test_marks_move_with_their_rows_and_scroll_off_with_them():
    board = Board(width=20, height=2, model=BITTTY)
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    _feed(board, osc("133;A"), "$ \r\n", "out\r\n")
    assert _marks(board, 0) == ()
    [scrolled] = recorder.of(RowsScrolledOff)
    assert scrolled.lines[0].marks == ((0, Mark("prompt")),)


def test_scrollback_keeps_a_marks_cell_across_the_rows_of_a_line():
    first = ScrollbackLine.of([(PLAIN, "a")] * 3, marks=((0, Mark("prompt")),))
    second = ScrollbackLine.of([(PLAIN, "b")] * 2, marks=((1, Mark("input")),))
    assert ScrollbackLine.join([first, second]).marks == ((0, Mark("prompt")), (4, Mark("input")))


def test_reflow_keeps_a_mark_on_its_cell():
    board, _ = _board(width=10)
    _feed(board, "abcdefghijk", osc("133;B"))  # the mark is on the second row, after the k
    assert _marks(board, 1) == ((1, Mark("input")),)
    board.resize(20, 4)
    assert _marks(board, 0) == ((11, Mark("input")),)


@pytest.mark.parametrize(("text", "cursor"), [("abc", (0, 1)), ("", (0, 0))])
def test_a_fresh_line(text, cursor):
    """The spec's OSC 133 ; L, and A before its mark: a new line unless at the first column."""
    for command in ("133;L", "133;A"):
        board, _ = _board()
        _feed(board, text, osc(command))
        assert (board.cursor.x, board.cursor.y) == cursor


def test_kitty_makes_no_fresh_line():
    """kitty's shell_prompt_marking does not move the cursor, and ignores L."""
    board, _ = _board(KITTY)
    _feed(board, "abc", osc("133;L"), osc("133;A"))
    assert (board.cursor.x, board.cursor.y) == (3, 0) and _marks(board, 0) == ((3, Mark("prompt")),)


@pytest.mark.parametrize(
    ("command", "uri"),
    [("633;P;Cwd=/home/me", "file:///home/me"), ("1337;CurrentDir=/home/me", "file:///home/me")],
)
def test_a_working_directory_from_a_path(command, uri):
    board, recorder = _board()
    _feed(board, osc(command))
    assert recorder.of(CwdChanged) == [CwdChanged(uri)]


def test_xterm_has_no_marks():
    """xterm 407's do_osc knows no 133: the mark and its fresh line are not made."""
    board, _ = _board(XTERM)
    _feed(board, "abc", osc("133;A"))
    assert (board.cursor.x, _marks(board, 0)) == (3, ())
