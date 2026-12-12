"""kitty's text sizing protocol (OSC 66): text in a block of cells, drawn at another size than
theirs. Video keeps it as sized text on the rows' bands, over cells showing what a plain grid
would; writes, erases, edits and scrolls treat its block as one character, as kitty's spec says."""

import pytest

from bittty import Board, MemoryConnection
from bittty.graphics.image import SizedText
from bittty.model import BITTTY, KITTY, XTERM
from bittty.present import RowsScrolledOff
from bittty.style import Style
from bittty.terminals.raster import HALF_BLOCKS, composite
from tests.unit.helpers import Recorder

ST = "\x1b\\"


def _board(model=BITTTY, width=10, height=4):
    board = Board(width=width, height=height, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    return board, wire, recorder


def _feed(board, *parts):
    board.feed_host_data("".join(parts).encode())


def sized(metadata, text):
    return f"\x1b]66;{metadata};{text}{ST}"


def _rows(board):
    page = board.blitter.current_page
    return [page.get_line_text(y) for y in range(page.height)]


def _sized(board):
    """(row, column, text, which row of it) for each band of sized text."""
    page = board.blitter.current_page
    return [
        (y, band.placement.column, band.placement.text, band.row)
        for y, bands in enumerate(page.bands)
        for band in bands
        if isinstance(band.placement, SizedText)
    ]


def _cursor(board):
    return board.cursor.x, board.cursor.y


def test_a_double_size_character_takes_a_block_two_cells_square():
    board, _, _ = _board()
    _feed(board, "ab", sized("s=2", "X"), "cd")
    assert _rows(board)[:2] == ["abX cd    ", "          "]
    assert _sized(board) == [(0, 2, "X", 0), (1, 2, "X", 1)]
    assert _cursor(board) == (6, 0)


def test_what_the_block_holds():
    board, _, _ = _board()
    _feed(board, sized("s=3:w=2:n=1:d=2:v=2:h=1", "ab"))
    (band, *_) = board.blitter.current_page.bands[0]
    assert band.placement == SizedText("ab", 0, 2, 3, (1, 2), "centre", "right")
    assert (band.placement.columns, band.placement.rows) == (6, 3)


def test_its_cells_are_in_the_texts_style():
    board, _, _ = _board()
    _feed(board, "\x1b[31m", sized("s=2", "X"))
    page = board.blitter.current_page
    red = page.grid[0][0][0]
    assert red.fg is not None
    assert [page.grid[y][x] for y in (0, 1) for x in (0, 1)] == [(red, "X"), (red, " "), (red, " "), (red, " ")]


def test_with_no_width_each_cluster_takes_a_block_its_own_width():
    board, _, _ = _board()
    _feed(board, sized("s=2", "a猫é"))
    assert [(column, text) for y, column, text, row in _sized(board) if y == 0] == [(0, "a"), (2, "猫"), (6, "é")]
    assert _cursor(board) == (8, 0)


def test_a_width_puts_all_the_text_in_one_block():
    """The cells show what fits of it at the cells' size."""
    board, _, _ = _board()
    _feed(board, sized("w=1:n=1:d=2", "ab"), sized("w=1", "猫"), "|")
    assert _sized(board) == [(0, 0, "ab", 0), (0, 1, "猫", 0)]
    assert _rows(board)[0] == "a |       "


def test_the_cursor_moves_as_kittys_detection_expects():
    """kitty's spec: CPR, a space w=2, CPR, a space s=2, CPR: 2 columns, then 2 more."""
    board, wire, _ = _board()
    _feed(board, "\r\x1b[6n", sized("w=2", " "), "\x1b[6n", sized("s=2", " "), "\x1b[6n")
    assert wire.data == ["\x1b[1;1R", "\x1b[1;3R", "\x1b[1;5R"]


@pytest.mark.parametrize(
    "command",
    [
        "66;z=1;X",  # a key kitty does not know
        "66;s;X",  # no value
        "66;s=two;X",  # not a number
        "66;s=-1;X",
        "66;X",  # no metadata
        "66;s=2;",  # nothing to draw
        "66;s=2;\x7f",
    ],
)
def test_malformed_commands_draw_nothing(command):
    board, _, _ = _board()
    _feed(board, f"\x1b]{command}{ST}")
    assert _sized(board) == [] and _cursor(board) == (0, 0)


def test_values_past_kittys_limits_are_taken_down_to_them():
    board, _, _ = _board(width=60, height=8)
    _feed(board, sized("s=9:w=9:n=15:d=99:v=7", "X"))
    (band, *_) = board.blitter.current_page.bands[0]
    assert band.placement == SizedText("X", 0, 7, 7, None, "centre")  # n=15, d=15: no fraction
    assert (band.placement.columns, band.placement.rows) == (49, 7)


def test_control_characters_are_dropped():
    board, _, _ = _board()
    _feed(board, sized("w=2", "a\x9bb"))
    assert _sized(board) == [(0, 0, "ab", 0)]


def test_other_models_do_not_size_text():
    board, _, _ = _board(XTERM)
    _feed(board, sized("s=2", "X"))
    assert _sized(board) == [] and _rows(board)[0] == " " * 10


def test_kittys_model_sizes_text():
    board, _, _ = _board(KITTY)
    _feed(board, sized("s=2", "X"))
    assert _sized(board) == [(0, 0, "X", 0), (1, 0, "X", 1)]


def test_text_that_does_not_fit_on_the_line_wraps():
    board, _, _ = _board()
    _feed(board, "abcdefghi", sized("s=2", "X"))
    assert _sized(board) == [(1, 0, "X", 0), (2, 0, "X", 1)]
    assert board.blitter.current_page.wrapped_lines[0]


def test_without_autowrap_it_goes_against_the_margin():
    board, _, _ = _board()
    _feed(board, "\x1b[?7l", "abcdefghi", sized("s=2", "X"))
    assert _sized(board) == [(0, 8, "X", 0), (1, 8, "X", 1)]
    assert _rows(board)[0] == "abcdefghX "


def test_with_too_few_rows_below_the_screen_scrolls_up():
    board, _, recorder = _board()
    _feed(board, "top\r\n\r\n\r\n", sized("s=3", "X"))
    assert _sized(board) == [(1, 0, "X", 0), (2, 0, "X", 1), (3, 0, "X", 2)]
    assert _cursor(board) == (3, 1)
    assert [line.cells[0][1] for event in recorder.of(RowsScrolledOff) for line in event.lines] == ["t", " "]


def test_below_the_scroll_region_the_cursor_moves_up_instead():
    board, _, _ = _board()
    _feed(board, "\x1b[1;2r", "\x1b[4;1H", sized("s=2", "X"))
    assert _sized(board) == [(2, 0, "X", 0), (3, 0, "X", 1)]


@pytest.mark.parametrize("metadata", ["s=2:w=6", "s=5"])
def test_text_too_big_for_the_screen_or_region_is_dropped(metadata):
    board, _, _ = _board()
    _feed(board, sized(metadata, "X"))
    assert _sized(board) == [] and _cursor(board) == (0, 0)


def test_insert_mode_inserts_its_block_on_each_row():
    board, _, _ = _board()
    _feed(board, "abc\r\ndef\x1b[H\x1b[4h", sized("s=2", "X"))
    assert _rows(board)[:2] == ["X abc     ", "  def     "]


def test_writing_over_its_top_left_takes_all_of_it():
    board, _, _ = _board()
    _feed(board, sized("s=2", "X"), "\x1b[H", "a")
    assert _sized(board) == []
    assert _rows(board)[:2] == ["a         ", "          "]


def test_writing_over_the_rest_of_its_top_row_blanks_it():
    board, _, _ = _board()
    _feed(board, sized("s=2:w=2", "XY"), "\x1b[1;3H", "a")
    assert _sized(board) == []
    assert _rows(board)[:2] == ["  a       ", "          "]


def test_text_goes_past_its_lower_rows():
    """kitty: so text wraps under a tall heading without tearing it."""
    board, _, _ = _board()
    _feed(board, "ab", sized("s=2", "X"), "\r\n", "1234567")
    assert _rows(board)[:2] == ["abX       ", "12  34567 "]
    assert _sized(board) == [(0, 2, "X", 0), (1, 2, "X", 1)]


def test_a_wide_character_goes_past_them_too():
    board, _, _ = _board()
    _feed(board, "\x1b[2C", sized("s=2", "X"), "\r\n", "1", "猫")
    assert _rows(board)[1] == "1   猫    "


def test_text_with_no_room_past_them_goes_to_the_next_line():
    board, _, _ = _board(width=6)
    _feed(board, "\x1b[5G", sized("s=2", "X"), "\r\n", "\x1b[5G", "ab")
    assert _rows(board)[1:3] == ["      ", "ab    "]


@pytest.mark.parametrize(
    "erase",
    [
        "\x1b[2;1H\x1b[K",  # EL on its lower row
        "\x1b[2;2H\x1b[X",  # ECH on one of its cells
        "\x1b[2;1H\x1b[J",  # ED below
        "\x1b[1;2H\x1b[1K",  # EL to the cursor
    ],
)
def test_erasing_any_of_it_takes_all_of_it(erase):
    board, _, _ = _board()
    _feed(board, sized("s=2", "X"), erase)
    assert _sized(board) == []
    assert _rows(board)[:2] == [" " * 10, " " * 10]


def test_inserting_characters_moves_one_row_text_with_its_cells():
    board, _, _ = _board()
    _feed(board, "a", sized("w=2:n=1:d=2", "bc"), "d\x1b[H\x1b[2@")
    assert _sized(board) == [(0, 3, "bc", 0)]
    assert _rows(board)[0] == "  abcd    "


def test_deleting_characters_moves_it_back():
    board, _, _ = _board()
    _feed(board, "ab", sized("w=2:n=1:d=2", "cd"), "\x1b[H\x1b[2P")
    assert _sized(board) == [(0, 0, "cd", 0)]


@pytest.mark.parametrize(
    "edit",
    [
        "\x1b[1;3H\x1b[@",  # ICH inside it
        "\x1b[1;3H\x1b[P",  # DCH inside it
        "\x1b[1;1H\x1b[8@",  # ICH pushing it off the end
    ],
)
def test_editing_that_splits_it_takes_it_away(edit):
    board, _, _ = _board()
    _feed(board, "a", sized("w=3:n=1:d=2", "bcd"), edit)
    assert _sized(board) == []
    assert "bcd" not in "".join(_rows(board))


def test_editing_characters_on_a_tall_ones_rows_takes_it_away():
    board, _, _ = _board()
    _feed(board, "\x1b[3C", sized("s=2", "X"), "\x1b[2;1H\x1b[@")
    assert _sized(board) == []


def test_inserting_lines_above_it_moves_it():
    board, _, _ = _board()
    _feed(board, sized("s=2", "X"), "\x1b[H\x1b[L")
    assert _sized(board) == [(1, 0, "X", 0), (2, 0, "X", 1)]


@pytest.mark.parametrize(
    "edit",
    [
        "\x1b[3;1H\x1b[L",  # IL between its rows
        "\x1b[3;1H\x1b[M",  # DL of its lower row
        "\x1b[2;1H\x1b[M",  # DL of its top row
        "\x1b[3;4r\x1b[4;1H\x1bD",  # a region holding its lower row scrolls
        "\x1b[1;3r\x1b[1;1H\x1bM",  # one holding all of it scrolls down, pushing its lower row out
    ],
)
def test_moving_lines_that_would_tear_it_takes_it_away(edit):
    board, _, _ = _board()
    _feed(board, "\x1b[2;1H", sized("s=2", "X"), edit)
    assert _sized(board) == []
    assert "X" not in "".join(_rows(board))


def test_deleting_its_top_line_at_the_top_of_the_screen_takes_it_away():
    """Unlike scrolling it off, which leaves the rest (kitty)."""
    board, _, _ = _board()
    _feed(board, sized("s=2", "X"), "\x1b[H\x1b[M")
    assert _sized(board) == []


def test_it_scrolls_off_the_top_a_row_at_a_time():
    board, _, recorder = _board()
    _feed(board, sized("s=2", "X"), "\x1b[4;1H\n")
    assert _sized(board) == [(0, 0, "X", 1)]
    (line,) = recorder.of(RowsScrolledOff)[0].lines
    assert [(band.placement.text, band.row) for band in line.bands] == [("X", 0)]


def test_lines_pushed_off_the_bottom_of_the_screen_leave_the_rest():
    board, _, _ = _board()
    _feed(board, "\x1b[3;1H", sized("s=2", "X"), "\x1b[H\x1b[L")
    assert _sized(board) == [(3, 0, "X", 0)]


def test_a_narrower_page_takes_away_what_it_cuts():
    board, _, _ = _board()
    _feed(board, sized("s=2", "X"), "\x1b[1;8H", sized("s=2", "Y"))
    board.resize(8, 4)
    assert [text for _, _, text, _ in _sized(board)] == ["X", "X"]
    assert "Y" not in "".join(_rows(board))


def test_reflowing_keeps_its_rows():
    board, _, _ = _board(KITTY)
    _feed(board, sized("s=2", "X"), "\x1b[3;1Habcdefghij")
    board.resize(5, 6)
    assert [(text, row) for _, _, text, row in _sized(board)] == [("X", 0), ("X", 1)]


def test_a_chrome_with_no_sized_text_shows_the_cells():
    board, _, _ = _board()
    _feed(board, sized("s=2", "X"))
    page = board.blitter.current_page
    assert composite(page.grid[0], page.bands[0], HALF_BLOCKS)[:2] == [(Style(), "X"), (Style(), " ")]


def test_kitty_graphics_leaves_sized_text_alone():
    board, _, _ = _board(KITTY)
    _feed(board, sized("s=2", "X"), "\x1b_Ga=d\x1b\\")
    assert _sized(board) == [(0, 0, "X", 0), (1, 0, "X", 1)]


def test_text_goes_past_its_lower_rows_with_grapheme_clustering_on():
    board, _, _ = _board()
    _feed(board, "\x1b[?2027h", "ab", sized("s=2", "X"), "\r\n", "12345", "猫")
    assert _rows(board)[1] == "12  345猫 "


def test_text_too_wide_for_the_margins_is_dropped():
    board, _, _ = _board()
    _feed(board, "\x1b[?69h\x1b[2;4s", sized("w=4", "abcd"))
    assert _sized(board) == []


# --- drawing part of a character --- #


def _parts(board):
    """(top row, column, part) of each piece of sized text."""
    page = board.blitter.current_page
    found = {
        id(band.placement): (y - band.row, band.placement.column, band.placement.part)
        for y, bands in enumerate(page.bands)
        for band in bands
        if isinstance(band.placement, SizedText)
    }
    return sorted(found.values())


def test_a_part_draws_only_its_cells_at_the_cursor_which_moves_past_its_columns():
    """The spec's bottom row of a double sized A."""
    board, _, _ = _board()
    _feed(board, "\x1b[2;3H", sized("s=2:w=1:y=1:r=1", "A"))
    assert _parts(board) == [(1, 2, (0, 1, 2, 1))] and _cursor(board) == (4, 1)
    assert _rows(board)[1] == "          "  # the plain grid shows the top row's text, and this is not it


def test_the_top_row_of_a_part_shows_the_text():
    board, _, _ = _board()
    _feed(board, sized("s=2:w=1:r=1", "A"))
    assert _parts(board) == [(0, 0, (0, 0, 2, 1))] and _rows(board)[0] == "A         "


def test_half_a_wide_character_shows_a_blank():
    """The spec's left cell of a wide character."""
    board, _, _ = _board()
    _feed(board, sized("w=2:c=1", "猫"), "x")
    assert _parts(board) == [(0, 0, (0, 0, 1, 1))] and _rows(board)[0] == " x        "


@pytest.mark.parametrize("metadata", ["s=2:y=1", "s=2:w=1:x=1:c=2", "s=2:w=1:y=2", "s=2:w=1:r=3"])
def test_a_part_without_a_width_or_outside_the_block_is_ignored(metadata):
    board, _, _ = _board()
    _feed(board, sized(metadata, "A"))
    assert _sized(board) == [] and _cursor(board) == (0, 0)


def test_a_part_that_is_the_whole_block_is_the_character():
    board, _, _ = _board()
    _feed(board, sized("s=2:w=1:x=0:c=2", "A"))
    assert _parts(board) == [(0, 0, None)]


def test_parts_next_to_each_other_as_in_the_block_make_the_character():
    board, _, _ = _board()
    _feed(board, sized("s=2:w=1:y=0:r=1", "A"), "\r\n", sized("s=2:w=1:y=1:r=1", "A"))
    assert _parts(board) == [(0, 0, None)]


def test_parts_join_while_they_make_a_rectangle():
    board, _, _ = _board(width=12)
    _feed(board, sized("s=2:w=2:x=0:y=0:c=1:r=1", "A"), sized("s=2:w=2:x=1:y=0:c=1:r=1", "A"))
    assert _parts(board) == [(0, 0, (0, 0, 2, 1))]
    _feed(board, "\r\n", sized("s=2:w=2:x=0:y=1:c=2:r=1", "A"))
    assert _parts(board) == [(0, 0, (0, 0, 2, 2))]


def test_parts_of_other_characters_or_out_of_place_stay_apart():
    board, _, _ = _board()
    _feed(board, sized("s=2:w=1:y=0:r=1", "A"), "\r\n", sized("s=2:w=1:y=1:r=1", "B"))
    _feed(board, "\x1b[1;5H", sized("s=2:w=1:y=0:r=1", "C"), "\x1b[2;6H", sized("s=2:w=1:y=1:r=1", "C"))
    assert len(_parts(board)) == 4


def test_a_part_drawn_again_over_itself_leaves_the_rest_of_the_character():
    board, _, _ = _board()
    _feed(board, sized("s=2", "A"), "\r", sized("s=2:w=1:y=0:r=1", "A"))
    assert _parts(board) == [(0, 0, None)] and _rows(board)[0] == "A         "


def test_a_part_drawn_over_another_character_erases_all_of_it():
    board, _, _ = _board()
    _feed(board, sized("s=2", "A"), "\r", sized("s=2:w=1:y=0:r=1", "B"))
    assert _parts(board) == [(0, 0, (0, 0, 2, 1))] and _rows(board)[:2] == ["B         ", "          "]


def test_text_goes_past_a_lower_part_as_past_a_characters_lower_rows():
    board, _, _ = _board()
    _feed(board, sized("s=2:w=1:y=1:r=1", "A"), "\r", "xy")
    assert _rows(board)[0] == "  xy      "


def test_a_part_is_drawn_at_the_cursor_even_over_a_characters_lower_rows():
    board, _, _ = _board()
    _feed(board, sized("s=2", "A"), "\r\n", sized("s=2:w=1:y=0:r=1", "B"))
    assert _parts(board) == [(1, 0, (0, 0, 2, 1))] and _cursor(board) == (2, 1)
