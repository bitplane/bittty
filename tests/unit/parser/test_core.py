"""Test core parser components."""

import pytest

from bittty.operations import Operation, StringReceiver
from bittty.parser.core import Parser
from tests.unit.helpers import OperationLog


@pytest.mark.parametrize(
    "data, name, content",
    [
        ("\x1bP0;1;2$p\x1b\\", "DCS_UNHANDLED", "0;1;2$p"),
        ("\x90...\x07", "DCS_UNHANDLED", "..."),
        ("\x1b_some_command\x1b\\", "APC", "some_command"),
        ("\x9fcommand\x9c", "APC", "command"),
        ("\x1b^a_message\x1b\\", "PM", "a_message"),
        ("\x9emessage\x07", "PM", "message"),
        ("\x1bXstart_of_string\x1b\\", "SOS", "start_of_string"),
        ("\x98string\x9c", "SOS", "string"),
    ],
)
def test_control_string_content_is_between_introducer_and_terminator(data, name, content):
    """7-bit (ESC x) and 8-bit introducers, and ST, 8-bit ST or BEL terminators, are all stripped."""
    log = OperationLog()
    Parser(log).feed(data)
    assert log.operations == [Operation(name, (content,), data)]


class Hooked(OperationLog):
    """A sink with a device for sixel: the string's data comes to it as it arrives (DEC's hook,
    put and unhook), and the log says what came."""

    def __init__(self):
        super().__init__()
        self.registry = {"SIXEL": self.hook}

    def hook(self, operation):
        self.operations.append(operation)
        return StringReceiver(lambda data: self.operations.append(("put", data)), self.unhook)

    def unhook(self, cancelled):
        self.operations.append(("unhook", cancelled))


def test_a_sixel_reaches_its_device_as_it_arrives():
    log = Hooked()
    parser = Parser(log)
    for chunk in ("\x1bP0;", "1q#1~~", "~-~\x1b", "\\"):
        parser.feed(chunk)
    assert log.operations == [
        Operation("SIXEL", ((0, 1),), "\x1bP0;1q"),
        ("put", "#1~~"),
        ("put", "~-~"),
        ("unhook", False),
    ]
    assert parser.buffer == ""


@pytest.mark.parametrize(("ending", "after"), [("\x18", []), ("\x1a", []), ("\x1b[m", ["SGR"])])
def test_a_cancelled_sixel_is_unhooked_as_cancelled(ending, after):
    """CAN, SUB, or an ESC that is not ST, and the sequence it begins goes ahead."""
    log = Hooked()
    Parser(log).feed("\x1bPq~" + ending)
    assert log.operations[1:3] == [("put", "~"), ("unhook", True)]
    assert [operation.name for operation in log.operations[3:]] == after


def test_a_sixel_has_no_size_limit_and_is_not_kept():
    log = Hooked()
    parser = Parser(log, max_string_size=32)
    parser.feed("\x1bPq")
    for _ in range(10):
        parser.feed("~" * 16)
        assert len(parser.buffer) <= 1
    parser.feed("\x07")
    assert "".join(data for name, data in log.operations[1:-1]) == "~" * 160
    assert log.operations[-1] == ("unhook", False)


def test_a_sixel_nothing_draws_is_dropped_as_it_arrives():
    parser = Parser(OperationLog(), max_string_size=32)
    parser.feed("\x1bPq")
    for _ in range(10):
        parser.feed("~" * 16)
        assert len(parser.buffer) <= 1


@pytest.mark.parametrize("data", ["\x1b]2;new title\x07", "\x1b]2;new title\x1b\\", "\x9d2;new title\x9c"])
def test_osc_content_is_between_introducer_and_terminator(data):
    log = OperationLog()
    Parser(log).feed(data)
    assert log.operations == [Operation("SET_WINDOW_TITLE", ("new title",), data)]


def test_parser_feed_interrupted_osc(parser, board):
    """An ESC that is not ST abandons the OSC and begins the next sequence (xterm 407)."""
    parser.feed("Hello \x1b]2;some text here\x1b[A")
    parser.feed("more text\x07world")

    assert "Hello more textworld" in board.capture_pane()
    assert board.title.title != "some text here"


def test_parser_feed_multiple_escapes(parser, board):
    """Test that the parser handles multiple escape characters correctly."""
    parser.feed("hello\x1b\x1b")
    assert "hello" in board.capture_pane()
    # The second ESC begins the sequence again, so it waits for what follows
    assert parser.buffer == "\x1b"


def test_parser_feed_simple_truncate(parser, board):
    """Test a simple truncated escape sequence."""
    parser.feed("hello\x1b")
    assert "hello" in board.capture_pane()
    assert parser.buffer == "\x1b"

    parser.feed("[1;1H")
    assert board.cursor.x == 0
    assert board.cursor.y == 0
    assert parser.buffer == ""


def test_charset_designation_split_across_chunks():
    """ESC ( arriving at the end of a chunk must wait for its designator."""
    from bittty import Board

    board = Board(width=20, height=5)
    board.parser.feed("\x1b(")
    board.parser.feed("0")
    board.parser.feed("q")  # DEC special graphics: q is '─'
    assert board.charset.g_sets[0] == "0"
    assert board.blitter.current_page.get_line_text(0)[0] == "─"


def test_decaln_split_across_chunks():
    """ESC # arriving at the end of a chunk must wait for its final byte."""
    from bittty import Board

    board = Board(width=4, height=2)
    board.parser.feed("\x1b#")
    board.parser.feed("8")
    assert board.blitter.current_page.get_line_text(0) == "EEEE"


@pytest.mark.parametrize("starter", ["\x1b]2;", "\x1bP", "\x1b_", "\x1b^", "\x1bX", "\x9d2;"])
@pytest.mark.parametrize("ending", ["\x1b\\", "\x9c", "\x07", "\x18", "\x1a", "\x1b[0m"])
def test_oversized_strings_are_discarded_until_terminated(board, starter, ending):
    parser = Parser(board, max_string_size=32)
    parser.feed(starter)
    for _ in range(10):
        parser.feed("x" * 16)
        assert len(parser.buffer) <= 36
    for char in ending:
        parser.feed(char)
    parser.feed("visible")
    assert board.capture_text() == "visible"
    assert board.title.title != "x" * 160
    assert parser.buffer == ""


def test_complete_oversized_string_is_not_dispatched(board):
    parser = Parser(board, max_string_size=32)
    parser.feed("\x1b]2;" + "x" * 40 + "\x07visible")
    assert board.title.title != "x" * 40
    assert board.capture_text() == "visible"


def test_string_scan_advances_and_keeps_split_terminator(parser, board):
    parser.feed("\x1b]2;hello")
    assert parser._scan_from == len(parser.buffer)
    parser.feed(" world\x1b")
    assert parser._scan_from == len(parser.buffer) - 1
    parser.feed("\\visible")
    assert board.title.title == "hello world"
    assert board.capture_text() == "visible"


def test_reset_leaves_oversized_string_discard_mode(board):
    parser = Parser(board, max_string_size=32)
    parser.feed("\x1b]2;" + "x" * 40)
    parser.feed("\x1b]2;new title\x07visible")
    assert board.title.title == "new title"
    assert board.capture_text() == "visible"


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("title,accepted", [("abc", True), ("abcd", False)])
def test_string_size_limit_includes_delimiters(board, split, title, accepted):
    parser = Parser(board, max_string_size=9)
    sequence = "\x1b]2;" + title + "\x1b\\"
    chunks = sequence if split else [sequence]
    for chunk in chunks:
        parser.feed(chunk)
    assert (board.title.title == title) is accepted


@pytest.mark.parametrize("payload", ["R" * 40, "P0123456" * 10])
def test_discarded_osc_payload_cannot_become_linux_palette_command(board, payload):
    parser = Parser(board, max_string_size=8)
    colors, generation = list(board.palette.colors), board.palette.generation
    parser.feed("\x1b]2;" + "x" * 20)
    parser.feed(payload + "\x07visible")
    assert board.palette.generation == generation  # every palette operation bumps it
    assert board.palette.colors == colors
    assert board.capture_text() == "visible"


@pytest.mark.parametrize(
    ("chunks", "text"),
    [
        (["a\x81b\x9cc"], "abc"),
        (["a\x81", "b\x9c", "c"], "abc"),
        (["a\x81\x1b", "[Cb\x9c\x1b", "[Cc"], "a b c"),
        (["a\x80\x83\x86\x87\x89\x8a\x8c\x91\x99\x9ab"], "ab"),
    ],
)
def test_c1_characters_with_no_meaning_do_nothing(board, chunks, text):
    """xterm 407 in UTF-8: U+0080 to U+009F that are no control it knows, a stray ST among them, take no cell."""
    for chunk in chunks:
        board.parser.feed(chunk)
    assert board.capture_text() == text and board.cursor.x == len(text)


def test_vt52_escape_split_across_chunks(board):
    board.parser.feed("\x1b[?2l")  # DECANM reset: VT52 mode
    board.parser.feed("ab\x1b")
    board.parser.feed("Dc")  # ESC D: cursor left, so c overwrites b
    assert board.capture_text() == "ac"


class Faulty(OperationLog):
    """A sink whose handler for one operation fails, as a device with a bug would."""

    def __init__(self, name, part="handler"):
        super().__init__()
        self.registry = {name: self.fail if part == "handler" else self.hook}
        self.part = part

    def fail(self, operation):
        self.operations.append(operation)
        raise RuntimeError(operation.name)

    def hook(self, operation):
        self.operations.append(operation)
        return StringReceiver(self.put, lambda cancelled: None)

    def put(self, data):
        self.operations.append(("put", data))
        raise RuntimeError(data)


@pytest.mark.parametrize(
    ("chunks", "name", "part"),
    [
        (["\x1b[2J"], "ED", "handler"),  # a whole CSI, dispatched from the memo
        (["\x1b[2", "J"], "ED", "handler"),  # one in pieces
        (["\x1b7"], "SAVE", "handler"),
        (["\r\n"], "C0_CRLF", "handler"),
        (["\x1b]0;t\x07"], "SET_ICON_AND_WINDOW_TITLE", "handler"),
        (["\x1b]P0ffffff"], "LINUX_PALETTE_SET", "handler"),
        (["\x1bPq#1~\x1b\\"], "SIXEL", "handler"),  # the hook
        (["\x1bPq#1~\x1b\\"], "SIXEL", "put"),
    ],
)
def test_a_handler_that_fails_loses_its_sequence_and_nothing_after_it(chunks, name, part):
    """The sequence is used up before it is acted on, as a terminal reads each once."""
    log = Faulty(name, part)
    parser = Parser(log)
    *first, last = chunks
    for chunk in first:
        parser.feed(chunk)
    with pytest.raises(RuntimeError):
        parser.feed(last + "A")
    parser.feed("B")
    assert log.operations[-1] == Operation("PRINT", ("AB",), "AB")
    assert sum(isinstance(op, Operation) and op.name == name for op in log.operations) == 1
    assert {getattr(op, "name", "put") for op in log.operations} <= {name, "put", "PRINT"}
