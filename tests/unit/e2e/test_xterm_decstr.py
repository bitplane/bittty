"""What DECSTR does to each mode, captured from xterm 407: set or reset the mode, DECSTR, then DECRQM.

xterm's soft reset takes DECCKM, DECNKM and the blinking cursor back to their resources' values, and
autowrap and both reverse wraparounds too, where DEC STD 070 resets autowrap (ReallyReset).
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, XTERM


def _run(model, sequence):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return board, wire


@pytest.mark.parametrize(
    ("mode", "status"),
    [
        ("?1h", 2),
        ("?1l", 2),
        ("?3h", 2),
        ("?3l", 2),
        ("?5h", 1),
        ("?5l", 2),
        ("?6h", 2),
        ("?6l", 2),
        ("?7h", 1),
        ("?7l", 1),
        ("?8h", 4),
        ("?8l", 4),
        ("?12h", 2),
        ("?12l", 2),
        ("?25h", 1),
        ("?25l", 1),
        ("?40h", 1),
        ("?40l", 2),
        ("?41h", 1),
        ("?41l", 2),
        ("?42h", 1),
        ("?42l", 2),
        ("?44h", 1),
        ("?44l", 2),
        ("?45h", 2),
        ("?45l", 2),
        ("?66h", 2),
        ("?66l", 2),
        ("?67h", 1),
        ("?67l", 2),
        ("?69h", 2),
        ("?69l", 2),
        ("?1000h", 1),
        ("?1000l", 2),
        ("?1004h", 1),
        ("?1004l", 2),
        ("?1006h", 1),
        ("?1006l", 2),
        ("?1007h", 1),
        ("?1007l", 2),
        ("?1034h", 1),
        ("?1034l", 2),
        ("?1035h", 1),
        ("?1035l", 2),
        ("?1036h", 1),
        ("?1036l", 2),
        ("?1037h", 1),
        ("?1037l", 2),
        ("?1039h", 1),
        ("?1039l", 2),
        ("?1040h", 1),
        ("?1040l", 2),
        ("?1041h", 1),
        ("?1041l", 2),
        ("?1042h", 1),
        ("?1042l", 2),
        ("?1043h", 1),
        ("?1043l", 2),
        ("?1045h", 2),
        ("?1045l", 2),
        ("?2004h", 1),
        ("?2004l", 2),
        ("?2026h", 0),
        ("?2026l", 0),
        ("?2027h", 0),
        ("?2027l", 0),
        ("?7727h", 0),
        ("?7727l", 0),
        ("?8452h", 2),
        ("?8452l", 2),
        ("2h", 2),
        ("2l", 2),
        ("4h", 2),
        ("4l", 2),
        ("12h", 1),
        ("12l", 2),
        ("20h", 1),
        ("20l", 2),
    ],
)
def test_the_modes_decstr_resets(mode, status):
    private = "?" if mode.startswith("?") else ""
    number = mode.strip("?hl")
    board, wire = _run(XTERM, f"\x1b[{mode}\x1b[!p\x1b[{private}{number}$p")
    assert wire.text == f"\x1b[{private}{number};{status}$y"


def test_bittty_resets_them_as_xterm_does():
    _, wire = _run(
        BITTTY, "\x1b[?1;12;45;66;1045h\x1b[?7l\x1b[!p\x1b[?1$p\x1b[?7$p\x1b[?12$p\x1b[?45$p\x1b[?66$p\x1b[?1045$p"
    )
    assert wire.text == "".join(
        f"\x1b[?{mode};{status}$y" for mode, status in [(1, 2), (7, 1), (12, 2), (45, 2), (66, 2), (1045, 2)]
    )


def test_after_decstr_a_backspace_does_not_reverse_wrap():
    board, _ = _run(XTERM, "\x1b[?45h" + "x" * 81 + "\x1b[!p\r\x08")
    assert (board.cursor.y, board.cursor.x) == (1, 0)
