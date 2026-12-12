"""Soft character sets (DECDLD): fonts the host loads, then designates and prints like those in ROM.

Checked against a real VT340 (hackerb9's vt340test: DEC's APL font for it, and the glyphs it
drew, copied back off its screen in apl/aplfontb9/chars-orig), and the VT220 and VT510 references.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.graphics.kitty import PLACEHOLDER
from bittty.model import VT220, VT340, VT510, XTERM
from bittty.graphics.soft_fonts import ERROR, is_soft
from bittty.style import Style
from bittty.terminals.raster import HALF_BLOCKS, soften
from bittty.text.width import WidthPolicy

ST = "\x1b\\"

# From DEC's APL font for the VT340 (DCS 1;1;1;10;1;2;20;0;0 { &0 ...), three of its characters,
# and what the VT340 drew for each.
APL = {
    "A": (
        "/?OOOOOOO~~/????????FF",
        [*[".........."] * 6, *["........##"] * 4, ".#########", *["........##"] * 4, *[".........."] * 5],
    ),
    "k": (
        "/?{myYMYym{/??@@@@@@@",
        [*[".........."] * 7, "..#######.", ".##..#..##", ".#########", ".#.##.##.#", ".###...###", "..#######."]
        + [".........."] * 7,
    ),
    "}": (
        "owGGwo/?@\\|`_{[/????AA]]AA",
        [*[".........."] * 3, ".####.....", "##..##....", "##..##....", ".####.....", ".........."]
        + ["..##..##..", "..##..##..", "..##..##..", "...####...", "..........", "....######"]
        + ["......##..", "......##..", "......##..", *[".........."] * 3],
    ),
}

SOLID = "~~~~~~~~~~/~~~~~~~~~~/~~~~~~~~~~/~~~~~~~~~~"  # every pixel of a 10 x 24 matrix
TOP = "~~~~~~~~~~/~~~~~~~~~~"  # the top 12 rows


def _board(model=VT340, width=80, **kwargs):
    board = Board(width=width, height=24, model=model, **kwargs)
    board.host.attach(MemoryConnection())
    return board


def _feed(board, *parts):
    board.feed_host_data("".join(parts).encode("latin-1"))


def dld(params, name, *characters):
    return f"\x1bP{params}{{{name}{';'.join(characters)}{ST}"


def _chars(board, y=0):
    return board.blitter.main_page.get_line_text(y)


def _picture(glyph):
    return ["".join("#" if glyph.lit(x, y) else "." for x in range(glyph.width)) for y in range(glyph.height)]


def _shown(board, x=0, y=0):
    """The pixels of the character in a cell, as rows of # and ."""
    return _picture(board.display.glyph(_chars(board, y)[x]))


def test_a_vt340_draws_decs_apl_font_as_it_did():
    board = _board()
    for char, (pattern, _) in APL.items():
        _feed(board, dld(f"1;{ord(char) - 0x20};1;10;1;2;20;0;0", "&0", pattern))
    _feed(board, "\x1b(&0Ak}")
    assert [_shown(board, x) for x in range(3)] == [picture for _, picture in APL.values()]


def test_the_vt220_manuals_a():
    """A 7 x 10 character, the VT220's default, in the middle of its 10 x 10 cell (VT220 RM 4.16.3)."""
    board = _board(VT220)
    _feed(board, dld("1;1;1", " @", "ogcacgo/B?????B"), "\x1b( @!")
    assert _shown(board) == [
        "..........",
        "....#.....",
        "...#.#....",
        "..#...#...",
        ".#.....#..",
        ".#######..",
        ".#.....#..",
        ".#.....#..",
        "..........",
        "..........",
    ]


def test_a_set_is_designated_once_it_is_loaded():
    board = _board()
    _feed(board, "\x1b( @!", dld("1;1;1;10;1;2;20", " @", SOLID), "!\x1b( @!")
    first, second, third = _chars(board)[:3]
    assert (first, second) == ("!", "!")
    assert is_soft(third)


def test_characters_not_loaded_are_undefined():
    """They show the reversed question mark (VT510 RM)."""
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), '\x1b( @!"')
    loaded, not_loaded = _chars(board)[:2]
    assert board.display.glyph(loaded) is not None
    assert is_soft(not_loaded) and board.display.glyph(not_loaded) is None


def test_the_starting_character():
    board = _board()
    _feed(board, dld("1;33;1;10;1;2;20", " @", SOLID, TOP), "\x1b( @@AB")
    assert [board.display.glyph(char) is not None for char in _chars(board)[:3]] == [False, True, True]


def test_a_94_character_set_has_nothing_at_2_0():
    """A load starting at 2/0 of a 94-character set loses its first character to it (VT510 RM)."""
    board = _board()
    _feed(board, dld("1;0;1;10;1;2;20", " @", TOP, SOLID), "\x1b( @!")
    assert _shown(board) == ["#" * 10] * 20


def test_a_96_character_set_goes_in_g1_to_g3():
    board = _board()
    _feed(board, dld("1;0;1;10;1;2;20;1", "A", SOLID), "\x1b-A\x0e \x0f\x1b[?42h\x1b(A#")
    uk = _chars(board)[1]
    assert _shown(board) == ["#" * 10] * 20
    assert uk == "£"  # a 94-character "A" is still the UK set


def test_a_set_named_for_one_in_rom_replaces_it():
    """A soft "B" is drawn for ASCII, until a load of another set clears it: hackerb9's resetfont.sh."""
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", "B", SOLID), "!", dld("1;1;2", " @"), "!")
    replaced, ascii = _chars(board)[:2]
    assert board.display.glyph(replaced) is not None
    assert ascii == "!"


def test_a_vt220_redraws_the_characters_shown_from_a_set_reloaded():
    board = _board(VT220)
    _feed(board, dld("1;1;1", " @", "~~~~~~~/~~~~~~~"), "\x1b( @!")
    _feed(board, dld("1;1;1", " @", "???????/???????"))
    assert _shown(board) == ["." * 10] * 10


def test_a_vt340_leaves_the_characters_shown_as_they_were():
    """ "The control string does not affect the characters currently on the screen" (EK-VT3XX-TP-002)."""
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), "\x1b( @!")
    _feed(board, dld("1;1;1;10;1;2;20", " @", TOP), "!")
    assert _shown(board, 0) == ["#" * 10] * 20
    assert _shown(board, 1) == ["#" * 10] * 12 + ["." * 10] * 8


def test_another_set_leaves_the_characters_shown_from_the_last_undefined():
    """ "Characters currently displayed from the old set become reverse question marks" (VT510 RM)."""
    board = _board(VT510)
    _feed(board, dld("1;1;1;10;1;2;16", " @", SOLID), "\x1b( @!", dld("1;1;1;10;1;2;16", " A", SOLID))
    assert board.display.glyph(_chars(board)[0]) is None


@pytest.mark.parametrize(("erase", "kept"), [(0, False), (1, True)])
def test_erase_control(erase, kept):
    """0 erases the set's other characters before loading, 1 only those reloaded."""
    board = _board(VT510)
    _feed(board, dld("1;1;1;10;1;2;16", " @", SOLID, SOLID), dld(f"1;1;{erase};10;1;2;16", " @", TOP))
    _feed(board, '\x1b( @"')
    assert (board.display.glyph(_chars(board)[0]) is not None) == kept


def test_erase_control_2_erases_every_set():
    board = _board(VT510)
    _feed(board, dld("1;1;1;10;1;2;16", " @", SOLID), dld("2;1;2;10;1;2;16", " A", SOLID))
    _feed(board, "\x1b( @!\x1b( A!")
    gone, loaded = _chars(board)[:2]
    assert gone == "!"  # " @" is no longer a set: the designation is ignored
    assert board.display.glyph(loaded) is not None


def test_a_vt510_holds_two_sets_at_once():
    """Font number 0 loads the first empty buffer (VT510 RM)."""
    board = _board(VT510)
    _feed(board, dld("0;1;1;10;1;2;16", " @", SOLID), dld("0;1;1;10;1;2;16", " A", TOP))
    _feed(board, "\x1b( @\x1b) A!\x0e!")
    assert _shown(board, 0) == ["#" * 10] * 16
    assert _shown(board, 1) == ["#" * 10] * 12 + ["." * 10] * 4


def test_the_last_set_loaded_of_a_name_is_the_one_used():
    board = _board(VT510)
    _feed(board, dld("1;1;1;10;1;2;16", " @", SOLID), dld("2;1;1;10;1;2;16", " @", TOP), "\x1b( @!")
    assert _shown(board) == ["#" * 10] * 12 + ["." * 10] * 4


def test_132_columns_have_their_own_glyphs():
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), dld("1;1;1;6;2;2;20", " @", TOP), "\x1b( @!")
    char = _chars(board)[0]
    assert board.display.glyph(char).width == 10
    _feed(board, "\x1b[?3h")
    assert _picture(board.display.glyph(char)) == ["######"] * 12 + ["......"] * 8


def test_a_set_with_glyphs_for_one_width_is_drawn_in_both():
    """ "You can use a loaded font in 80 or 132 columns" (VT220 RM 4.16.2)."""
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), "\x1b( @!")
    char = _chars(board)[0]
    _feed(board, "\x1b[?3h")
    assert _picture(board.display.glyph(char)) == ["#" * 10] * 20


def test_a_vt340_draws_a_vt220_font_twice_as_tall():
    """hackerb9 (vt340test, apl/aplfontb9): the VT340 doubles the height of VT220 fonts."""
    board = _board()
    _feed(board, dld("1;1;1;4", " @", "ogcacgo/B?????B"), "\x1b( @!")
    rows = _shown(board)
    assert len(rows) == 20 and rows[0::2] == rows[1::2]
    assert rows[2] == "....#....."


@pytest.mark.parametrize(("text_or_full", "left"), [(1, 2), (2, 0)])
def test_a_text_font_is_centred_and_a_full_cell_one_is_not(text_or_full, left):
    board = _board(VT510)
    _feed(board, dld(f"1;1;1;6;1;{text_or_full};16", " @", SOLID), "\x1b( @!")
    assert _shown(board)[0] == "." * left + "######" + "." * (4 - left)


@pytest.mark.parametrize(
    ("model", "params"),
    [
        (VT510, "3;1;1;10;1;2;16"),  # no third buffer
        (VT510, "1;96;1;10;1;2;16"),  # past 7/15
        (VT510, "1;1;3;10;1;2;16"),  # no erase control 3
        (VT510, "1;1;1;1;1;2;16"),  # no character matrix 1
        (VT510, "1;1;1;11;1;2;16"),  # wider than the cell
        (VT510, "1;1;1;10;3;2;16"),  # no font set size 3
        (VT510, "1;1;1;10;1;3;16"),  # neither text nor full cell
        (VT510, "1;1;1;10;1;2;17"),  # taller than the cell
        (VT510, "1;1;1;10;1;2;16;2"),  # neither 94 nor 96 characters
        (VT220, "1;1;1;0;0;0;0;1"),  # a VT220 has no 96-character sets
        (VT340, "1;1;1;10;1;2;21"),  # taller than a VT340's cell
    ],
)
def test_a_load_with_a_parameter_it_cannot_take_is_ignored(model, params):
    board = _board(model)
    _feed(board, dld(params, " @", SOLID), "\x1b( @!")
    assert _chars(board)[0] == "!"


def test_vt100_mode_has_no_soft_sets():
    board = _board(VT220)
    _feed(board, '\x1b[61"p', dld("1;1;1", " @", SOLID), '\x1b[62;1"p', "\x1b( @!")
    assert _chars(board)[0] == "!"


@pytest.mark.parametrize(("reset", "kept"), [("\x1bc", False), ("\x1b[!p", True)])
def test_ris_clears_the_sets_and_decstr_keeps_them(reset, kept):
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), reset, "\x1b( @!")
    assert is_soft(_chars(board)[0]) == kept


def test_terminals_without_soft_sets_ignore_them():
    board = _board(XTERM)
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), "\x1b( @!")
    assert _chars(board)[0] == "!"


def test_a_soft_character_is_one_cell_though_the_private_use_area_is_ambiguous():
    board = _board(width_policy=WidthPolicy(ambiguous_width=2))
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID), "\x1b( @!!")
    assert board.cursor.x == 2


def test_a_reload_has_the_screen_drawn_again():
    """The cells are the same, but a VT220 draws them from the set as it now is."""
    board = _board(VT220)
    _feed(board, dld("1;1;1", " @", SOLID), "\x1b( @!")
    page = board.blitter.main_page
    seen = page.observe()
    _feed(board, dld("1;1;1", " @", TOP))
    assert page.changed_rows(seen) == list(range(24))


def test_a_chrome_without_graphics_draws_them_in_half_blocks():
    board = _board()
    _feed(board, dld("1;1;1;10;1;2;20", " @", SOLID, TOP), '\x1b( @!"#')
    cells = [(Style(), char) for char in _chars(board)[:4]]
    assert [char for _, char in soften(cells, board.display.glyph, HALF_BLOCKS)] == ["█", "▀", ERROR, " "]


def test_soft_characters_stay_clear_of_kittys_image_placeholder():
    assert not is_soft(PLACEHOLDER) and not any(is_soft(chr(code)) for code in range(0x10EEEE, 0x110000))


def test_a_chrome_without_graphics_draws_a_placeholder_blank_for_its_image_to_show_in():
    board = _board()
    cells = [(Style(), PLACEHOLDER + "̅"), (Style(), "x")]
    assert [char for _, char in soften(cells, board.display.glyph, HALF_BLOCKS)] == [" ", "x"]
