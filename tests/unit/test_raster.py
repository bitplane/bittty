"""Images drawn in text: the rasterizer, and rows of text with images drawn over them."""

from bittty.graphics.image import Band, Image, Placement
from bittty.style import Color, Style
from bittty.terminals import StdioTerminal
from bittty.graphics.tek import SHORT_DASHED, Lettering, Vector
from bittty.terminals.raster import HALF_BLOCKS, SPACES, Tube, composite, rasterize
from bittty.video import CONTINUATION, Video, WideHead

RED, BLUE, CLEAR = (255, 0, 0, 255), (0, 0, 255, 255), (0, 0, 0, 0)
PLAIN = Style()


def _image(*rows):
    """An image from rows of RGBA pixels."""
    return Image(len(rows[0]), len(rows), b"".join(bytes(pixel) for row in rows for pixel in row))


def _rgb(pixel):
    return Color("rgb", pixel[:3])


def test_half_blocks_draw_the_top_pixel_in_front_of_the_bottom():
    placement = Placement(_image([RED], [BLUE]), 0, (1, 2))
    assert rasterize(placement, HALF_BLOCKS) == (((_rgb(RED), _rgb(BLUE), "▀"),),)


def test_a_cell_of_one_colour_is_a_space_on_it():
    placement = Placement(_image([RED], [RED]), 0, (1, 2))
    assert rasterize(placement, HALF_BLOCKS) == (((None, _rgb(RED), " "),),)


def test_a_pixel_takes_the_mean_of_the_image_pixels_it_covers():
    placement = Placement(_image([RED, BLUE]), 0, (2, 1))
    assert rasterize(placement, SPACES) == (((None, Color("rgb", (127, 0, 127)), " "),),)


def test_a_pixel_mostly_clear_is_transparent_and_shows_what_is_behind():
    placement = Placement(_image([RED], [CLEAR]), 0, (1, 2))
    assert rasterize(placement, HALF_BLOCKS) == (((_rgb(RED), None, "▀"),),)


def test_a_cell_wholly_clear_is_left_alone():
    placement = Placement(_image([CLEAR, RED], [CLEAR, RED]), 0, (1, 2))
    assert rasterize(placement, HALF_BLOCKS) == ((None, (None, _rgb(RED), " ")),)


def test_cells_the_image_only_partly_reaches_are_clear_beyond_it():
    placement = Placement(_image([RED], [RED], [BLUE]), 0, (1, 2))
    assert rasterize(placement, HALF_BLOCKS) == (((None, _rgb(RED), " "),), ((_rgb(BLUE), None, "▀"),))


def test_images_are_drawn_over_text_in_order():
    under = Placement(_image([RED, RED], [RED, RED]), 0, (1, 2))
    over = Placement(_image([BLUE], [BLUE]), 1, (1, 2))
    row = composite([(PLAIN, "a"), (PLAIN, "b"), (PLAIN, "c")], (Band(under, 0), Band(over, 0)), HALF_BLOCKS)
    assert row == [(Style(bg=_rgb(RED)), " "), (Style(bg=_rgb(BLUE)), " "), (PLAIN, "c")]


def test_clear_pixels_show_the_background_of_the_text_behind():
    behind = Style(bg=Color("indexed", 2), bold=True)
    placement = Placement(_image([RED], [CLEAR]), 0, (1, 2))
    row = composite([(behind, "a")], (Band(placement, 0),), HALF_BLOCKS)
    assert row == [(Style(fg=_rgb(RED), bg=Color("indexed", 2)), "▀")]


def test_an_image_over_half_a_wide_glyph_blanks_the_other_half():
    placement = Placement(_image([RED], [RED]), 1, (1, 2))
    wide = Style(bold=True)
    row = [(wide, WideHead("中")), (wide, CONTINUATION), (wide, WideHead("中")), (wide, CONTINUATION)]
    assert composite(row, (Band(placement, 0),), HALF_BLOCKS)[:2] == [(wide, " "), (Style(bg=_rgb(RED)), " ")]
    placement = Placement(_image([RED], [RED]), 2, (1, 2))
    assert composite(row, (Band(placement, 0),), HALF_BLOCKS)[2:] == [(Style(bg=_rgb(RED)), " "), (wide, " ")]


def test_an_image_is_cut_at_the_edge_of_the_row():
    placement = Placement(_image([RED, RED, RED], [RED, RED, RED]), 1, (1, 2))
    assert len(composite([(PLAIN, "a"), (PLAIN, "b")], (Band(placement, 0),), HALF_BLOCKS)) == 2


def test_the_terminal_paints_images_over_the_rows_they_are_on(capsys):
    display = StdioTerminal()
    display.render_screen()
    display.board.blitter.current_page.place(1, Placement(_image([RED], [BLUE]), 2, (1, 2)))
    capsys.readouterr()
    display.render_screen()
    assert "\033[2H  \033[38;2;255;0;0;48;2;0;0;255m▀\033[0m" in capsys.readouterr().out


def test_an_erased_cell_shows_the_text():
    """Text written over an image takes the cell back: the image leaves it alone."""
    placement = Placement(_image([RED, RED]), 0, (1, 1), erased=frozenset({(1, 0)}))
    row = composite([(PLAIN, "a"), (PLAIN, "b")], [Band(placement, 0)], SPACES)
    assert row == [(Style(bg=_rgb(RED)), " "), (PLAIN, "b")]


def test_only_the_source_rectangle_is_drawn():
    placement = Placement(_image([RED, BLUE], [RED, BLUE]), 0, (1, 2), source=(1, 0, 1, 2))
    assert rasterize(placement, HALF_BLOCKS) == (((None, _rgb(BLUE), " "),),)


def test_the_image_is_scaled_to_its_size():
    """A 2 x 1 image drawn 4 x 2: each pixel covers two cells of half blocks."""
    placement = Placement(_image([RED, BLUE]), 0, (1, 2), size=(4, 2))
    assert (placement.columns, placement.rows) == (4, 1)
    assert rasterize(placement, HALF_BLOCKS) == ((*[(None, _rgb(RED), " ")] * 2, *[(None, _rgb(BLUE), " ")] * 2),)


def test_the_offset_moves_the_image_in_its_cell():
    placement = Placement(_image([RED]), 0, (1, 2), offset=(0, 1))
    assert rasterize(placement, HALF_BLOCKS) == (((_rgb(RED), None, "▄"),),)


def test_an_image_under_the_text_shows_only_where_there_is_none():
    under = Placement(_image([RED, RED], [RED, RED]), 0, (1, 2), z=-1)
    row = composite([(PLAIN, "a"), (PLAIN, " ")], (Band(under, 0),), HALF_BLOCKS)
    assert row == [(PLAIN, "a"), (Style(bg=_rgb(RED)), " ")]


def test_text_takes_cells_only_from_an_image_in_its_plane():
    page = Video(4, 2)
    sixel, layer = Placement(_image([RED] * 2, [RED] * 2), 0, (1, 2)), Placement(_image([RED], [RED]), 2, (1, 2), z=0)
    page.place(0, sixel)
    page.place(0, layer)
    page.set(0, 0, "abcd")
    [(band)] = page.bands[0]  # the image in the text's plane went with its cells; the layer stayed
    assert band.placement is layer


def _tube(drawn, columns=8, rows=4, tube=None):
    tube = tube or Tube(columns, rows, HALF_BLOCKS)
    return ["".join(char for _, char in row) for row in tube.cells(drawn)], tube


def test_the_tube_draws_its_vectors_in_glyph_pixels_over_the_whole_venue():
    rows, _ = _tube([Vector(0, 3071, 4095, 3071)])  # along the top
    assert rows == ["▀" * 8, " " * 8, " " * 8, " " * 8]
    rows, _ = _tube([Vector(0, 0, 0, 3071)])  # up the left
    assert [row[0] for row in rows] == ["█"] * 4 and all(row[1:] == " " * 7 for row in rows)


def test_a_dashed_vector_has_gaps_and_a_point_is_a_dot():
    rows, _ = _tube([Vector(0, 3071, 4095, 3071, SHORT_DASHED)], columns=16)
    assert rows[0] == "▀▀▀▀    ▀▀▀▀    "
    rows, _ = _tube([Vector(2048, 0, 2048, 0)])
    assert rows[3] == "    ▄   "


def test_lettering_is_text_in_the_cells_it_falls_in():
    rows, _ = _tube([Vector(0, 3071, 4095, 3071), Lettering(1024, 1600, 0, "Hi")])
    assert rows[:2] == ["▀▀▀▀▀▀▀▀", "  Hi    "]


def test_the_tube_draws_what_is_new_and_starts_again_after_a_page():
    drawn = [Lettering(0, 0, 0, "A")]
    _, tube = _tube(drawn)
    drawn.append(Vector(0, 3071, 4095, 3071))
    assert _tube(drawn, tube=tube)[0][0] == "▀" * 8
    drawn[:] = [Lettering(0, 0, 0, "B")]  # PAGE, then a letter
    rows, _ = _tube(drawn, tube=tube)
    assert rows == [" " * 8, " " * 8, " " * 8, "B       "]


def test_the_terminal_shows_the_tube_while_the_4014_has_the_output(capsys):
    display = StdioTerminal()
    display.board.feed_host_data(b"text\x1b[?38hPLOT")
    capsys.readouterr()
    display.render_screen()
    shown = capsys.readouterr().out
    assert "PLOT" in shown and "text" not in shown
    display.board.feed_host_data(b"\x1b\x03")
    display.render_screen()
    assert "text" in capsys.readouterr().out
