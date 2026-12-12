"""xterm's colour requests by number, as xterm 407 answered them (allowColorOps on): OSC 4 past the
table into the special colours, OSC 5, the resets OSC 104 and 105, and OSC 106. And kitty's colour
control, OSC 21, by name."""

import base64

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, KITTY, XTERM
from bittty.colour.palette import format_rgb

OSC, BEL = "\x1b]", "\x07"


def _run(*sequences, model=XTERM):
    board = Board(width=20, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data("".join(sequences).encode())
    return board, wire


def _rgb(red, green, blue):
    return format_rgb((red, green, blue))


def test_xterm_powers_on_black_on_white():
    """xterm 407 under Xvfb, no resources: XtDefaultForeground is black, XtDefaultBackground white."""
    black, white = _rgb(0, 0, 0), _rgb(255, 255, 255)
    _, wire = _run(*(f"{OSC}{number};?{BEL}" for number in range(10, 20)))
    replies = (black, white, black, black, white, black, white, black, black, white)
    assert wire.data == [f"{OSC}{number};{reply}{BEL}" for number, reply in zip(range(10, 20), replies)]


def test_osc_4_numbers_past_the_table_are_the_special_colours():
    board, wire = _run(
        OSC + "5;0;#102030" + BEL, OSC + "4;256;?" + BEL, OSC + "4;260;#405060" + BEL, OSC + "5;4;?" + BEL
    )
    assert wire.data == [f"{OSC}4;256;{_rgb(0x10, 0x20, 0x30)}{BEL}", f"{OSC}5;4;{_rgb(0x40, 0x50, 0x60)}{BEL}"]
    assert board.palette.roles["italic"] == (0x40, 0x50, 0x60)


def test_a_special_colour_not_set_is_the_texts():
    board, wire = _run(OSC + "5;0;?" + BEL, OSC + "4;261;?" + BEL)  # 261: past the last
    assert wire.data == [f"{OSC}5;0;{format_rgb(board.palette.foreground)}{BEL}"]


def test_a_colour_xterm_cannot_read_ends_the_request():
    board, _ = _run(OSC + "4;1;#111111;2;bogus;3;#333333" + BEL)
    assert board.palette.colors[1] == (0x11, 0x11, 0x11)
    assert board.palette.colors[3] == board.palette._default_colors[3]


def test_osc_4_reads_its_numbers_as_atoi_does():
    """xterm 407: OSC 4 ; x ; spec sets entry 0."""
    board, _ = _run(OSC + "4;x;#222222;3;#333333" + BEL)
    assert board.palette.colors[0] == (0x22, 0x22, 0x22) and board.palette.colors[3] == (0x33, 0x33, 0x33)


def test_osc_104_stops_at_what_is_not_a_number():
    board, _ = _run(OSC + "4;1;#111111;3;#333333" + BEL, OSC + "104;1;x;3" + BEL)
    assert board.palette.colors[1] == board.palette._default_colors[1]
    assert board.palette.colors[3] == (0x33, 0x33, 0x33)


@pytest.mark.parametrize("data", [" ", " 1", "1 "])
def test_osc_104_with_data_resets_only_what_starts_with_a_number_and_ends_at_a_semicolon(data):
    """xterm 407 (ResetAnsiColorRequest): data resets nothing unless it is numbers; a space is not none."""
    board, _ = _run(OSC + "4;1;#111111" + BEL, OSC + f"104;{data}" + BEL)
    assert board.palette.colors[1] == (0x11, 0x11, 0x11)


def test_osc_106_is_osc_6():
    board, _ = _run(OSC + "106;1;1" + BEL)
    assert board.palette.enabled["underline"] is True


def test_colours_are_set_by_xcms_specs():
    """OSC 4, 10 and 5 read through XParseColor, so Xcms's spaces too (as esctest's colour tests ask)."""
    _, wire = _run(
        OSC + "4;1;CIELab:1/1/1" + BEL,
        OSC + "4;1;?" + BEL,
        OSC + "10;TekHVC:1/1/1" + BEL,
        OSC + "10;?" + BEL,
        OSC + "5;0;rgbi:0.5/0.5/0.5" + BEL,
        OSC + "5;0;?" + BEL,
    )
    assert wire.data == [
        f"{OSC}4;1;rgb:6c6c/6767/6767{BEL}",
        f"{OSC}10;rgb:1a1a/1313/0f0f{BEL}",
        f"{OSC}5;0;rgb:c1c1/bbbb/bbbb{BEL}",
    ]


def test_osc_105_resets_the_listed_special_colours_to_the_models():
    """The VT340 draws bold in entry 15 of its map; xterm has no bold colour of its own to reset to."""
    board, _ = _run(OSC + "5;0;#102030" + BEL, OSC + "105;0" + BEL, model=BITTTY)
    assert board.palette.roles["bold"] == (0x10, 0x20, 0x30)


def _kitty(*fields, model=KITTY):
    return _run(OSC + "21;" + ";".join(fields) + "\x1b\\", model=model)


def test_kitty_asks_for_colours_by_name():
    board, wire = _kitty("foreground=?", "1=?", "selection_background=?")
    foreground, one = board.palette.foreground, board.palette.colors[1]
    assert wire.data == [
        "\x1b]21;foreground=rgb:{:02x}/{:02x}/{:02x};1=rgb:{:02x}/{:02x}/{:02x};selection_background=\x1b\\".format(
            *foreground, *one
        )
    ]


def test_kitty_sets_and_asks_in_one():
    _, wire = _kitty("foreground=#ff0000@0.5", "foreground=?", "cursor=rgb:00/ff/00", "cursor=?")
    assert wire.data == ["\x1b]21;foreground=rgb:ff/00/00;cursor=rgb:00/ff/00\x1b\\"]


def test_kitty_makes_a_colour_dynamic_and_resets_one():
    """Empty: a role drawn as it falls back (selections, in the text's colours). No = at all: back to
    the model's. bittty's cursor always has a colour, so it cannot be dynamic."""
    board, wire = _kitty(
        "selection_background=#00ff00", "5=#123456", "cursor=#0000ff", "selection_background=", "5", "cursor="
    )
    assert board.palette.roles["highlight_background"] is None
    assert board.palette.colors[5] == board.palette._default_colors[5]
    assert board.palette.roles["cursor"] == (0, 0, 0xFF)
    assert wire.data == []


def test_kitty_answers_unknown_keys_in_base64():
    _, wire = _kitty("nonsense=?", "visual_bell=?", "256=?")
    encoded = [base64.b64encode(key.encode()).decode().rstrip("=") for key in ("nonsense", "visual_bell", "256")]
    assert wire.data == ["\x1b]21;" + ";".join(f"unknown={e}" for e in encoded) + "\x1b\\"]


@pytest.mark.parametrize("model", [XTERM])
def test_osc_21_is_kittys(model):
    _, wire = _kitty("foreground=?", model=model)
    assert wire.data == []


ST = "\x1b\\"


@pytest.mark.parametrize(
    ("model", "query", "ending"),
    [(XTERM, query, None) for query in ("4;1;?", "5;0;?", "10;?", "11;?;?", "50;?")]
    + [(BITTTY, "52;c;?", None)]  # xterm's default disallowedWindowOps refuses OSC 52
    + [(KITTY, query, ST) for query in ("4;1;?", "10;?", "11;?;?", "52;c;?")],  # kitty ignores OSC 5 and 50
)
def test_an_osc_answer_ends_as_its_request_did(model, query, ending):
    """xterm 407, rxvt-unicode and VTE answer in the request's terminator, BEL or ST; kitty
    always ends with ST (screen.c, get_prefix_and_suffix_for_escape_code)."""
    for asked in (BEL, ST):
        _, wire = _run(OSC + query + asked, model=model)
        assert wire.data and all(reply.endswith(ending or asked) for reply in wire.data)
