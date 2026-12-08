"""Cursor edge cases, captured from xterm 407 (80x24) through DECCIR and print-screen."""

import pytest

from bittty import Board, MemoryConnection
from bittty.constants import LINE_SINGLE
from bittty.model import XTERM
from bittty.style import style_to_ansi

DIGITS = "0123456789" * 8


def _run(sequence):
    board = Board(width=80, height=24, model=XTERM)
    board.feed_host_data(sequence.encode())
    return board


def _cursor(board):
    return board.cursor.y + 1, board.cursor.display_x + 1


def _lines(board, rows=3):
    return [board.blitter.current_page.get_line_text(y).rstrip() for y in range(rows)]


# --- IL/DL return to the left margin --- #


@pytest.mark.parametrize(
    ("sequence", "cursor"),
    [
        ("\x1b[2;15H\x1b[L", (2, 1)),
        ("\x1b[2;15H\x1b[M", (2, 1)),
        ("\x1b[1;10r\x1b[2;15H\x1b[L", (2, 1)),
        ("\x1b[?69h\x1b[10;30s\x1b[2;15H\x1b[L", (2, 10)),  # to the left margin
        ("\x1b[?69h\x1b[10;30s\x1b[2;5H\x1b[L", (2, 5)),  # outside the margins: nothing happens
        ("\x1b[5;10r\x1b[2;15H\x1b[L", (2, 15)),  # outside the scroll region: nothing happens
        ("\x1b[1;75Habcdef\x1b[L", (1, 1)),  # from a pending wrap
    ],
)
def test_il_and_dl_return_to_the_left_margin(sequence, cursor):
    assert _cursor(_run(sequence)) == cursor


# --- pending wrap: what keeps it --- #

FILL = "\x1b[1;75Habcdef"  # f lands in column 80 and the wrap is pending
MARGINS = "\x1b[?69h\x1b[10;30s\x1b[1;25Habcdef"  # f lands on the right margin, column 30


@pytest.mark.parametrize(
    ("sequence", "lines"),
    [
        (FILL + "\tY", [" " * 74 + "abcdef", "Y"]),  # HT has nowhere to go
        (FILL + "\x1b[IY", [" " * 74 + "abcdef", "Y"]),  # CHT
        (MARGINS + "\tY", [" " * 24 + "abcdef", " " * 9 + "Y"]),  # stopped by the right margin
        (FILL + "\x1b['}Y", [" " * 74 + "abcde", "Y"]),  # DECIC
        (FILL + "\x1b['~Y", [" " * 74 + "abcde", "Y"]),  # DECDC
        (FILL + "\x1b9Y", [" " * 73 + "abcdef", "Y"]),  # DECFI at the page's edge pans it
        (MARGINS + "\x1b9Y", [" " * 23 + "abcdef", " " * 9 + "Y"]),  # at the right margin it pans
        (FILL + "\x1b[?7lY\x1b[?7hZ", [" " * 74 + "abcdeY", "Z"]),  # armed while DECAWM was off
    ],
)
def test_pending_wrap_survives(sequence, lines):
    assert _lines(_run(sequence), 2) == lines


@pytest.mark.parametrize(
    "sequence", [FILL + "\t", FILL + "\x1b['}", FILL + "\x1b9", MARGINS + "\x1b9", FILL + "\x1b[?7lY", MARGINS + "\t"]
)
def test_pending_wrap_is_still_reported(sequence):
    assert _run(sequence).cursor.wrap_pending


# --- DECBI and DECFI pan the scroll region within the margins, at the page's edge too --- #

GRID = "".join(f"\x1b[{y};2H{s}" for y, s in zip(range(3, 8), ["abcde", "fghij", "klmno", "pqrst", "uvwxy"]))
BOX = GRID + "\x1b[?69h\x1b[3;5s\x1b[4;6r"  # columns 3-5, rows 4-6
UNPANNED = ["", "", " abcde", " fghij", " klmno", " pqrst", " uvwxy", ""]
SIDES = "\x1b[?69h\x1b[10;30s"


@pytest.mark.parametrize(
    ("sequence", "lines", "cursor"),
    [
        (BOX + "\x1b[5;3H\x1b6", ["", "", " abcde", " f ghj", " k lmo", " p qrt", " uvwxy", ""], (5, 3)),
        (BOX + "\x1b[5;5H\x1b9", ["", "", " abcde", " fhi j", " kmn o", " prs t", " uvwxy", ""], (5, 5)),
        (BOX + "\x1b[3;3H\x1b6", UNPANNED, (3, 3)),  # above the scroll region: nothing happens
        (BOX + "\x1b[7;5H\x1b9", UNPANNED, (7, 5)),  # below it
        (BOX + "\x1b[5;4H\x1b6", UNPANNED, (5, 3)),  # inside the margins: a move
        ("x\x1b[1;1H\x1b6", [" x"] + [""] * 7, (1, 1)),  # at the page's edge
        ("\x1b[1;79Hxy\x1b[1;80H\x1b9", [" " * 77 + "xy"] + [""] * 7, (1, 80)),
        (SIDES + "\x1b[1;80H\x1b9", [""] * 8, (1, 80)),  # right of the margins: CUF, which stops there
        (SIDES + "\x1b[1;1H\x1b6", [""] * 8, (1, 1)),  # left of them: CUB
        ("\x1b[?1045h" + SIDES + "\x1b[3;1H\x1b6", [""] * 8, (2, 30)),  # which reverse-wraps
    ],
)
def test_decbi_and_decfi_pan_the_scroll_region(sequence, lines, cursor):
    board = _run(sequence)
    assert (_lines(board, 8), _cursor(board)) == (lines, cursor)


def test_decbi_and_decfi_fill_in_the_background_colour():
    board = _run("\x1b[44m\x1b[3;1H\x1b6")
    assert board.blitter.current_page.get_cell(0, 23)[0].bg == board.style.background().bg


# --- DECSC/DECRC save the whole cursor state, per screen --- #

SET = '\x1b[5;10r\x1b[?6h\x1b[3;4H\x1b)0\x0e\x1b[1"q\x1b[1;31m'
UNSET = '\x1b[?6l\x1b)B\x0f\x1b[0"q\x1b[0m\x1b[20;20H'


def _deccir(board):
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(b"\x1b[1$w")
    return wire.text[len("\x1bP1$u") : -2]


@pytest.mark.parametrize(
    ("sequence", "report"),
    [
        (SET + "\x1b7" + UNSET + "\x1b8", "7;4;1;A;A;A;1;2;@;B0BB"),  # DECSC
        (SET + "\x1b[s" + UNSET + "\x1b[u", "7;4;1;A;A;A;1;2;@;B0BB"),  # SCOSC
        ("\x1b[?6h\x1b[5;10r\x1b(0\x1b[10;10H\x1b8", "1;1;1;@;@;@;0;2;@;BBBB"),  # nothing saved: defaults
        ("\x1b[20;20H\x1b7\x1b[5;10r\x1b[?6h\x1b8", "20;20;1;@;@;@;0;2;@;BBBB"),  # origin mode restored too
        ("\x1b[5;5H\x1b7\x1b[?1047h\x1b[9;9H\x1b7\x1b[?1047l\x1b8", "5;5;1;@;@;@;0;2;@;BBBB"),  # one slot per screen
        (FILL + "\x1b7\x1b[5;5HQ\x1b8", "1;80;1;@;@;H;0;2;@;BBBB"),  # the pending wrap
    ],
)
def test_decrc_restores_what_decsc_saved(sequence, report):
    board = _run(sequence)
    assert _deccir(board) == report


def test_decrc_restores_a_pending_wrap():
    board = _run(FILL + "\x1b7\x1b[5;5H\x1b8Y")
    assert _lines(board, 2) == [" " * 74 + "abcdef", "Y"]


# --- DECSTR leaves the cursor where it is --- #


@pytest.mark.parametrize(
    ("sequence", "report"),
    [
        ("\x1b[5;5H\x1b[!p", "5;5;1;@;@;@;0;2;@;BBBB"),
        (
            '\x1b[5;10r\x1b[?6h\x1b[1;31m\x1b(0\x1b[1"q\x1b[3;3H\x1b[!p',
            "7;3;1;@;@;@;0;2;@;BBBB",
        ),  # and resets the charsets
        (FILL + "\x1b[!p", "1;80;1;@;@;H;0;2;@;BBBB"),  # with its pending wrap
    ],
)
def test_decstr_keeps_the_cursor(sequence, report):
    assert _deccir(_run(sequence)) == report


# --- REP repeats only a graphic character printed immediately before it --- #


@pytest.mark.parametrize(
    ("sequence", "line"),
    [
        ("A\x1b[3b", "AAAA"),
        ("A \x1b[2bB", "A   B"),
        ("\x1b[3b", ""),  # nothing printed yet
        ("A\x1bc\x1b[3b", ""),
        ("A\x1b[2b\x1b[2b", "AAA"),  # nor does a REP count
        ("A\n\x1b[3b", "A"),
        ("A\r\x1b[3b", "A"),
        ("A\x07\x1b[3b", "A"),
        ("A\x00\x1b[3b", "A"),
        ("A\x7f\x1b[3b", "A"),
        ("A\x0f\x1b[3b", "A"),
        ("A\x18\x1b[3b", "A"),  # CAN
        ("A\x1b[1\x18\x1b[3b", "A"),  # a cancelled CSI
        ("A\x1b[1m\x1b[3b", "A"),
        ("A\x1b[99y\x1b[3b", "A"),  # unknown CSI
        ("A\x1b%G\x1b[3b", "A"),
        ("A\x1b7\x1b[3b", "A"),
        ("A\x1b]2;x\x07\x1b[3b", "A"),
        ("A\x1b_x\x1b\\\x1b[3b", "A"),
        ("A\x1bP$qm\x1b\\\x1b[3b", "A"),
        ("q\x1b(0\x1b[3b", "q"),
    ],
)
def test_rep_needs_a_graphic_character_immediately_before(sequence, line):
    board = Board(width=80, height=24, model=XTERM)
    board.host.attach(MemoryConnection())
    board.feed_host_data(sequence.encode())
    assert board.blitter.current_page.get_line_text(0).rstrip() == line


def test_rep_survives_a_chunk_boundary():
    board = Board(width=80, height=24, model=XTERM)
    board.feed_host_data(b"A")
    board.feed_host_data(b"\x1b[3b")
    assert board.blitter.current_page.get_line_text(0).rstrip() == "AAAA"


# --- margins: invalid regions are ignored, zeros are defaults, the right margin is clamped --- #


def _margins(board):
    blitter = board.blitter
    return (blitter.scroll_top + 1, blitter.scroll_bottom + 1), (blitter.left_margin + 1, blitter.right_margin + 1)


@pytest.mark.parametrize(
    ("sequence", "margins", "cursor"),
    [
        ("\x1b[3;3H\x1b[10;5r", ((1, 24), (1, 80)), (3, 3)),  # inverted: ignored, cursor stays
        ("\x1b[3;3H\x1b[5;5r", ((1, 24), (1, 80)), (3, 3)),  # one line: ignored
        ("\x1b[5;10r\x1b[3;3H\x1b[10;5r", ((5, 10), (1, 80)), (3, 3)),  # keeps the old region
        ("\x1b[3;3H\x1b[0;0r", ((1, 24), (1, 80)), (1, 1)),  # zeros are the defaults
        ("\x1b[3;3H\x1b[5;40r", ((5, 24), (1, 80)), (1, 1)),  # the bottom is clamped
        ("\x1b[?69h\x1b[3;3H\x1b[10;99s", ((1, 24), (10, 80)), (1, 1)),  # so is the right margin
        ("\x1b[?69h\x1b[3;3H\x1b[20;10s", ((1, 24), (1, 80)), (3, 3)),
        ("\x1b[?69h\x1b[3;3H\x1b[10;10s", ((1, 24), (1, 80)), (3, 3)),
    ],
)
def test_margins_as_xterm_sets_them(sequence, margins, cursor):
    board = _run(sequence)
    assert (_margins(board), _cursor(board)) == (margins, cursor)


# --- text within DECSLRM margins: bounded by the right margin from its left, wraps to the left margin --- #

LR = "\x1b[?69h\x1b[10;30s"
Q = "Q" * 30


@pytest.mark.parametrize(
    ("sequence", "lines", "cursor"),
    [
        (LR + "\x1b[2;5H" + Q, ["", "    " + "Q" * 26, " " * 9 + "QQQQ"], (3, 14)),  # left of the margin
        (LR + "\x1b[2;35H" + "Q" * 50, ["", " " * 34 + "Q" * 46, " " * 9 + "QQQQ"], (3, 14)),  # right of it
        ("\x1b[5;10r" + LR + "\x1b[2;15H" + Q, ["", " " * 14 + "Q" * 16, " " * 9 + "Q" * 14], (3, 24)),  # any row
        ("\x1b[1;3r" + LR + "\x1b[3;5H" + Q, ["", " " * 9 + "Q" * 21, "    " + "Q" * 9], (3, 14)),  # scrolls the box
        ("\x1b[1;3r" + LR + "\x1b[24;15H" + Q, ["", "", ""], (24, 24)),  # below the region: no scroll
    ],
)
def test_text_between_left_and_right_margins(sequence, lines, cursor):
    board = _run(sequence)
    assert (_lines(board), _cursor(board)) == (lines, cursor)


@pytest.mark.parametrize(
    ("sequence", "cursor"),
    [
        (LR + "\x1b[2;5H\r", (2, 1)),  # left of the margin: the screen edge
        (LR + "\x1b[2;15H\r", (2, 10)),
        (LR + "\x1b[2;35H\r", (2, 10)),
        (LR + "\x1b[2;5H\x1bE", (3, 1)),  # NEL
    ],
)
def test_carriage_return_goes_to_the_left_margin_from_its_right(sequence, cursor):
    assert _cursor(_run(sequence)) == cursor


# --- relative moves stop at a margin they start inside; the region is rows 5-10, columns 10-30 --- #

BOX = "\x1b[?69h\x1b[10;30s\x1b[5;10r"


@pytest.mark.parametrize(
    ("sequence", "cursor"),
    [
        ("\x1b[7;20H\x1b[99A", (5, 20)),  # CUU
        ("\x1b[15;20H\x1b[99A", (5, 20)),  # from below the region
        ("\x1b[2;20H\x1b[99A", (1, 20)),  # from above it: the screen edge
        ("\x1b[7;40H\x1b[99A", (5, 40)),  # columns don't matter
        ("\x1b[7;20H\x1b[99B", (10, 20)),  # CUD
        ("\x1b[2;5H\x1b[99B", (10, 5)),
        ("\x1b[15;20H\x1b[99B", (24, 20)),
        ("\x1b[7;20H\x1b[99C", (7, 30)),  # CUF
        ("\x1b[2;5H\x1b[99C", (2, 30)),  # from left of the margin, and rows don't matter
        ("\x1b[7;40H\x1b[99C", (7, 80)),
        ("\x1b[7;20H\x1b[99D", (7, 10)),  # CUB
        ("\x1b[7;40H\x1b[99D", (7, 10)),  # from right of the margin
        ("\x1b[7;5H\x1b[99D", (7, 1)),
        ("\x1b[7;20H\x1b[99E", (10, 10)),  # CNL
        ("\x1b[15;20H\x1b[99E", (24, 10)),
        ("\x1b[7;5H\x1b[99E", (10, 1)),
        ("\x1b[7;20H\x1b[99F", (5, 10)),  # CPL
        ("\x1b[2;20H\x1b[99F", (1, 10)),
        ("\x1b[7;20H\x1b[99e", (24, 20)),  # VPR and HPR ignore the margins
        ("\x1b[7;20H\x1b[99a", (7, 80)),
        ("\x1b[?6h\x1b[3;5H\x1b[99e", (10, 14)),  # but not in origin mode
        ("\x1b[?6h\x1b[3;5H\x1b[99a", (7, 30)),
    ],
)
def test_relative_moves_stop_at_the_margins_they_start_inside(sequence, cursor):
    assert _cursor(_run(BOX + sequence)) == cursor


# --- tabs: the right margin stops them from anywhere, the left only in origin mode --- #


@pytest.mark.parametrize(
    ("sequence", "cursor"),
    [
        ("\x1b[7;20H\x1b[Z", (7, 17)),
        ("\x1b[7;20H\x1b[2Z", (7, 9)),  # past the left margin
        ("\x1b[7;40H\x1b[9Z", (7, 1)),
        ("\x1b[7;5H\x1b[Z", (7, 1)),
        ("\x1b[?6h\x1b[3;10H\x1b[9Z", (7, 10)),  # origin mode
        ("\x1b[7;20H\x1b[2I", (7, 30)),
        ("\x1b[7;35H\x1b[I", (7, 30)),  # right of the margin: back to it
        ("\x1b[7;35H\t", (7, 30)),
        ("\x1b[7;5H\t\t\t\t\t", (7, 30)),
    ],
)
def test_tabs_and_the_margins(sequence, cursor):
    assert _cursor(_run(BOX + sequence)) == cursor


# --- CHA and HPA are relative to the left margin in origin mode --- #


@pytest.mark.parametrize(
    ("sequence", "cursor"),
    [
        ("\x1b[7;20H\x1b[5G", (7, 5)),
        ("\x1b[7;20H\x1b[99`", (7, 80)),
        ("\x1b[?6h\x1b[3;5H\x1b[1G", (7, 10)),
        ("\x1b[?6h\x1b[3;5H\x1b[2G", (7, 11)),
        ("\x1b[?6h\x1b[3;5H\x1b[99G", (7, 30)),
        ("\x1b[?6h\x1b[3;5H\x1b[2`", (7, 11)),
        ("\x1b[?6h\x1b[3;5H\x1b[99`", (7, 30)),
    ],
)
def test_column_position_in_origin_mode(sequence, cursor):
    assert _cursor(_run(BOX + sequence)) == cursor


# --- LF, VT, FF, IND, NEL and RI don't scroll from outside the left and right margins --- #

X = BOX + "\x1b[10;15Hx"  # on the bottom margin


@pytest.mark.parametrize("control", ["\n", "\x0b", "\x0c", "\x1bD"])
@pytest.mark.parametrize(
    ("position", "cursor", "x_row"),
    [
        ("10;40", (10, 40), 10),  # right of the margins, on the bottom one: nothing happens
        ("10;5", (10, 5), 10),
        ("24;40", (24, 40), 10),
        ("9;40", (10, 40), 10),
        ("10;20", (10, 20), 9),  # inside: it scrolls
    ],
)
def test_index_outside_the_left_and_right_margins(control, position, cursor, x_row):
    board = _run(f"{X}\x1b[{position}H{control}")
    assert (_cursor(board), _lines(board, 10)[x_row - 1]) == (cursor, " " * 14 + "x")


@pytest.mark.parametrize(
    ("position", "cursor", "x_row"),
    [("10;40", (10, 10), 10), ("10;5", (10, 1), 10), ("24;40", (24, 10), 10), ("10;20", (10, 10), 9)],
)
def test_nel_indexes_before_it_returns(position, cursor, x_row):
    board = _run(f"{X}\x1b[{position}H\x1bE")
    assert (_cursor(board), _lines(board, 10)[x_row - 1]) == (cursor, " " * 14 + "x")


@pytest.mark.parametrize(
    ("position", "cursor", "scrolled"),
    [("5;40", (5, 40), False), ("5;5", (5, 5), False), ("1;40", (1, 40), False), ("6;40", (5, 40), False),
     ("5;20", (5, 20), True)],
)  # fmt: skip
def test_reverse_index_outside_the_left_and_right_margins(position, cursor, scrolled):
    board = _run(f"{X}\x1b[{position}H\x1bM")
    assert (_cursor(board), _lines(board, 10)[9]) == (cursor, "" if scrolled else " " * 14 + "x")


# --- DECALN resets what it draws over: margins, origin mode, rendition and line sizes --- #


@pytest.mark.parametrize(
    "sequence",
    ["\x1b[5;5H\x1b#8", BOX + "\x1b[7;20H\x1b#8", BOX + "\x1b[?6h\x1b[3;5H\x1b#8", "\x1b[1;31m\x1b#6\x1b#8"],
)
def test_decaln_homes_and_resets(sequence):
    board = _run(sequence)
    assert (_margins(board), _cursor(board), _deccir(board)) == (
        ((1, 24), (1, 80)),
        (1, 1),
        "1;1;1;@;@;@;0;2;@;BBBB",
    )
    assert _lines(board, 24) == ["E" * 80] * 24
    assert board.blitter.current_page.get_line_attribute(0) == LINE_SINGLE


def test_decaln_keeps_the_colours_and_protection():
    board = _run('\x1b[1;3;4;7;31;42m\x1b[1"q\x1b#8')
    assert style_to_ansi(board.style.current) == "\x1b[31;42m"
    assert board.style.current.protected


# --- resets --- #


def test_decstr_resets_left_and_right_margin_mode():
    board = _run("\x1b[?69h\x1b[!p\x1b[2;4s\x1b[3;3Habc")
    assert (_lines(board, 4)[2:], _cursor(board)) == (["  abc", ""], (3, 6))


def test_ris_returns_to_80_columns():
    board = _run("\x1b[?40h\x1b[?3h")
    assert board.width == 132
    board.feed_host_data(b"\x1bc")
    assert (board.width, _margins(board)) == (80, ((1, 24), (1, 80)))


# --- ICH and DCH honour only the left and right margins --- #


@pytest.mark.parametrize(
    ("sequence", "lines"),
    [
        ("abcde\x1b[2;3r\x1b[1;1H\x1b[99P", ["", ""]),  # above the scroll region
        ("abcde\x1b[2;3r\x1b[1;1H\x1b[2@", ["  abcde", ""]),
        ("\x1b[?69h\x1b[3;7s\x1b[2;3r\x1b[1;1Habcdefghij\x1b[1;4H\x1b[2P", ["abcfg", "  hij"]),
        ("\x1b[?69h\x1b[3;7s\x1b[1;1Habcdefghij\x1b[1;9H\x1b[2P", ["abcdefg", "  hij"]),  # right of the margins
        ("\x1b[?69h\x1b[3;7s\x1b[1;1Habcdefghij\x1b[1;9H\x1b[2@", ["abcdefg", "  hij"]),
    ],
)
def test_ich_and_dch_outside_the_scroll_region(sequence, lines):
    assert _lines(_run(sequence), 2) == lines


# --- reverse wraparound (CursorBack) --- #
# xterm 407 crashes reverse-wrapping up from the top row of the screen when it has no saved lines, so
# those cases are not here; bittty stops there.

MARGINS = "\x1b[?69h\x1b[5;10s\x1b[3;6r"  # columns 5-10, rows 3-6
WRAPPED = "\x1b[1;1H" + "x" * 85  # row 1 wraps into row 2


@pytest.mark.parametrize(
    ("mode", "autowrap", "sequence", "cursor"),
    [
        (45, True, "\x1b[3;1H\x08", (3, 1)),
        (45, True, "\x1b[1;1H" + WRAPPED + "\r\x08", (1, 80)),
        (45, True, "\x1b[1;1H" + WRAPPED + "\r\x1b[3D", (1, 78)),
        (45, True, "\x1b[1;80HX\x08", (1, 80)),
        (45, True, "\x1b[1;80HX\x1b[2D", (1, 80)),
        (45, True, "\x1b[3;1H\x1b[85D", (3, 1)),
        (45, True, "\x1b[24;1H\x08", (24, 1)),
        (45, True, "\x1b[3;1H" + "y" * 170 + "\r\x1b[200D", (3, 1)),
        (45, True, MARGINS + "\x1b[4;5H\x08", (4, 5)),
        (45, True, MARGINS + "\x1b[3;5H\x08", (3, 5)),
        (45, True, MARGINS + "\x1b[4;1H\x08", (4, 1)),
        (45, True, MARGINS + "\x1b[4;12H\x1b[10D", (4, 5)),
        (45, True, MARGINS + "\x1b[8;5H\x08", (7, 5)),
        (45, True, MARGINS + "\x1b[3;5Habcdefghij\r\x08", (3, 10)),
        (45, True, MARGINS + "\x1b[8;5Hzzzzzzzz\r\x08", (8, 10)),
        (45, True, MARGINS + "\x1b[4;3H\x1b[5D", (4, 1)),
        (45, True, MARGINS + "\x1b[3;5H\x1b[13D", (3, 5)),
        (45, True, MARGINS + "\x1b[6;10HQ\x08", (6, 10)),
        (45, True, MARGINS + "\x1b[6;10HQ\x1b[3D", (6, 9)),
        (45, True, MARGINS + "\x1b[8;1H\x08", (7, 1)),
        (45, True, MARGINS + "\x1b[8;12H\x08", (8, 11)),
        (1045, True, "\x1b[3;1H\x08", (2, 80)),
        (1045, True, "\x1b[1;1H" + WRAPPED + "\r\x08", (1, 80)),
        (1045, True, "\x1b[1;1H" + WRAPPED + "\r\x1b[3D", (1, 78)),
        (1045, True, "\x1b[1;1H" + WRAPPED + "\r\x1b[90D", (24, 71)),
        (1045, True, "\x1b[1;1H\x08", (24, 80)),
        (1045, True, "\x1b[1;80HX\x08", (1, 80)),
        (1045, True, "\x1b[1;80HX\x1b[2D", (1, 80)),
        (1045, True, "\x1b[3;1H\x1b[85D", (1, 76)),
        (1045, True, "\x1b[24;1H\x08", (23, 80)),
        (1045, True, "\x1b[3;1H" + "y" * 170 + "\r\x1b[200D", (2, 41)),
        (1045, True, MARGINS + "\x1b[4;5H\x08", (3, 10)),
        (1045, True, MARGINS + "\x1b[3;5H\x08", (6, 10)),
        (1045, True, MARGINS + "\x1b[4;1H\x08", (3, 10)),
        (1045, True, MARGINS + "\x1b[4;12H\x1b[10D", (3, 8)),
        (1045, True, MARGINS + "\x1b[8;5H\x08", (7, 10)),
        (1045, True, MARGINS + "\x1b[3;5Habcdefghij\r\x08", (3, 10)),
        (1045, True, MARGINS + "\x1b[8;5Hzzzzzzzz\r\x08", (8, 10)),
        (1045, True, MARGINS + "\x1b[4;3H\x1b[5D", (3, 8)),
        (1045, True, MARGINS + "\x1b[3;5H\x1b[13D", (4, 10)),
        (1045, True, MARGINS + "\x1b[6;10HQ\x08", (6, 10)),
        (1045, True, MARGINS + "\x1b[6;10HQ\x1b[3D", (6, 9)),
        (1045, True, MARGINS + "\x1b[8;1H\x08", (7, 10)),
        (1045, True, MARGINS + "\x1b[8;12H\x08", (8, 11)),
        (1045, False, "\x1b[3;1H\x08", (3, 1)),
        (45, False, "\x1b[1;1H" + WRAPPED + "\r\x08", (1, 1)),
    ],
)
def test_reverse_wraparound(mode, autowrap, sequence, cursor):
    board = _run(f"\x1b[?{mode}h" + ("\x1b[?7h" if autowrap else "\x1b[?7l") + sequence)
    assert _cursor(board) == cursor
