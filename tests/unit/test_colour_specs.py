"""Colour specs, as each terminal reads them (bittty.colour.specs), and the names in rgb.txt."""

import pytest

from bittty.colour.names import X11_COLOURS
from bittty.colour.specs import (
    URXVT_PINK,
    kitty_color_spec,
    parse_color_spec,
    tmux_color_spec,
    urxvt_color_spec,
    vte_color_spec,
    vte_parse_any,
)

ALICE_BLUE = (0xF0, 0xF8, 0xFF)


def test_rgb_txt_is_xorgs():
    assert len(X11_COLOURS) == 782
    assert X11_COLOURS["alice blue"] == X11_COLOURS["aliceblue"] == ALICE_BLUE
    assert X11_COLOURS["gray"] == (0xBE, 0xBE, 0xBE) and X11_COLOURS["webgray"] == (0x80, 0x80, 0x80)


# What xterm 407 answered to OSC 10 ; spec, then OSC 10 ; ?, under Xvfb, its foreground #123456
# before each: None where the spec did not change it.
@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        ("red", (0xFF, 0x00, 0x00)),
        ("RED", (0xFF, 0x00, 0x00)),
        (" red", None),
        ("red ", None),
        ("alice blue", ALICE_BLUE),
        ("Alice Blue", ALICE_BLUE),
        ("AliceBlue", ALICE_BLUE),
        ("alice  blue", None),
        ("ali ceblue", None),
        ("dark Slate GRAY", (0x2F, 0x4F, 0x4F)),
        ("aqua", (0x00, 0xFF, 0xFF)),  # CSS's, which xorg's rgb.txt has
        ("rebeccapurple", (0x66, 0x33, 0x99)),
        ("gray", (0xBE, 0xBE, 0xBE)),  # X11's, not CSS's
        ("webgray", (0x80, 0x80, 0x80)),
        ("x11gray", (0xBE, 0xBE, 0xBE)),
        ("green", (0x00, 0xFF, 0x00)),
        ("webgreen", (0x00, 0x80, 0x00)),
        ("grey50", (0x7F, 0x7F, 0x7F)),
        ("grey 50", None),
        ("grey101", None),
        ("nosuch", None),
        ("", None),
        ("#abc", (0xA0, 0xB0, 0xC0)),  # the digits are the top bits
        ("#ABC", (0xA0, 0xB0, 0xC0)),
        ("#abcdef", (0xAB, 0xCD, 0xEF)),
        ("#abcdefabc", (0xAB, 0xDE, 0xAB)),
        ("#1234567890ab", (0x12, 0x56, 0x90)),
        ("#abcd", None),
        ("#12345678901234", None),
        ("#", None),
        (" #abc", None),
        ("#abc ", None),
        ("#+12", None),
        ("rgb:1/2/3", (0x11, 0x22, 0x33)),  # scaled
        ("RGB:1/2/3", (0x11, 0x22, 0x33)),
        ("Rgb:A/B/C", (0xAA, 0xBB, 0xCC)),
        ("rgb:f/80/0", (0xFF, 0x80, 0x00)),
        ("rgb:12f/0/0", (0x12, 0x00, 0x00)),  # 12f1: the top 8 bits, not rounded
        ("rgb:12ff/0/0", (0x12, 0x00, 0x00)),
        ("rgb:1/2/3/", (0x11, 0x22, 0x33)),  # past the third /, anything
        ("rgb:1/2/3/zz", (0x11, 0x22, 0x33)),
        ("rgb:1/2/3x", None),
        ("rgb:1/2", None),
        ("rgb:1/2/", None),
        ("rgb:/2/3", None),
        ("rgb:12345/1/1", None),
        ("rgb: 1/2/3", None),
        ("rgb:+1/2/3", None),
        (" rgb:1/2/3", None),
        ("rg:1/2/3", None),
        ("rgbx:1/2/3", None),
        ("rgba:1/2/3/4", None),
        ("REDÉ", None),
    ],
)
def test_xlib_reads_as_xterm_did(spec, rgb):
    assert parse_color_spec(spec) == rgb


@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        ("red", (0xFF, 0x00, 0x00)),
        ("[50]red", (0xFF, 0x00, 0x00)),  # its alpha, which is not kept
        ("rgba:ffff/0000/8080/8000", (0xFF, 0x00, 0x80)),
        ("rgba:fff/000/808/800", URXVT_PINK),  # not four digits a channel, so XParseColor's, which has none
        ("nosuch", URXVT_PINK),
        ("[50]nosuch", URXVT_PINK),
        ("", None),
    ],
)
def test_urxvt_reads_what_xlib_cannot_as_pink(spec, rgb):
    assert urxvt_color_spec(spec) == rgb


@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        ("#abc", (0xAA, 0xBB, 0xCC)),  # Pango repeats the digits
        ("#ABC", (0xAA, 0xBB, 0xCC)),
        ("#abcdefabc", (0xAB, 0xDE, 0xAB)),
        ("#abcd", None),
        ("rgb:ff/00/80", (0xFF, 0x00, 0x80)),  # #ff0080
        ("RGB:1/2/3", (0x11, 0x22, 0x33)),  # #123
        ("rgb:f/80/0", None),  # #f800
        ("rgb:ffff/0/0", (0xFF, 0xFF, 0x00)),  # #ffff00
        ("Alice Blue", ALICE_BLUE),
        ("ali ceblue", ALICE_BLUE),  # the spaces skipped
        (" red", (0xFF, 0x00, 0x00)),
        ("red ", None),
        ("gray", (0x80, 0x80, 0x80)),  # CSS's
        ("green", (0x00, 0x80, 0x00)),
        ("webgray", None),
        ("aqua", (0x00, 0xFF, 0xFF)),
        ("", None),
    ],
)
def test_vte_reads_with_pango(spec, rgb):
    assert vte_color_spec(spec) == rgb


@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        ("teal", (0x00, 0x80, 0x80)),
        ("Alice Blue", ALICE_BLUE),
        ("ali ceblue", ALICE_BLUE),
        ("red ", None),
        ("gray", (0xBE, 0xBE, 0xBE)),  # rgb.txt's, unlike Pango's
        ("webgray", (0x80, 0x80, 0x80)),
        ("rgbish", None),
    ],
)
def test_vte_termprops_read_names(spec, rgb):
    assert vte_parse_any(spec) == rgb


@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        (" Alice Blue ", ALICE_BLUE),  # stripped and lowercased
        ("alice  blue", None),
        ("aqua", None),  # kitty's names are rgb.txt's from before CSS's
        ("debianred", (215, 7, 81)),
        ("#abc", (0xAA, 0xBB, 0xCC)),
        ("#abcdefabc", (0xAB, 0xDE, 0xAB)),
        ("#azz", (0xAA, 0x00, 0x00)),  # what is not hex is black
        ("#zzz", (0x00, 0x00, 0x00)),
        ("#abcd", None),
        ("rgb:f/80/0", (0xFF, 0x80, 0x00)),
        ("rgb:12345/1/1", (0x12, 0x11, 0x11)),
        ("rgb:-1/0/0", (0xFF, 0x00, 0x00)),  # int() reads -1, which Color() keeps the low bits of
        ("rgb:/1/1", None),
        ("RGB:1/2/3", None),
        ("rgbi:0.5/1/0", (127, 255, 0)),
        ("rgbi:nan/inf/-0.5", (0, 255, 127)),
        ("rgbi:x/0/0", None),
    ],
)
def test_kitty_reads_with_to_color(spec, rgb):
    assert kitty_color_spec(spec) == rgb


@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        ("rgb:ff/00/80", (0xFF, 0x00, 0x80)),
        ("rgb:f/80/00", None),  # not twelve characters, so a name
        ("#ff0080", (0xFF, 0x00, 0x80)),
        ("#abc", None),
        ("rgb:ffff/0000/8080", (0xFF, 0x00, 0x80)),
        ("#ffff00008080", (0xFF, 0x00, 0x80)),
        ("1,2,3", (1, 2, 3)),
        ("300,-1,0x", (44, 255, 0)),
        ("cmyk:0/1/1/0", (0xFF, 0x00, 0x00)),
        ("cmyk:0/0/0/0.5", (127, 127, 127)),
        ("cmy:0/0/1", (0xFF, 0xFF, 0x00)),
        ("cmy:2/0/0", None),
        (" alice blue ", ALICE_BLUE),
        ("AliceBlue", ALICE_BLUE),
        ("alice  blue", None),
        ("grey", (0xBE, 0xBE, 0xBE)),
        ("grey50", (0x7F, 0x7F, 0x7F)),
        ("Gray 50", (0x7F, 0x7F, 0x7F)),
        ("grey101", None),
        ("greyish", None),
        ("aqua", (0x00, 0xFF, 0xFF)),
        # as glibc's sscanf read them: a sign and 0x count in a width, and wrap as unsigned
        ("rgb:-f/00/00", (0xF1, 0x00, 0x00)),
        ("rgb:0xf/1/22", None),
        ("rgb:ff/ 1/ 2", (0xFF, 0x01, 0x02)),
        ("#+1+2+3", (1, 2, 3)),
        ("#-1-2-3", (0xFF, 0xFE, 0xFD)),
        ("rgb:+fff/-fff/0x12", (0x0F, 0xF0, 0x00)),
        ("+1,-2,3x", (1, 0xFE, 3)),
        ("1 ,2,3", None),
        ("0x1,2,3", None),
        ("cmyk:0x1p-1/0/0/0", (127, 0xFF, 0xFF)),  # strtod's hex
        ("cmy: .5/0/0", (127, 0xFF, 0xFF)),
        ("cmy:1e/0/0", None),  # what it took, 1e, is no number
        ("cmyk:nan/0/0/0", None),
        ("cmy:infinity/0/0", None),
    ],
)
def test_tmux_reads_with_colour_parse_x11(spec, rgb):
    assert tmux_color_spec(spec) == rgb
