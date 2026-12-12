"""Sixel decoding, as xterm 407 (as a VT340) drew each of these: captured under Xvfb."""

import pytest

from bittty.graphics.sixel import XTERM_REGISTERS, XtermSixelDecoder, hls_to_rgb

HOLE = (0, 0, 0, 0)


def _decode(data, transparent=False, registers=1024, max_size=(1000, 1000)):
    decoder = XtermSixelDecoder(list(XTERM_REGISTERS), registers, max_size, transparent)
    decoder.feed(data)
    return decoder.image()


def _pixel(image, x, y):
    return tuple(image.rgba[(y * image.width + x) * 4 : (y * image.width + x) * 4 + 4])


def test_a_sixel_is_a_column_of_six_pixels():
    image = _decode("#1A")  # A is 0x41: 0x3f + 2, the second pixel down
    assert (image.width, image.height) == (1, 2)
    assert _pixel(image, 0, 0) == HOLE
    assert _pixel(image, 0, 1) == (51, 51, 204, 255)  # VT340 register 1, 20% 20% 80%


def test_drawing_starts_in_register_3():
    assert _pixel(_decode("~"), 0, 0) == (51, 204, 51, 255)  # VT340 green


@pytest.mark.parametrize(
    ("data", "size"),
    [
        ("~" * 10, (10, 6)),
        ("~" * 10 + "-" + "~" * 10 + "-" + "@" * 10, (10, 13)),  # @ sets the top pixel only
        ("~" * 10 + "-" + "?" * 10, (10, 6)),  # a blank band adds no height
        ("!20~", (20, 6)),  # ! repeats the next sixel
        ("!0~", (1, 6)),  # zero or none repeats once
        ("~~$@", (2, 6)),  # $ goes back to the first column of the band
        ('"1;1;10;40~', (10, 40)),  # the raster attributes declare a size
        ('"1;1;10;40', (0, 0)),  # but take effect only when something follows them
        ("", (0, 0)),
        ("~ ~\r\n~", (3, 6)),  # white space is ignored
        ("~~#~~-~~", (2, 6)),  # a colour without a register: every character after it is an error
    ],
)
def test_the_image_is_as_big_as_its_pixels(data, size):
    image = _decode(data)
    assert (image.width, image.height) == size


def test_opaque_backgrounds_cover_the_declared_size_only():
    """Ps2 0 or 2 fills the raster size with register 0 when the first sixel arrives."""
    loose = _decode("#1~~?~~")
    assert _pixel(loose, 2, 0) == HOLE  # nothing declared, nothing filled
    declared = _decode('"1;1;12;12#1~~?~~')
    assert (declared.width, declared.height) == (12, 12)
    assert _pixel(declared, 2, 0) == (0, 0, 0, 255)
    assert _pixel(declared, 11, 11) == (0, 0, 0, 255)
    assert _pixel(_decode('"1;1;12;12#1~~?~~', transparent=True), 2, 0) == HOLE


def test_pixels_hold_registers_until_the_image_is_shown():
    """Register 0 set after the background was filled still colours it. A colour takes
    effect at the character after its last parameter, so one follows it here."""
    image = _decode('"1;1;4;6~#0;2;0;0;100#3')
    assert _pixel(image, 3, 0) == (0, 0, 255, 255)


@pytest.mark.parametrize(
    ("colour", "rgba"),
    [
        ("#5;2;100;50;0", (255, 127, 0, 255)),  # RGB in percent; 50% is 127
        ("#5;1;120;50;100", (255, 0, 0, 255)),  # HLS: DEC's hue circle starts at blue
        ("#5;1;0;50;100", (0, 0, 255, 255)),
        ("#5;1;240;50;100", (0, 255, 0, 255)),
        ("#1029;2;100;0;0", (255, 0, 0, 255)),  # the register number wraps: 1029 is 5
    ],
)
def test_colour_introducers_set_registers(colour, rgba):
    assert _pixel(_decode(colour + "#5~"), 0, 0) == rgba


@pytest.mark.parametrize("colour", ["#5;2;101;0;0", "#5;1;361;0;0", "#5;3;0;0;0", "#5;2;100;0"])
def test_a_bad_colour_is_dropped_and_the_character_after_it_with_it(colour):
    image = _decode(colour + "~~")
    assert image.width == 1  # the first ~ went with the colour
    assert _pixel(image, 0, 0) == (51, 204, 204, 255)  # in register 5, chosen before the colour failed


def test_the_maximum_size_cuts_the_image():
    image = _decode("~" * 20 + "-" + "~" * 20, max_size=(8, 9))
    assert (image.width, image.height) == (8, 9)


def test_hls_follows_xterm():
    assert hls_to_rgb(0, 50, 0) == (50, 50, 50)  # no saturation: grey at the lightness
    assert hls_to_rgb(60, 50, 100) == (100, 0, 100)  # magenta, between blue and red
