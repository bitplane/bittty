"""XTWINOPS, DECSCL, title stack, and the working directory (OSC 7). Notifications are in
test_notifications.py, shell marks in test_semantic_prompts.py."""

from bittty import Board, MemoryConnection


def _driver(width=80, height=24):
    board = Board(width=width, height=height)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


def test_xtwinops_reports_size():
    _, parser, transport = _driver(80, 24)
    parser.feed("\x1b[18t")  # report text-area size in characters
    assert transport.data == ["\x1b[8;24;80t"]


def test_xtwinops_resizes():
    board, parser, _ = _driver(80, 24)
    parser.feed("\x1b[8;10;40t")  # resize to 10 rows, 40 cols
    assert (board.width, board.height) == (40, 10)


def test_xtwinops_title_stack():
    board, parser, _ = _driver()
    parser.feed("\x1b]2;first\x07")
    parser.feed("\x1b[22;0t")  # push
    parser.feed("\x1b]2;second\x07")
    assert board.title.title == "second"
    parser.feed("\x1b[23;0t")  # pop
    assert board.title.title == "first"


def test_title_stack_is_bounded_like_real_hardware():
    board, parser, _ = _driver()
    for n in range(12):
        parser.feed(f"\x1b]2;t{n}\x07\x1b[22;0t")  # set title, push it
    for _ in range(10):
        parser.feed("\x1b[23;0t")
    assert board.title.title == "t2"  # the two oldest entries were evicted
    parser.feed("\x1b[23;0t")  # the stack is empty now: a further pop is a no-op
    assert board.title.title == "t2"


def test_decscl_records_conformance_level():
    board, parser, _ = _driver()
    parser.feed('\x1b[62"p')
    assert board.conformance_level == 62


def test_osc_7_reports_the_working_directory():
    board, parser, _ = _driver()
    parser.feed("\x1b]7;file:///home/gaz\x07")
    assert board.console.cwd == "file:///home/gaz"
