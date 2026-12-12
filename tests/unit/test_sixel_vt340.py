"""Sixel decoding as the VT340 itself does it: DEC's VT330/VT340 Programmer Reference, and
j4james's tests on a real VT340 as Windows Terminal's SixelParser.cpp keeps them."""

import pytest

from bittty.graphics.sixel import VT340_REGISTERS, Vt340SixelDecoder

HOLE = (0, 0, 0, 0)
BLACK = (0, 0, 0, 255)
GREY = (202, 202, 202, 255)  # entry 15, where an image starts
RED = (255, 0, 0, 255)


def _decoder(data, area=(800, 480), macro=0, transparent=True, scrolling=True, table=None):
    decoder = Vt340SixelDecoder(
        list(VT340_REGISTERS) if table is None else table,
        area,
        cell_height=20,
        margin_height=480,
        scrolling=scrolling,
        macro=macro,
        transparent=transparent,
    )
    decoder.feed(data)
    decoder.finish()
    return decoder


def _decode(data, **options):
    return _decoder(data, **options).image()


def _pixel(image, x, y):
    return tuple(image.rgba[(y * image.width + x) * 4 : (y * image.width + x) * 4 + 4])


def _drawn_height(image):
    """How far down anything is drawn: the image keeps the band it started with, 2:1, as holes."""
    return max(
        (y + 1 for y in range(image.height) for x in range(image.width) if _pixel(image, x, y) != HOLE), default=0
    )


@pytest.mark.parametrize(
    ("macro", "height"),
    [(0, 12), (1, 12), (2, 30), (3, 18), (4, 18), (5, 12), (6, 12), (7, 6), (8, 6), (9, 6), (10, 6)],
)
def test_p1_picks_the_pixels_height(macro, height):
    """DEC's table: omitted, 0 and 1 are 2:1; past 9 is 1:1 too."""
    image = _decode("~", macro=macro)
    assert (image.width, image.height) == (1, height)
    assert _pixel(image, 0, height - 1) == GREY


@pytest.mark.parametrize(
    ("raster", "height"),
    [
        ('"1;1', 6),
        ('"2;3', 6),  # rounded up, not to the nearest
        ('"3;2', 12),
        ('"5;0', 12),  # a Pad of 0, as omitted, leaves the ratio as it was
        ('";', 12),
        ('"400;1', 480),  # no taller than the margins hold
    ],
)
def test_the_raster_attributes_set_the_aspect_ratio(raster, height):
    assert _drawn_height(_decode(raster + "~")) == height


def test_the_raster_attributes_go_back_to_the_bands_start():
    image = _decode('~~"1;1#1;2;100;0;0~')
    assert image.width == 2
    assert [_pixel(image, 0, y) for y in (5, 6)] == [RED, GREY]  # the third went over the first, 1:1
    assert _pixel(image, 1, 0) == GREY


def test_a_command_waits_for_the_next():
    """Raster attributes with nothing after them never happen; a colour at the end does."""
    assert _decode('"1;1').width == 0
    table = list(VT340_REGISTERS)
    _decoder("~#5;2;100;0;0", table=table)
    assert table[1] == (100, 0, 0)


def test_colour_numbers_take_the_next_entry():
    """The first number defined is entry 1, the next 2; a number never defined is itself modulo 16."""
    table = list(VT340_REGISTERS)
    image = _decode("#7;2;100;0;0#9;2;0;100;0#7~#1~#2~", table=table)
    assert table[1:3] == [(100, 0, 0), (0, 100, 0)]
    assert [_pixel(image, x, 0) for x in range(3)] == [RED, RED, (0, 255, 0, 255)]


def test_defining_a_number_again_changes_its_entry():
    table = list(VT340_REGISTERS)
    image = _decode("#7;2;100;0;0~#7;2;0;0;100", table=table)
    assert table[1:3] == [(0, 0, 100), VT340_REGISTERS[2]]
    assert _pixel(image, 0, 0) == (0, 0, 255, 255)  # pixels hold the entry, so the first ~ is blue


def test_the_sixteenth_number_takes_entry_0_and_then_they_run_out():
    table = list(VT340_REGISTERS)
    image = _decode("".join(f"#{n};2;{n};0;0" for n in range(18)) + "#17~", table=table)
    assert table[0] == (15, 0, 0) and table[15] == (14, 0, 0)
    assert _pixel(image, 0, 0) == BLACK  # 17 never got an entry of its own: 17 modulo 16 is 1, number 0's


@pytest.mark.parametrize(
    ("colour", "rgba"),
    [
        ("#5;3;10;20;30", (51, 202, 202, 255)),  # no such colour space: only the number is taken
        ("#5;2;200;0;0", RED),  # percentages stop at 100
        ("#5;1;480;50;100", RED),  # and hues go round
        ("#", BLACK),  # no number is 0, the background's entry
        ("#261", (51, 202, 202, 255)),  # numbers go to 255, then round: 261 is 5
    ],
)
def test_colours_are_forgiven(colour, rgba):
    assert _pixel(_decode(colour + "~"), 0, 0) == rgba


@pytest.mark.parametrize(("data", "width"), [("!3~", 3), ("!0~", 1), ("!~", 1), ("!3#1~", 1), ("~?~", 3)])
def test_repeats_and_blank_sixels(data, width):
    assert _decode(data).width == width


def test_the_image_stops_at_the_right_margin():
    assert _decode("!20~", area=(3, 480)).width == 3


def test_an_opaque_background_fills_to_the_margins():
    image = _decode("~", area=(30, 40), transparent=False)
    assert (image.width, image.height) == (30, 40)
    assert (_pixel(image, 0, 0), _pixel(image, 29, 39)) == (GREY, BLACK)


def test_the_declared_size_limits_the_background():
    image = _decode('"1;1;8;9~', area=(30, 40), transparent=False)
    assert (image.width, _drawn_height(image)) == (8, 9)


def test_an_image_with_no_sixels_still_fills_its_background():
    image = _decode("", area=(30, 40), transparent=False)
    assert (image.width, image.height) == (30, 40)


def test_the_background_grows_by_rows_as_the_image_does():
    decoder = _decoder("~-~-~-~", area=(10, 20), macro=9, transparent=False)
    image = decoder.image()
    assert decoder.scrolls == 1 and image.height == 40
    assert _pixel(image, 5, 39) == BLACK


def test_a_band_that_does_not_fit_scrolls_with_a_pixel_to_spare():
    """Two 5:1 bands are 60 pixels, three rows; with two rows left the VT340 scrolls two."""
    assert _decoder("~-~", area=(10, 40), macro=2).scrolls == 2
    assert _decoder("~-~", area=(10, 60), macro=2).scrolls == 0  # an exact fit to start with is a fit


def test_without_scrolling_nothing_scrolls():
    assert _decoder("~-~", area=(10, 40), macro=2, scrolling=False).scrolls == 0


def test_the_decoder_ends_at_the_top_of_the_last_band():
    assert _decoder("~-~-~-~", macro=9).y == 18
