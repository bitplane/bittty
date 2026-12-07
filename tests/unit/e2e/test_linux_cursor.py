"""The linux console's cursor types: CSI ? Ps ; Ps ; Ps c, as drivers/tty/vt/vt.c keeps them.

The first parameter's low four bits are the size: the default (0), none (1), an underline (2), the
lower third (3), the lower half (4), two thirds (5) or a block (6); any other is the default, an
underline. Adding 16 to it turns on the software cursor, which draws the cell under the cursor in its
attribute byte ORed with the third parameter and then XORed with the second (add_softcursor).
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import LINUX, XTERM
from bittty.style import Color, Style

E = "\x1b"


def _board(data: str, model=LINUX) -> Board:
    board = Board(width=20, height=3, model=model)
    board.host.attach(MemoryConnection())
    board.parser.feed(data)
    return board


def _indexed(n: int) -> Color:
    return Color("indexed", n)


@pytest.mark.parametrize(
    ("data", "shape"),
    [
        ("", "underline"),  # cur_default
        (E + "[?6c", "block"),
        (E + "[?3c", "lower third"),
        (E + "[?4c", "lower half"),
        (E + "[?5c", "two thirds"),
        (E + "[?6c" + E + "[?2c", "underline"),
        (E + "[?6c" + E + "[?0c", "underline"),  # cnorm
        (E + "[?6c" + E + "[?8c", "underline"),  # cvvis: no size 8, so the default
        (E + "[?6c" + E + "[?c", "underline"),
        (E + "[?22c", "block"),  # 16 | 6: the soft cursor on a block
        (E + "[?6c" + E + "c", "underline"),  # RIS
        (E + "[?6c" + E + "7" + E + "[?2c" + E + "8", "underline"),  # DECSC does not save it
    ],
)
def test_the_cursor_size(data, shape):
    assert _board(data).display.cursor_shape == shape


def test_size_1_hides_the_cursor_and_the_default_shows_it():
    board = _board(E + "[?1c")
    assert board.display.cursor_shape is None
    assert board.display.cursor is None
    board.parser.feed(E + "[?0c")
    assert board.display.cursor == (0, 0)


def test_a_soft_cursor_alone_shows_where_the_cursor_is():
    board = _board("ab" + E + "[?17;0;64c")  # size none, soft: vga-softcursor.rst's red block
    assert board.display.cursor_shape is None
    assert board.display.cursor == (2, 0)
    assert board.display.soft_cursor == Style(bg=_indexed(1))


def test_dectcem_hides_the_soft_cursor_too():
    assert _board(E + "[?17;0;64c" + E + "[?25l").display.cursor is None


@pytest.mark.parametrize(
    ("data", "style"),
    [
        ("", None),  # no soft cursor
        (E + "[?6;0;64c", None),  # its bit not set
        (E + "[?16;127c", Style(fg=_indexed(8), bg=_indexed(7))),  # 0x07 ^ 0x7f
        (E + "[?16;0;128c", Style(blink=True)),  # the blink bit, which the background's top bit is
        # always a different background: none changed, so it is flipped
        (E + "[?48c", Style(bg=_indexed(7))),
        # and a foreground unlike the background: 0x77 has them alike, so the foreground is flipped
        (E + "[?112c", Style(fg=_indexed(0), bg=_indexed(7))),
        # VGA numbers its hues blue, green, red: green XOR blue is cyan, not yellow
        (E + "[32m" + E + "[?16;1c", Style(fg=_indexed(6))),
        (E + "[?16;0;64c" + E + "c", None),  # RIS
    ],
)
def test_the_soft_cursor_changes_the_attribute_byte(data, style):
    board = _board(data + "x\r")
    assert board.display.soft_cursor == style


def test_the_soft_cursor_follows_the_cell_under_the_cursor():
    board = _board(E + "[?16;0;64c" + E + "[42mx" + E + "[m\r")
    assert board.display.soft_cursor == Style(bg=_indexed(3))  # green | red: yellow
    board.parser.feed(E + "[C")
    assert board.display.soft_cursor == Style(bg=_indexed(1))


def test_other_terminals_have_no_cursor_types():
    board = _board(E + "[?1c" + E + "[?16;0;64c", model=XTERM)
    assert board.display.cursor_shape == "block"
    assert board.display.cursor == (0, 0)
    assert board.display.soft_cursor is None


# --- gpm's mouse pointer: CSI ? Ps ; Ps m, the mask complement_pos XORs the cell's screen word with --- #


@pytest.mark.parametrize(
    ("data", "char", "style"),
    [
        ("", "A", Style(fg=_indexed(0), bg=_indexed(7))),  # 0x7700: 07 is 70, the hues inverted
        (E + "[?1m", "A", Style(fg=_indexed(3))),  # 07 ^ 01 is 06, VGA's brown, SGR's 3
        (E + "[?119;1m", "@", Style(fg=_indexed(0), bg=_indexed(7))),  # the glyph's place, 41 ^ 01
        (E + "[?0;1m", "A", Style(fg=_indexed(0), bg=_indexed(7))),  # a first of 0: the power-on mask
        (E + "[?m", "A", Style(fg=_indexed(0), bg=_indexed(7))),
        (E + "[?1m" + E + "c", "A", Style(fg=_indexed(0), bg=_indexed(7))),  # RIS
    ],
)
def test_the_pointer_xors_the_screen_word(data, char, style):
    board = _board(data + "A")
    assert board.display.pointer(0, 0) == (char, style)


def test_a_character_past_the_fonts_256_keeps_its_glyph():
    assert _board(E + "[?119;1m" + "€").display.pointer(0, 0) == ("€", Style(fg=_indexed(0), bg=_indexed(7)))


def test_other_terminals_leave_the_pointer_to_the_chrome():
    assert _board("A", model=XTERM).display.pointer(0, 0) is None
