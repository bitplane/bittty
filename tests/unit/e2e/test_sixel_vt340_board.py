"""Sixel images on a VT340 board, 80 x 24 cells of the VT340's 10 x 20 pixels."""

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.model import VT340, XTERM
from bittty.present import RowsScrolledOff
from bittty.graphics.sixel import VT340_REGISTERS, eight_bit
from tests.unit.helpers import Recorder

ST = "\x1b\\"

# hackerb9 (vt340test, glitches.md): on a real VT340 the cursor ends a row above an image's last
# row at these heights, as the top of the last band is in the row above.
CURSOR_ROW_HIGH = {
    *(21, 22, 23, 24, 41, 42, 81, 82, 83, 84),
    *(101, 102, 141, 142, 143, 144, 161, 162),
    *(201, 202, 203, 204, 221, 222, 261, 262, 263, 264, 281, 282),
    *(321, 322, 323, 324, 341, 342, 381, 382, 383, 384),
    *(401, 402, 441, 442, 443, 444, 461, 462),
}


def six(body, params=""):
    return f"\x1bP{params}q{body}{ST}"


def _board():
    board = Board(width=80, height=24, model=VT340)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _placements(board):
    page = board.blitter.current_page
    return [(y, band.placement, band.row) for y, row in enumerate(page.bands) for band in row]


def _report(board, wire):
    board.feed_host_data(b"\x1b[6n")
    return wire.data[-1]


def _tall(height):
    """A 1:1 image one pixel wide and `height` tall: whole bands, and the last as far as it goes."""
    bands, rest = divmod(height, 6)
    return "-".join(["~"] * bands + ([chr(0x3F + (1 << rest) - 1)] if rest else []))


def test_a_vt340_says_what_it_is():
    board, wire = _board()
    board.feed_host_data(b"\x1b[c\x1b[>c")
    assert wire.data == ["\x1b[?63;1;2;4;6;7;8;9;15;16c", "\x1b[>19;10;0c"]


def test_the_image_is_placed_at_the_cursor_on_its_own_cells():
    board, wire = _board()
    board.set_caps(TerminalCaps(cell_px=(6, 13)))  # the chrome's font does not change the VT340's pixels
    board.feed_host_data(("\x1b[5;5H" + six("~", "0;1")).encode())
    [(y, placement, _)] = _placements(board)
    assert (y, placement.column, placement.cell) == (4, 4, (10, 20))
    assert (placement.image.width, placement.image.height) == (1, 12)  # 2:1
    assert _report(board, wire) == "\x1b[5;5R"


def test_the_cursor_ends_where_the_last_band_starts():
    board, wire = _board()
    high = set()
    for height in range(1, 481):
        board.feed_host_data(("\x1b[2J\x1b[1;1H" + six(_tall(height), "9;1")).encode())
        row = int(_report(board, wire)[2:].split(";")[0]) - 1
        if row < (height - 1) // 20:
            high.add(height)
    assert high == CURSOR_ROW_HIGH


def test_a_band_that_does_not_fit_scrolls_a_line_too_many():
    """j4james: two 5:1 bands from the second-last row need one more row, and get two."""
    board, wire = _board()
    board.feed_host_data(b"\x1b[1;1Htop\x1b[23;5H" + six("~-~", "2;1").encode())
    assert "top" not in board.capture_text()  # two lines went up and away
    assert [y for y, _, _ in _placements(board)] == [20, 21, 22]
    assert _report(board, wire) == "\x1b[22;5R"


def test_an_opaque_image_fills_the_screen_to_the_margins():
    board, _ = _board()
    board.feed_host_data(("\x1b[5;5H" + six("~")).encode())
    [(_, placement, _), *_] = _placements(board)
    assert (placement.image.width, placement.image.height) == (760, 400)


@pytest.mark.parametrize("ending", ["\x18", "\x1b[m"])
def test_a_cancelled_image_ends_as_if_finished(ending):
    """j4james (Windows Terminal's state machine): CAN, SUB or ESC end a DCS's data as ST does."""
    board, wire = _board()
    board.feed_host_data(("\x1b[5;5H\x1bP9;1q" + _tall(30) + ending).encode())
    [(_, placement, _), *_] = _placements(board)
    assert (placement.image.width, placement.image.height) == (1, 30)
    assert _report(board, wire) == "\x1b[6;5R"


def test_sixel_display_mode_draws_at_the_top_left_and_never_scrolls():
    board, wire = _board()
    board.feed_host_data(b"\x1b[1;1Htop\x1b[?80h\x1b[5;5H" + six("-".join(["~"] * 50), "0;1").encode())
    assert board.capture_text().splitlines()[0] == "top"
    assert _placements(board)[0][:1] == (0,) and _placements(board)[0][1].column == 0
    assert _report(board, wire) == "\x1b[5;5R"


def test_nothing_is_drawn_from_below_the_bottom_margin():
    board, wire = _board()
    board.feed_host_data(("\x1b[3;8r\x1b[10;1H" + six("#1;2;100;0;0~", "0;1")).encode())
    assert _placements(board) == [] and _report(board, wire) == "\x1b[10;1R"
    assert board.graphics.registers[1] == (20, 20, 79)  # and nothing else is done either


def test_what_scrolls_past_the_top_margin_is_cut_from_the_image():
    board, _ = _board()
    board.feed_host_data(b"\x1b[2;1Habove\x1b[3;8r\x1b[4;1H" + six("-".join(["~"] * 40), "9;1").encode())
    assert board.capture_text().splitlines()[1] == "above"
    assert {y for y, _, _ in _placements(board)} <= set(range(2, 8))


def test_the_colour_map_is_the_terminals_until_a_reset():
    board, _ = _board()
    board.feed_host_data((six("#7;2;100;0;0~", "0;1") + six("#1~", "0;1")).encode())
    assert _placements(board)[-1][1].image.rgba[:4] == bytes((255, 0, 0, 255))  # entry 1, as the first left it
    board.feed_host_data(("\x1bc" + six("#1~", "0;1")).encode())
    assert _placements(board)[-1][1].image.rgba[:4] == bytes((51, 51, 202, 255))


def test_a_new_colour_repaints_the_images_already_drawn():
    board, _ = _board()
    board.feed_host_data((six("#5;2;100;0;0~", "0;1") + "\x1b[1;5H").encode())
    first = _placements(board)[0][1]
    assert first.image.rgba[:4] == bytes((255, 0, 0, 255))
    generation = board.blitter.current_page.observe()
    board.feed_host_data(six("#3;2;0;0;100", "0;1").encode())  # entry 1 again, as each image starts afresh
    [(y, repainted, _)] = _placements(board)
    assert y == 0 and repainted.column == first.column and repainted.image.rgba[:4] == bytes((0, 0, 255, 255))
    assert board.blitter.current_page.dirty_rows(generation) == [0]


def test_an_image_in_history_has_left_the_bitmap_and_keeps_its_colours():
    board, _ = _board()
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    board.feed_host_data((six("#5;2;100;0;0~", "0;1") + "\x1b[24;1H\n" + six("#3;2;0;0;100", "0;1")).encode())
    [[band]] = [line.bands for event in recorder.of(RowsScrolledOff) for line in event.lines]
    assert band.placement.image.rgba[:4] == bytes((255, 0, 0, 255))


def test_text_is_in_the_colour_maps_entries():
    """hackerb9: text is entry 7 on entry 0, bold text is 15, and the cursor is drawn in 7."""
    board, _ = _board()
    palette = board.palette
    assert (palette.foreground, palette.background, palette.cursor) == ((117, 117, 117), (0, 0, 0), (117, 117, 117))
    assert (palette.colour("bold"), palette.enabled["bold"]) == ((202, 202, 202), True)
    assert palette.colors[:16] == eight_bit(VT340_REGISTERS)


def test_blinking_text_shows_each_entrys_partner():
    """hackerb9: blink flips each entry's low three bits, so text 7 on 0 blinks to 0 on 7, bold 15
    on 0 to 8 on 7, and reversed bold 0 on 15 to 7 on 8."""
    board, _ = _board()

    def blinked():
        return tuple(board.palette.colour(role, partnered=True) for role in ("foreground", "background", "bold"))

    assert blinked() == ((0, 0, 0), (117, 117, 117), (66, 66, 66))
    board.feed_host_data(six("".join(f"#{n};2;{n * 5};0;0" for n in range(16)), "0;1").encode())
    assert blinked() == ((191, 0, 0), (76, 0, 0), (89, 0, 0))


def test_the_cursor_shows_each_pixels_partner():
    """hackerb9 (colormap/cursorblink.sh): the cursor over an image flashes each pixel's entry to
    its partner, so red, entry 1 here, shows as entry 6's yellow."""
    board, _ = _board()
    board.feed_host_data(six("#5;2;100;0;0~", "0;1").encode())
    [(_, placement, _)] = _placements(board)
    under_cursor = placement.image.repaint(board.palette.table(partnered=True))
    assert under_cursor.rgba[:4] == bytes((202, 202, 51, 255))
    assert board.palette.table()[1] == board.palette.table(partnered=True)[6] == (255, 0, 0)


def test_an_xterm_has_no_partners():
    palette = Board(width=80, height=24, model=XTERM).palette
    assert palette.partners is None
    assert palette.table(partnered=True) == palette.table()
    assert palette.colour("foreground", partnered=True) == palette.foreground


def test_an_image_that_takes_the_texts_entries_recolours_the_text():
    board, _ = _board()
    generation = board.palette.generation
    board.feed_host_data(six("".join(f"#{n};2;{n * 5};0;0" for n in range(16)), "0;1").encode())
    palette = board.palette
    assert palette.generation > generation
    assert (palette.foreground, palette.background, palette.cursor) == ((76, 0, 0), (191, 0, 0), (76, 0, 0))
    assert palette.colour("bold") == (179, 0, 0)
    board.feed_host_data(b"\x1bc")
    assert (palette.foreground, palette.background) == ((117, 117, 117), (0, 0, 0))


@pytest.mark.parametrize(("mode", "status"), [(80, 2), (1070, 0), (8452, 0)])
def test_a_vt340_has_decsdm_and_none_of_xterms_sixel_modes(mode, status):
    board, wire = _board()
    board.feed_host_data(f"\x1b[?{mode}$p".encode())
    assert wire.data == [f"\x1b[?{mode};{status}$y"]


def test_a_vt340_has_no_xtsmgraphics():
    board, wire = _board()
    board.feed_host_data(b"\x1b[?1;1;0S")
    assert wire.data == []


def test_the_image_shows_band_by_band_scrolling_as_it_arrives():
    board, _ = _board()
    board.feed_host_data(("\x1b[24;1H\x1bP9;1q" + _tall(30) + "-").encode())
    arriving = [(y - row, placement.image.height) for y, placement, row in _placements(board)][:1]
    board.feed_host_data((_tall(30) + ST).encode())
    finished = [(y - row, placement.image.height) for y, placement, row in _placements(board)][:1]
    assert arriving == [(22, 36)] and finished == [(21, 60)]  # scrolled as it went: a row, then another


def test_a_colour_set_as_the_image_arrives_leaves_one_image():
    board, _ = _board()
    for piece in ("\x1bPq#1~~~~-", "~~~~-", "#2;2;100;0;0~~~~", ST):
        board.feed_host_data(piece.encode())
    assert len(board.blitter.current_page.placements()) == 1
