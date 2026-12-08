"""Rectangular areas under origin mode and the margins.

Captured from xterm 407 (80x24) by print-screen with printAttributes, and DECRQCRA with the checksum
allowed. A rectangle's corners are relative to the margins in origin mode, a 0 or missing corner is the
nearest edge, and every corner is held within the margins in origin mode or the screen otherwise. A
rectangle whose top is below its bottom or whose left is right of its right does nothing. Each case
lists the rows it changes.
"""

from dataclasses import replace

import pytest

from bittty import Board, MemoryConnection
from bittty.model import XTERM
from bittty.options import DEC_CHECKSUM

CHECKSUMMING_XTERM = replace(XTERM, control_capabilities=XTERM.control_capabilities | {DEC_CHECKSUM})
ROWS = [
    "abcdefghij",
    "klmnopqrst",
    "uvwxyzABCD",
    "EFGHIJKLMN",
    "OPQRSTUVWX",
    "YZ01234567",
    "89!@#$%^&*",
    "()-=+[]{};",
    "",
]
DATA = "\x1b[1;1H" + "\r\n".join(ROWS[:8])
MARGINS = "\x1b[2;9r\x1b[?69h\x1b[2;9s"  # rows 2-9, columns 2-9
ORG = MARGINS + "\x1b[?6h"
ATTRIBUTES = {"bold": 1, "underline": 2, "blink": 4, "reverse": 8}


def _run(sequence):
    board = Board(width=80, height=24, model=CHECKSUMMING_XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return board, wire


def _attributes(board, y):
    """Each of the row's first ten cells as a hex digit: bold 1, underline 2, blink 4, reverse 8."""
    styles = [board.blitter.current_page.get_cell(x, y)[0] for x in range(10)]
    return "".join(format(sum(bit for name, bit in ATTRIBUTES.items() if getattr(s, name)), "X") for s in styles)


# --- DECFRA, DECERA, DECSERA and DECCRA --- #


@pytest.mark.parametrize(
    ("sequence", "changed"),
    [
        (ORG + "\x1b[37;1;1;3;3$x", {2: "k%%%opqrst", 3: "u%%%yzABCD", 4: "E%%%IJKLMN"}),
        (
            ORG + "\x1b[37;1;1;20;20$x",
            {
                2: "k%%%%%%%%t",
                3: "u%%%%%%%%D",
                4: "E%%%%%%%%N",
                5: "O%%%%%%%%X",
                6: "Y%%%%%%%%7",
                7: "8%%%%%%%%*",
                8: "(%%%%%%%%;",
                9: " %%%%%%%%",
            },
        ),
        (
            ORG + "\x1b[37;$x",
            {
                3: "uv%%%%%%%D",
                4: "EF%%%%%%%N",
                5: "OP%%%%%%%X",
                6: "YZ%%%%%%%7",
                7: "89%%%%%%%*",
                8: "()%%%%%%%;",
                9: "  %%%%%%%",
            },
        ),
        (
            ORG + "\x1b[37;0;0;0;0$x",
            {
                3: "uv%%%%%%%D",
                4: "EF%%%%%%%N",
                5: "OP%%%%%%%X",
                6: "YZ%%%%%%%7",
                7: "89%%%%%%%*",
                8: "()%%%%%%%;",
                9: "  %%%%%%%",
            },
        ),
        (ORG + "\x1b[37;;;3;3$x", {3: "uv%%yzABCD", 4: "EF%%IJKLMN"}),
        (MARGINS + "\x1b[37;1;1;3;3$x", {1: "%%%defghij", 2: "%%%nopqrst", 3: "%%%xyzABCD"}),
        ("\x1b[37;5;5;4;4$x", {}),
        ("\x1b[37;1;5;2;4$x", {}),
        ("\x1b[37;20;70;99;99$x", {}),
        ("\x1b[37;2;3;4;6$x", {2: "kl%%%%qrst", 3: "uv%%%%ABCD", 4: "EF%%%%KLMN"}),
        (ORG + "\x1b[1;1;3;3$z", {2: "k   opqrst", 3: "u   yzABCD", 4: "E   IJKLMN"}),
        (
            ORG + "\x1b[1;1;20;20$z",
            {
                2: "k        t",
                3: "u        D",
                4: "E        N",
                5: "O        X",
                6: "Y        7",
                7: "8        *",
                8: "(        ;",
            },
        ),
        (
            ORG + "\x1b[$z",
            {3: "uv       D", 4: "EF       N", 5: "OP       X", 6: "YZ       7", 7: "89       *", 8: "()       ;"},
        ),
        (
            ORG + "\x1b[0;0;0;0$z",
            {3: "uv       D", 4: "EF       N", 5: "OP       X", 6: "YZ       7", 7: "89       *", 8: "()       ;"},
        ),
        (ORG + "\x1b[;;3;3$z", {3: "uv  yzABCD", 4: "EF  IJKLMN"}),
        (MARGINS + "\x1b[1;1;3;3$z", {1: "   defghij", 2: "   nopqrst", 3: "   xyzABCD"}),
        ("\x1b[5;5;4;4$z", {}),
        ("\x1b[1;5;2;4$z", {}),
        ("\x1b[20;70;99;99$z", {}),
        ("\x1b[2;3;4;6$z", {2: "kl    qrst", 3: "uv    ABCD", 4: "EF    KLMN"}),
        (ORG + "\x1b[1;1;3;3${", {2: "k   opqrst", 3: "u   yzABCD", 4: "E   IJKLMN"}),
        (
            ORG + "\x1b[1;1;20;20${",
            {
                2: "k        t",
                3: "u        D",
                4: "E        N",
                5: "O        X",
                6: "Y        7",
                7: "8        *",
                8: "(        ;",
            },
        ),
        (
            ORG + "\x1b[${",
            {3: "uv       D", 4: "EF       N", 5: "OP       X", 6: "YZ       7", 7: "89       *", 8: "()       ;"},
        ),
        (
            ORG + "\x1b[0;0;0;0${",
            {3: "uv       D", 4: "EF       N", 5: "OP       X", 6: "YZ       7", 7: "89       *", 8: "()       ;"},
        ),
        (ORG + "\x1b[;;3;3${", {3: "uv  yzABCD", 4: "EF  IJKLMN"}),
        (MARGINS + "\x1b[1;1;3;3${", {1: "   defghij", 2: "   nopqrst", 3: "   xyzABCD"}),
        ("\x1b[5;5;4;4${", {}),
        ("\x1b[1;5;2;4${", {}),
        ("\x1b[20;70;99;99${", {}),
        ("\x1b[2;3;4;6${", {2: "kl    qrst", 3: "uv    ABCD", 4: "EF    KLMN"}),
        (ORG + "\x1b[1;1;2;3;1;5;5;1$v", {6: "YZ012lmn67", 7: "89!@#vwx&*"}),
        (ORG + "\x1b[1;1;2;3;1;7;7;1$v", {8: "()-=+[]lm;", 9: "       vw"}),
        ("\x1b[1;1;2;3;1;5;5;1$v", {5: "OPQRabcVWX", 6: "YZ01klm567"}),
        ("\x1b[3;3;2;2;1;5;5;1$v", {}),
        ("\x1b[1;1;2;3;1;23;79;1$v", {}),
        (ORG + "\x1b[1;1;2;3;1;0;0;1$v", {3: "uvlmnzABCD", 4: "EFvwxJKLMN"}),
        (ORG + "\x1b[;;;;;5;5$v", {6: "YZ012wxyz7", 7: "89!@#GHIJ*", 8: "()-=+QRST;", 9: "     0123"}),
    ],
)
def test_rectangles_write_within_the_margins(sequence, changed):
    board, _ = _run(DATA + sequence)
    lines = [board.blitter.current_page.get_line_text(y).rstrip() for y in range(len(ROWS))]
    assert lines == [changed.get(y + 1, row) for y, row in enumerate(ROWS)]


# --- DECCARA and DECRARA --- #


@pytest.mark.parametrize(
    ("styled", "sequence", "changed"),
    [
        (False, ORG + "\x1b[1;1;3;3;1$r", {2: "0111111111", 3: "1111111111", 4: "1111000000"}),
        (
            False,
            ORG + "\x1b[1;1;20;20;1$r",
            {
                2: "0111111111",
                3: "1111111111",
                4: "1111111111",
                5: "1111111111",
                6: "1111111111",
                7: "1111111111",
                8: "1111111111",
            },
        ),
        (False, ORG + "\x1b[;1$r", {}),
        (
            False,
            ORG + "\x1b[0;0;0;0;1$r",
            {3: "0011111111", 4: "1111111111", 5: "1111111111", 6: "1111111111", 7: "1111111111", 8: "1111111111"},
        ),
        (False, ORG + "\x1b[;;3;3;1$r", {3: "0011111111", 4: "1111000000"}),
        (False, MARGINS + "\x1b[1;1;3;3;1$r", {1: "1111111111", 2: "1111111111", 3: "1110000000"}),
        (False, "\x1b[5;5;4;4;1$r", {}),
        (False, "\x1b[1;5;2;4;1$r", {}),
        (False, "\x1b[20;70;99;99;1$r", {}),
        (False, "\x1b[2;3;4;6;1$r", {2: "0011111111", 3: "1111111111", 4: "1111110000"}),
        (False, ORG + "\x1b[1;1;3;3;1$t", {2: "0111111111", 3: "1111111111", 4: "1111000000"}),
        (
            False,
            ORG + "\x1b[1;1;20;20;1$t",
            {
                2: "0111111111",
                3: "1111111111",
                4: "1111111111",
                5: "1111111111",
                6: "1111111111",
                7: "1111111111",
                8: "1111111111",
            },
        ),
        (
            False,
            ORG + "\x1b[0;0;0;0;1$t",
            {3: "0011111111", 4: "1111111111", 5: "1111111111", 6: "1111111111", 7: "1111111111", 8: "1111111111"},
        ),
        (False, ORG + "\x1b[;;3;3;1$t", {3: "0011111111", 4: "1111000000"}),
        (False, MARGINS + "\x1b[1;1;3;3;1$t", {1: "1111111111", 2: "1111111111", 3: "1110000000"}),
        (False, "\x1b[5;5;4;4;1$t", {}),
        (False, "\x1b[1;5;2;4;1$t", {}),
        (False, "\x1b[20;70;99;99;1$t", {}),
        (False, "\x1b[2;3;4;6;1$t", {2: "0011111111", 3: "1111111111", 4: "1111110000"}),
        (True, "\x1b[$r", {}),
        (
            True,
            "\x1b[;;;;0$r",
            {
                1: "0000000000",
                2: "0000000000",
                3: "0000000000",
                4: "0000000000",
                5: "0000000000",
                6: "0000000000",
                7: "0000000000",
                8: "0000000000",
            },
        ),
        (True, "\x1b[2;2;3;3;0$r", {2: "F000000000", 3: "000FFFFFFF"}),
        (True, "\x1b[2*x\x1b[2;2;3;3;0$r", {2: "F00FFFFFFF", 3: "F00FFFFFFF"}),
        (True, "\x1b[2;2;3;3;22;27$r", {2: "F666666666", 3: "666FFFFFFF"}),
        (True, "\x1b[2;2;3;3;0$t", {2: "F000000000", 3: "000FFFFFFF"}),
        (True, "\x1b[2*x\x1b[2;2;3;3;1;4$t", {2: "FCCFFFFFFF", 3: "FCCFFFFFFF"}),
        (True, "\x1b[2;8;3;2;0$r", {}),
        (True, "\x1b[2*x\x1b[2;8;3;2;0$r", {}),
        (True, "\x1b[2*x\x1b[1;15;2;12;0$r", {}),
    ],
)
def test_rectangle_attributes(styled, sequence, changed):
    board, _ = _run(("\x1b[1;4;5;7m" + DATA + "\x1b[m" if styled else DATA) + sequence)
    unchanged = "F" * 10 if styled else "0" * 10
    assert [_attributes(board, y) for y in range(8)] == [changed.get(y + 1, unchanged) for y in range(8)]


# --- DECRQCRA --- #


@pytest.mark.parametrize(
    ("sequence", "checksum"),
    [
        (ORG + "\x1b[7;1;1;1;3;3*y", "FC7F"),
        (ORG + "\x1b[7;1;1;1;20;20*y", "EDC7"),
        (ORG + "\x1b[7;1;*y", "F32B"),
        (ORG + "\x1b[7;1;0;0;0;0*y", "F32B"),
        (ORG + "\x1b[7;1;;;3;3*y", "FE82"),
        (MARGINS + "\x1b[7;1;1;1;3;3*y", "FC34"),
        ("\x1b[7;1;5;5;4;4*y", "0000"),
        ("\x1b[7;1;1;5;2;4*y", "0000"),
        ("\x1b[7;1;20;70;99;99*y", "F920"),
        ("\x1b[7;1;2;3;4;6*y", "FB42"),
    ],
)
def test_checksum_of_a_rectangle(sequence, checksum):
    _, wire = _run(DATA + sequence)
    assert wire.text == f"\x1bP7!~{checksum}\x1b\\"
