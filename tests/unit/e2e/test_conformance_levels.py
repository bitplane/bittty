"""DECSCL's operating levels, as xterm 407 has them (decTerminalID 420), captured under Xvfb: below a
control's level it is ignored, below a mode's level DECRQM does not know it, and some reports
shrink. DECSCL selects no level above the terminal's own, nor below 61."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import XTERM

E = "\x1b"
# ANSI DECRQM (IRM); DECRQM of DECOM, DECLRMM, DECKPM, DECKKDM, DECNCSM and DECNRCM; the keyboard
# DSR, DECXCPR, the macro space DSR, DA3 and DECRQSS of DECSCL; then DECSLRM and a CPR.
PROBE = (
    f'{E}[4$p{E}[?6$p{E}[?69$p{E}[?81$p{E}[?59$p{E}[?95$p{E}[?42$p{E}[?26n{E}[?6n{E}[?62n{E}[=c{E}P$q"p{E}\\'
    f"{E}[?69h{E}[5;6s{E}[1;5Habc{E}[6n"
)
LEVEL_4 = (
    f"{E}[4;2$y{E}[?6;2$y{E}[?69;2$y{E}[?81;4$y{E}[?59;4$y{E}[?95;0$y{E}[?42;2$y{E}[?27;1;0;0n{E}[?1;1;1R"
    f'{E}[0000*{{{E}P!|00000000{E}\\{E}P1$r64;1"p{E}\\{E}[2;6R'
)


@pytest.mark.parametrize(
    ("level", "replies"),
    [
        (
            "61",
            f"{E}[?6;2$y{E}[?69;0$y{E}[?81;0$y{E}[?59;0$y{E}[?95;0$y{E}[?42;0$y{E}[?1;1R{E}[1;8R",
        ),
        (
            "62;1",
            f"{E}[?6;2$y{E}[?69;0$y{E}[?81;0$y{E}[?59;0$y{E}[?95;0$y{E}[?42;2$y{E}[?27;1n{E}[?1;1R"
            f'{E}P1$r62;1"p{E}\\{E}[1;8R',
        ),
        (
            "63;1",
            f"{E}[4;2$y{E}[?6;2$y{E}[?69;0$y{E}[?81;0$y{E}[?59;4$y{E}[?95;0$y{E}[?42;2$y{E}[?27;1;0n{E}[?1;1;1R"
            f'{E}P1$r63;1"p{E}\\{E}[1;8R',
        ),
        ("64;1", LEVEL_4),
        ("65;1", LEVEL_4),  # above xterm's own: refused
        ("60", LEVEL_4),  # no level
    ],
)
def test_xterm_operating_levels(level, replies):
    board = Board(width=80, height=24, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f'{E}[{level}"p{PROBE}'.encode())
    assert "".join(wire.data) == replies


def test_a_lower_level_and_back_again():
    """DECSCL soft-resets, so the margins set at level 4 go with it, and come back with level 4."""
    board = Board(width=80, height=24, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f'{E}[?69h{E}[63;1"p{E}[5;6s{E}[1;5Habc{E}[6n{E}[64;1"p{PROBE}'.encode())
    assert "".join(wire.data) == f"{E}[1;8R" + LEVEL_4.replace("?1;1;1R", "?1;8;1R")  # DECSCL leaves the cursor
