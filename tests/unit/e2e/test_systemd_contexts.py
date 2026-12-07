"""systemd's OSC 3008 (UAPI.15): contexts, one inside another, each marked on the row where it
starts and where it ends. The sequences are as systemd's profile script and run0 send them."""

import pytest

from bittty import Board, MemoryConnection
from bittty.devices.contexts import DEPTH
from bittty.marks import Mark
from bittty.model import BITTTY, GNOME, XTERM
from bittty.present import MarkPlaced
from tests.unit.helpers import Recorder

ST = "\x1b\\"
MACHINE = "machineid=3deb5353d3ba43d08201c136a47ead7b"
BOOT = "bootid=d4a3d0fd-f2e2-4fde-a6d9-71ce73f4fbf2"  # read from /proc as it is, with its dashes


def _board(model=BITTTY, width=20, height=6):
    board = Board(width=width, height=height, model=model)
    board.host.attach(MemoryConnection())
    recorder = Recorder()
    board.display.attach(recorder)
    return board, recorder


def _feed(board, *parts):
    board.feed_host_data("".join(parts).encode())


def start(identifier, *fields, end=ST):
    return f"\x1b]3008;start={identifier}" + "".join(f";{field}" for field in fields) + end


def end(identifier, *fields):
    return f"\x1b]3008;end={identifier}" + "".join(f";{field}" for field in fields) + ST


def context(identifier, *fields):
    return Mark("context", (("id", identifier), *fields))


def ended(identifier, *fields):
    return Mark("context end", (("id", identifier), *fields), status=dict(fields).get("status"))


def _marks(board, y):
    return board.blitter.current_page.marks[y]


def test_a_start_is_marked_where_the_cursor_is_and_is_open():
    board, recorder = _board()
    _feed(board, "\x1b[2;3H", start("a", "type=shell", "user=gaz"))
    opened = context("a", ("type", "shell"), ("user", "gaz"))
    assert _marks(board, 1) == ((2, opened),)
    assert recorder.of(MarkPlaced) == [MarkPlaced(opened, 1, 2)]
    assert board.display.contexts == (opened,)


def test_a_bash_prompt_with_systemds_profile():
    """The prompt starts the shell's context again each time; PS0 starts the command's; the next
    prompt ends it, with how it went."""
    board, _ = _board()
    shell = ("s", "type=shell", MACHINE, "user=gaz", "cwd=/tmp")
    _feed(board, start(*shell), "$ false\r\n", start("c", "type=command", "cwd=/tmp"))
    _feed(board, end("c", "exit=failure", "status=1"), start(*shell), "$ ")
    again = context("s", ("type", "shell"), tuple(MACHINE.split("=")), ("user", "gaz"), ("cwd", "/tmp"))
    command = context("c", ("type", "command"), ("cwd", "/tmp"))
    failed = ended("c", ("exit", "failure"), ("status", "1"))
    assert [_marks(board, y) for y in range(2)] == [((0, again),), ((0, command), (0, failed), (0, again))]
    assert failed.failed is True
    assert board.display.contexts == (again,)


def test_ending_a_context_ends_those_inside_it_first():
    board, _ = _board()
    _feed(board, start("a"), start("b"), start("c"), end("a", "exit=success"))
    assert _marks(board, 0) == tuple(
        (0, mark) for mark in (context("a"), context("b"), context("c"), ended("c"), ended("b"))
    ) + ((0, ended("a", ("exit", "success"))),)
    assert board.display.contexts == ()


def test_starting_one_again_ends_those_inside_it_and_gives_it_the_new_fields():
    board, _ = _board()
    _feed(board, start("a", "cwd=/"), start("b"), "\r\n", start("a", "cwd=/tmp"))
    assert _marks(board, 1) == ((0, ended("b")), (0, context("a", ("cwd", "/tmp"))))
    assert board.display.contexts == (context("a", ("cwd", "/tmp")),)


def test_an_end_for_no_open_context_does_nothing():
    board, recorder = _board()
    _feed(board, start("a"), end("z"))
    assert recorder.of(MarkPlaced) == [MarkPlaced(context("a"), 0, 0)]
    assert board.display.contexts == (context("a"),)


def test_past_the_deepest_a_start_is_ignored_and_so_is_its_end():
    """The spec: keep the earlier contexts, drop the later."""
    board, _ = _board()
    _feed(board, *(start(str(n)) for n in range(DEPTH)), start("deep"), end("deep"))
    assert len(board.display.contexts) == DEPTH
    assert board.display.contexts[-1] == context(str(DEPTH - 1))


@pytest.mark.parametrize("reset", ["\x1bc", "\x1b[!p"])
def test_a_reset_leaves_them_open(reset):
    """So a program cannot hide who is above it."""
    board, _ = _board()
    _feed(board, start("a"), reset)
    assert board.display.contexts == (context("a"),)


def test_the_line_hanging_up_ends_them_all():
    board, _ = _board()
    _feed(board, start("a"), start("b"), "$ ")
    board.stop_process()
    assert _marks(board, 0)[-2:] == ((2, ended("b")), (2, ended("a")))
    assert board.display.contexts == ()


def test_bel_ends_one_as_st_does():
    board, _ = _board()
    _feed(board, start("a", "type=shell", end="\x07"))
    assert board.display.contexts == (context("a", ("type", "shell")),)


@pytest.mark.parametrize(
    ("field", "kept"),
    [
        ("type=shell", ("type", "shell")),
        ("type=daemon", None),
        (MACHINE, tuple(MACHINE.split("="))),
        (BOOT, tuple(BOOT.split("="))),
        ("machineid=3deb5353", None),
        ("pid=1062862", ("pid", "1062862")),
        ("pid=-1", None),
        ("pid=" + "1" * 21, None),
        ("cwd=/home/a\\x3bb", ("cwd", "/home/a;b")),
        ("cwd=C:\\x5cx", ("cwd", "C:\\x")),
        ("user=ga\\xc3\\xabl", ("user", "gaël")),  # systemd's xescape writes a UTF-8 name as its bytes
        ("user=gaël", ("user", "gaël")),  # the spec allows them as they are
        ("user=a\\b", None),  # a backslash is only ever an escape
        ("user=\\xff", None),  # not UTF-8
        ("user=a\\x07b", None),  # no control characters
        ("user=", None),
        ("cmdline=", ("cmdline", "")),  # the one that may be empty
        ("user=" + "a" * 255, ("user", "a" * 255)),
        ("user=" + "a" * 256, None),
        ("exit=success", None),  # an end's field
        ("servicename=getty@tty1.service", ("servicename", "getty@tty1.service")),  # systemd's own
        ("bare", None),
    ],
)
def test_a_starts_fields_are_kept_when_valid(field, kept):
    """The spec: an invalid field is dropped, and the rest are still used."""
    board, _ = _board()
    _feed(board, start("a", field, "type=app"))
    assert board.display.contexts == (context("a", *([kept] if kept else []), ("type", "app")),)


@pytest.mark.parametrize(
    ("field", "kept"),
    [
        ("exit=crash", ("exit", "crash")),
        ("exit=oops", None),
        ("status=255", ("status", "255")),
        ("signal=SIGSEGV", ("signal", "SIGSEGV")),
        ("signal=SIGRTMIN+3", ("signal", "SIGRTMIN+3")),
        ("signal=KILL", None),
        ("type=shell", None),  # a start's field
    ],
)
def test_an_ends_fields_are_kept_when_valid(field, kept):
    board, _ = _board()
    _feed(board, start("a"), end("a", field))
    assert _marks(board, 0)[-1] == (0, ended("a", *([kept] if kept else [])))


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b]3008;start=" + ST,
        "\x1b]3008;start=" + "a" * 65 + ST,
        "\x1b]3008;start=é" + ST,  # the ID is printable ASCII
        "\x1b]3008;begin=a" + ST,
        "\x1b]3008;a" + ST,
    ],
)
def test_a_sequence_without_a_start_or_end_and_an_id_is_nothing(sequence):
    board, recorder = _board()
    _feed(board, sequence, "x")
    assert (board.display.contexts, recorder.of(MarkPlaced), board.capture_text()) == ((), [], "x")


def test_an_id_may_be_64_long():
    board, _ = _board()
    _feed(board, start("a" * 64))
    assert board.display.contexts == (context("a" * 64),)


@pytest.mark.parametrize(
    ("fields", "failed"),
    [
        ((), None),
        ((("exit", "success"),), False),
        ((("exit", "failure"), ("status", "1")), True),
        ((("exit", "crash"), ("signal", "SIGSEGV")), True),
        ((("exit", "interrupt"),), True),
    ],
)
def test_whether_a_commands_context_failed(fields, failed):
    assert ended("c", *fields).failed is failed


@pytest.mark.parametrize("model", [XTERM, GNOME])  # VTE 0.84 reads them, and drops them
def test_other_terminals_read_them_as_nothing(model):
    board, recorder = _board(model)
    _feed(board, start("a", "type=shell"), "x")
    assert (board.display.contexts, recorder.of(MarkPlaced), board.capture_text()) == ((), [], "x")
