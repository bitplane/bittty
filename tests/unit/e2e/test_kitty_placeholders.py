"""kitty's Unicode placeholders and relative placements (graphics-protocol.rst, with graphics.c's
grman_put_cell_image and screen.c's render_line_graphics): both are worked out from the lines as
they are drawn, so they are read through the display port's bands."""

import base64

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.graphics.kitty import DIACRITICS, PLACEHOLDER, Run, placeholder_runs
from bittty.model import BITTTY, KITTY
from bittty.present import RowsScrolledOff
from bittty.style import Color, Style
from tests.unit.helpers import Recorder

ST = "\x1b\\"
P = PLACEHOLDER
ZERO, ONE, TWO = "̅", "̍", "̎"  # the diacritics for 0, 1 and 2


def g(controls, payload=b""):
    return f"\x1b_G{controls}{';' + base64.b64encode(payload).decode() if payload else ''}{ST}"


def _red(width, height):
    return b"\xff\x00\x00\xff" * (width * height)


def _board(model=KITTY, width=20, height=6):
    board = Board(width=width, height=height, model=model)
    board.set_caps(TerminalCaps(cell_px=(10, 20)))
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _feed(board, *sequences):
    board.feed_host_data("".join(sequences).encode())


def _image(board, image_id=42, width=20, height=40, controls=""):
    """An image kept, not shown, quietly, as a program using placeholders sends it."""
    _feed(board, g(f"a=t,f=32,s={width},v={height},i={image_id},q=2{controls}", _red(width, height)))


def _drawn(board):
    """(row, column, source, offset, size, band row) of each image the screen draws, row by row."""
    page = board.blitter.current_page
    bands = board.display.bands([page.line(y) for y in range(page.height)])
    return [
        (y, band.placement.column, band.placement.source, band.placement.offset, band.placement.size, band.row)
        for y, row in enumerate(bands)
        for band in row
    ]


# --- reading placeholders --- #


def _cells(text, fg=Color("indexed", 42), underline=None):
    style = Style(fg=fg, underline_color=underline)
    return [(style, char) for char in text]


def test_the_diacritics_are_kittys_297():
    assert len(DIACRITICS) == 297 and DIACRITICS[:3] == ZERO + ONE + TWO and DIACRITICS[-1] == "\U0001d244"


def test_a_run_is_placeholders_side_by_side_with_the_same_ids():
    cells = _cells([P + ZERO + ZERO, P + ZERO + ONE, "x", P + ONE + ZERO])
    assert placeholder_runs(cells) == [Run(0, 2, 42, 0, 0, 0), Run(3, 1, 42, 0, 1, 0)]


def test_marks_left_out_follow_from_the_cell_to_the_left():
    """The spec's 2 x 3 example: the first column's row marks, and bare placeholders."""
    assert placeholder_runs(_cells([P + ONE, P, P])) == [Run(0, 3, 42, 0, 1, 0)]
    assert placeholder_runs(_cells([P, P])) == [Run(0, 2, 42, 0, 0, 0)]


def test_marks_that_disagree_with_the_cell_to_the_left_start_a_new_run():
    assert placeholder_runs(_cells([P + ZERO + ZERO, P + ZERO + TWO])) == [
        Run(0, 1, 42, 0, 0, 0),
        Run(1, 1, 42, 0, 0, 2),
    ]


def test_the_third_mark_is_the_ids_top_byte():
    assert placeholder_runs(_cells([P + ZERO + ZERO + TWO, P]))[0].image == 42 + (2 << 24)


def test_a_truecolour_foreground_is_24_bits_of_id_and_the_underline_the_placement():
    cells = _cells([P], fg=Color("rgb", (1, 2, 3)), underline=Color("indexed", 7))
    assert placeholder_runs(cells) == [Run(0, 1, 0x010203, 7, 0, 0)]


def test_another_id_starts_a_new_run():
    cells = _cells([P]) + _cells([P], fg=Color("indexed", 43))
    assert [run.image for run in placeholder_runs(cells)] == [42, 43]


# --- virtual placements, and what placeholders show --- #


def test_a_virtual_placement_is_shown_nowhere_and_the_cursor_stays():
    board, wire = _board()
    _image(board)
    _feed(board, "\x1b[2;3H", g("a=p,U=1,i=42,c=2,r=2"))
    assert board.blitter.current_page.placements() == {} and _drawn(board) == []
    assert (board.cursor.x, board.cursor.y) == (2, 1) and wire.data == [f"\x1b_Gi=42;OK{ST}"]


def test_placeholders_show_their_cells_of_the_image():
    """The spec's 2 x 2 example: a 20 x 40 image in a 2 x 2 box of 10 x 20 cells fits it exactly."""
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,c=2,r=2,q=2"), "\x1b[2;4H")
    _feed(board, f"\x1b[38;5;42m{P}{ZERO}{ZERO}{P}{ZERO}{ONE}\x1b[39m\r\n\x1b[3C")
    _feed(board, f"\x1b[38;5;42m{P}{ONE}{ZERO}{P}{ONE}{ONE}\x1b[39m")
    assert _drawn(board) == [
        (1, 3, (0, 0, 20, 20), (0, 0), (20, 20), 0),
        (2, 3, (0, 20, 20, 20), (0, 0), (20, 20), 0),
    ]


def test_the_image_keeps_its_shape_centred_in_its_box():
    """A 20 x 40 image in 4 x 2 cells (40 x 40 pixels) is 20 pixels wide, 10 in from either side."""
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,c=4,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}{P}{P}{P}")
    assert _drawn(board) == [(0, 0, (0, 0, 20, 20), (10, 0), (20, 20), 0)]


def test_a_run_showing_only_the_box_beside_the_image_shows_nothing():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,c=4,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}{ZERO}")
    assert _drawn(board) == []


def test_a_virtual_placement_without_a_size_takes_the_images_cells():
    board, _ = _board()
    _image(board, width=25, height=30)  # 3 x 2 cells: fit to their width, 36 pixels high, from 2 down
    _feed(board, g("a=p,U=1,i=42,q=2"), f"\x1b[38;5;42m{P}{ONE}{P}{P}")
    [(_, _, source, offset, size, _)] = _drawn(board)
    assert (source, offset, size) == ((0, 15, 25, 15), (0, 0), (30, 18))


def test_placeholders_go_under_the_text_and_say_who_they_are():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,p=5,c=2,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}")
    page = board.blitter.current_page
    [[band], *_] = board.display.bands([page.line(y) for y in range(page.height)])
    assert band.placement.z == -1 and band.placement.name == (42, 5)


def test_the_underline_colour_picks_the_virtual_placement():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,p=1,c=1,r=1,q=2"), g("a=p,U=1,i=42,p=2,c=2,r=2,q=2"))
    _feed(board, f"\x1b[38;5;42;58;5;2m{P}{ZERO}{ZERO}")
    assert _drawn(board) == [(0, 0, (0, 0, 10, 20), (0, 0), (10, 20), 0)]  # a quarter: the 2 x 2 one


def test_placeholders_of_an_image_without_a_virtual_placement_show_nothing():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=7,c=2,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}{ZERO}")
    assert _drawn(board) == []


def test_placeholders_move_with_the_text():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,c=2,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}{P}\x1b[39m\r\x1b[3@")
    assert [column for _, column, *_ in _drawn(board)] == [3]


def test_placeholders_scrolled_into_history_still_show_their_image():
    board, _ = _board(height=2)
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    _image(board)
    _feed(board, g("a=p,U=1,i=42,c=2,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}{P}\x1b[39m\n\n")
    [scrolled] = recorder.of(RowsScrolledOff)
    [[band]] = board.display.bands(scrolled.lines)
    assert band.placement.source == (0, 0, 20, 20)


def test_a_virtual_placement_with_the_same_ids_replaces_the_one_there():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,p=1,c=1,r=1,q=2"), g("a=p,U=1,i=42,p=1,c=2,r=2,q=2"))
    _feed(board, f"\x1b[38;5;42m{P}{ZERO}{ZERO}")
    assert board.kitty_graphics.virtual[42][0].columns == 2 and len(board.kitty_graphics.virtual[42]) == 1


def test_a_virtual_placement_cannot_be_relative():
    board, wire = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,P=42"))
    assert wire.data == [f"\x1b_Gi=42;EINVAL:Put command creating a virtual placement cannot refer to a parent{ST}"]


@pytest.mark.parametrize(
    ("deletion", "kept"), [("d=a", True), ("d=z", True), ("d=i,i=42", False), ("d=r,x=40,y=50", False)]
)
def test_only_ids_delete_a_virtual_placement(deletion, kept):
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,c=2,r=2,q=2"), f"\x1b[38;5;42m{P}{ZERO}", g(f"a=d,{deletion}"))
    assert bool(_drawn(board)) == kept


def test_an_image_with_only_a_virtual_placement_is_shown_for_the_quota():
    board, _ = _board()
    _image(board)
    _feed(board, g("a=p,U=1,i=42,q=2"))
    assert board.kitty_graphics._shown(42)


def test_combining_characters_join_a_placeholder_on_kitty_though_it_knows_no_mode_2027():
    board, wire = _board()
    _feed(board, f"{P}{ZERO}{ONE}é\x1b[?2027$p")
    page = board.blitter.current_page
    assert [char for _, char in page.grid[0][:3]] == [P + ZERO + ONE, "é", " "]
    assert wire.data == ["\x1b[?2027;0$y"]


def test_bittty_shows_placeholders_once_it_clusters():
    board, _ = _board(model=BITTTY)
    _image(board)
    _feed(board, "\x1b[?2027h", g("a=p,U=1,i=42,c=2,r=2,q=2"), f"\x1b[38;5;42m{P}{ONE}{P}")
    assert _drawn(board) == [(0, 0, (0, 20, 20, 20), (0, 0), (20, 20), 0)]


# --- relative placements --- #


def _parent(board, at="\x1b[3;5H"):
    """Image 1 placed as placement 1 at row 3, column 5 (2 x 1 cells), and image 2 kept."""
    _feed(board, at, g("a=T,f=32,s=20,v=20,i=1,p=1,q=2", _red(20, 20)))
    _image(board, image_id=2, width=10, height=20)


def _relatives(board):
    """(top row, column) of each placement of image 2 drawn that is not one of the page's own."""
    page = board.blitter.current_page
    own = set(page.placements())
    bands = board.display.bands([page.line(y) for y in range(page.height)])
    return sorted(
        {
            (y - band.row, band.placement.column)
            for y, row in enumerate(bands)
            for band in row
            if band.placement not in own and band.placement.name.image == 2
        }
    )


def test_a_relative_placement_is_drawn_offset_from_its_parent_and_the_cursor_stays():
    board, wire = _board()
    _parent(board)
    _feed(board, "\x1b[H", g("a=p,i=2,p=7,P=1,Q=1,H=3,V=-1"))
    assert _relatives(board) == [(1, 7)] and (board.cursor.x, board.cursor.y) == (0, 0)
    assert wire.data == [f"\x1b_Gi=2,p=7;OK{ST}"]


def test_a_relative_placement_follows_its_parent_when_it_moves():
    board, _ = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,H=1,q=2"), "\x1b[5;2H", g("a=p,i=1,p=1,q=2"))
    assert _relatives(board) == [(4, 2)]


def test_a_relative_placement_scrolls_with_its_parent():
    board, _ = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,V=1,q=2"), "\x1b[6;1H\n\n")
    assert _relatives(board) == [(1, 4)]


def test_deleting_the_parent_deletes_its_relatives_and_their_images_with_no_other_placements():
    board, _ = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,q=2"), g("a=d,d=i,i=1"))
    assert _relatives(board) == [] and board.kitty_graphics.relatives == [] and 2 not in board.kitty_graphics.images


def test_deleting_by_place_finds_relative_placements_where_they_are_drawn():
    board, _ = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,H=5,q=2"), g("a=d,d=p,x=10,y=3"))
    assert _relatives(board) == [] and board.blitter.current_page.placements() != {}


def test_a_relative_placement_left_of_the_screen_is_not_drawn():
    board, _ = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,H=-9,q=2"))
    assert _relatives(board) == []


def test_a_placement_relative_to_a_virtual_one_is_where_its_placeholders_start():
    board, _ = _board()
    _image(board)
    _image(board, image_id=2, width=10, height=20)
    _feed(board, g("a=p,U=1,i=42,p=1,c=2,r=2,q=2"), g("a=p,i=2,p=7,P=42,Q=1,H=1,V=1,q=2"))
    _feed(board, "\x1b[2;6H", f"\x1b[38;5;42;58;5;1m{P}{ZERO}{P}\r\n\x1b[4C{P}{ONE}{P}")
    assert _relatives(board) == [(2, 5)]


def test_chains_of_relative_placements_add_up():
    board, _ = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,H=1,q=2"), g("a=p,i=2,p=8,P=2,Q=7,H=1,V=1,q=2"))
    assert _relatives(board) == [(2, 5), (3, 6)]


@pytest.mark.parametrize(
    ("command", "error"),
    [
        ("a=p,i=2,P=9", "ENOPARENT:Put command refers to a parent image with id: 9 that does not exist"),
        ("a=p,i=2,P=2", "ENOPARENT:Put command refers to a parent image with id: 2 that has no placements"),
        (
            "a=p,i=2,P=1,Q=3",
            "ENOPARENT:Put command refers to a parent image placement with id: 1 and placement id: 3 that does not exist",
        ),
        ("a=p,i=1,p=1,P=1,Q=1", "EINVAL:Put command refers to itself as its own parent"),
    ],
)
def test_a_parent_must_be_there_and_not_itself(command, error):
    board, wire = _board()
    _parent(board)
    _feed(board, g(command))
    assert wire.data[-1].endswith(f";{error}{ST}")


def test_a_parent_relative_to_its_own_relative_is_a_cycle():
    board, wire = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=7,P=1,Q=1,q=2"), g("a=p,i=1,p=1,P=2,Q=7"))
    assert wire.data[-1] == f"\x1b_Gi=1,p=1;ECYCLE:This parent reference creates a cycle{ST}"


def test_eight_parents_are_allowed_and_nine_too_deep():
    board, wire = _board()
    _parent(board)
    _feed(board, g("a=p,i=2,p=2,P=1,Q=1,q=2"))
    for placement in range(3, 10):  # placements 2 to 9: each relative to the one before
        _feed(board, g(f"a=p,i=2,p={placement},P=2,Q={placement - 1},q=1"))
    assert wire.data == []
    _feed(board, g("a=p,i=2,p=10,P=2,Q=9"))
    assert wire.data == [f"\x1b_Gi=2,p=10;ETOODEEP:Too many levels of parent references{ST}"]
