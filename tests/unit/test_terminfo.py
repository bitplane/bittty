"""The terminfo reader: source as infocmp writes it, and the entries bittty carries."""

import pytest

from bittty.model import (
    BITTTY,
    KITTY,
    LINUX,
    SCREEN,
    TMUX,
    URXVT,
    VT100,
    VT102,
    VT220,
    VT320,
    VT340,
    VT420,
    VT510,
    XTERM,
)
from bittty.terminfo import TERMCAP, Entry, decode, lookup, parse

SOURCE = r"""# a comment
demo|demo-alias|A demonstration terminal,
	am, xenl,
	colors#0x100, cols#80, it#010,
	acsc=``aa\,\,, bel=^G, cup=\E[%i%p1%d;%p2%dH,
	kbs=^?, rmso@,
other|Another,
	cols#132,
"""


def test_an_entry_is_found_by_each_of_its_names_but_the_description():
    entries = parse(SOURCE)
    assert set(entries) == {"demo", "demo-alias", "other"}
    assert entries["demo"] is entries["demo-alias"]
    assert entries["demo"].names == ("demo", "demo-alias", "A demonstration terminal")


def test_capabilities_of_each_kind():
    demo = parse(SOURCE)["demo"]
    assert demo.flags == {"am", "xenl"}
    assert demo.numbers == {"colors": 256, "cols": 80, "it": 8}  # hex and octal too
    assert demo.strings == {"acsc": r"``aa\,\,", "bel": "^G", "cup": r"\E[%i%p1%d;%p2%dH", "kbs": "^?"}


@pytest.mark.parametrize(
    ("written", "decoded"),
    [
        (r"\E[A", "\x1b[A"),
        (r"\e[A", "\x1b[A"),
        ("^G^?^[", "\x07\x7f\x1b"),
        (r"\n\l\r\t\b\f\s", "\n\n\r\t\b\f "),
        (r"\^\\\,\:", "^\\,:"),
        (r"\033\101", "\x1bA"),
        (r"\0\000", "\x80\x80"),  # a null that does not end the string
    ],
)
def test_decode(written, decoded):
    assert decode(written) == decoded


def test_a_string_capability_decoded():
    assert Entry(("x",), strings={"kcuu1": r"\EOA"}).string("kcuu1") == "\x1bOA"
    assert Entry(("x",)).string("kcuu1") is None


@pytest.mark.parametrize(
    "model", [XTERM, BITTTY, KITTY, LINUX, SCREEN, TMUX, URXVT, VT100, VT102, VT220, VT320, VT340, VT420, VT510]
)
def test_bittty_carries_every_models_entry(model):
    assert lookup(model.term).name == model.term


def test_the_entries_are_ncursess_and_kittys():
    assert lookup("xterm").string("kcuu1") == "\x1bOA"
    assert lookup("vt100").numbers["cols"] == 80
    assert lookup("xterm-kitty").names == ("xterm-kitty", "KovIdTTY")
    assert lookup("nosuchterm") is None


def test_termcap_names():
    assert TERMCAP["cm"] == "cup" and TERMCAP["k1"] == "kf1" and TERMCAP["Co"] == "colors"
    assert TERMCAP["ML"] == "smgl"  # two meanings in ncurses: the first, the standard one
