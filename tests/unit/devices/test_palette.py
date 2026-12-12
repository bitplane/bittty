"""Palette: seeding, OSC overrides/queries, resolution, and construction overrides."""

import pytest

from bittty import Board, MemoryConnection, TerminalCaps
from bittty.model import GNOME, KITTY, TMUX, URXVT, VT340, XTERM
from bittty.colour.palette import ROLES, XTERM_16, format_rgb
from bittty.parser.osc import DYNAMIC_COLORS
from bittty.style import Color


def _terminal(**kwargs):
    board = Board(width=80, height=24, **kwargs)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


@pytest.mark.parametrize(
    ("model", "answer"),
    [
        (XTERM, "rgb:a0a0/b0b0/c0c0"),  # XParseColor: the digits are the top bits
        (URXVT, "rgb:a0a0/b0b0/c0c0"),
        (GNOME, "rgb:aaaa/bbbb/cccc"),  # Pango: the digits repeated
        (KITTY, "rgb:aaaa/bbbb/cccc"),
        (TMUX, "rgb:0101/0202/0303"),  # tmux reads #rrggbb only, so the colour is as it was
    ],
)
def test_each_terminal_reads_a_colour_its_own_way(model, answer):
    board, parser, transport = _terminal(model=model)
    parser.feed("\x1b]10;#010203\x07\x1b]10;#abc\x07\x1b]10;?\x07")
    assert transport.data[-1].startswith("\x1b]10;" + answer)


@pytest.mark.parametrize(
    ("model", "data", "set_"),
    [
        (XTERM, "1;nosuch;2;#010203", ()),  # a spec it cannot read ends them
        (XTERM, "300;#010203;2;#010203", ()),  # and so does a number past its colours
        (XTERM, "x;#010203", (0,)),  # atoi
        (URXVT, "1;nosuch;2;#010203", (1, 2)),  # pink, then 2
        (URXVT, "256;#010203;2;#010203", ()),
        (GNOME, "300;#010203;2;#010203", (2,)),  # VTE passes both by
        (GNOME, "1;nosuch;x;#010203;2;#010203", (2,)),
        (KITTY, "300;#010203;2;#010203", (2,)),  # so does kitty
        (KITTY, "x;#010203;1;nosuch;2;#010203", (2,)),
        (KITTY, "2;#010203;1", ()),  # but takes nothing from an odd count
        (TMUX, "1;nosuch;2;#010203", (2,)),  # tmux passes a spec by
        (TMUX, "300;#010203;2;#010203", ()),  # and ends at a number
        (TMUX, "x;#010203;2;#010203", ()),
        (TMUX, ";#010203", (0,)),  # strtol's none is 0
    ],
)
def test_each_terminal_goes_through_osc_4_its_own_way(model, data, set_):
    board, parser, _ = _terminal(model=model)
    before = list(board.palette.colors[:3])
    parser.feed(f"\x1b]4;{data}\x07")
    assert [n for n in range(3) if board.palette.colors[n] != before[n]] == list(set_)


def test_osc_4_takes_a_name():
    board, parser, _ = _terminal()
    parser.feed("\x1b]4;1;Dark Slate Gray\x07")
    assert board.palette.colors[1] == (0x2F, 0x4F, 0x4F)


def test_resolve_uses_the_palette():
    board, _, _ = _terminal()
    palette = board.palette
    assert palette.resolve(Color("indexed", 1)) == XTERM_16[1]  # red3
    assert palette.resolve(Color("rgb", (10, 20, 30))) == (10, 20, 30)
    assert palette.resolve(Color("default")) is None  # caller supplies the default


def test_osc4_sets_and_queries_a_palette_entry():
    board, parser, transport = _terminal()
    parser.feed("\x1b]4;1;rgb:1234/5678/9abc\x07")
    assert board.palette.resolve(Color("indexed", 1)) == (0x12, 0x56, 0x9A)

    parser.feed("\x1b]4;1;?\x07")
    assert transport.data == [f"\x1b]4;1;{format_rgb((0x12, 0x56, 0x9A))}\x07"]


def test_osc10_sets_foreground_then_reset_restores_it():
    board, parser, transport = _terminal()
    parser.feed("\x1b]10;#112233\x07")
    assert board.palette.foreground == (0x11, 0x22, 0x33)

    parser.feed("\x1b]110\x07")  # reset foreground to the model default
    assert board.palette.foreground == (255, 255, 255)


def test_construction_time_palette_overrides():
    board, _, _ = _terminal(palette_overrides={2: (1, 2, 3), "background": (9, 9, 9)})
    assert board.palette.resolve(Color("indexed", 2)) == (1, 2, 3)
    assert board.palette.background == (9, 9, 9)


def test_generation_bumps_on_colour_changes():
    board, parser, _ = _terminal()
    palette = board.palette

    seen = palette.generation
    parser.feed("\x1b]4;1;#ff0000\x07")  # OSC 4: palette entry
    assert palette.generation > seen

    seen = palette.generation
    parser.feed("\x1b]11;#101010\x07")  # OSC 11: default background
    assert palette.generation > seen

    seen = palette.generation
    parser.feed("\x1b[#P\x1b[#Q")  # XTPUSHCOLORS / XTPOPCOLORS
    assert palette.generation > seen

    seen = palette.generation
    palette.reset()
    assert palette.generation > seen


def test_generation_is_stable_without_colour_operations():
    board, parser, _ = _terminal()
    seen = board.palette.generation
    parser.feed("plain text\x1b[31mred\x1b[0m")  # SGR is not a palette op
    assert board.palette.generation == seen


# --- the dynamic colours (OSC 10-19, reset by 110-119) --- #


def _reply(parser, transport, control):
    transport.data.clear()
    parser.feed(control)
    return "".join(transport.data)


@pytest.mark.parametrize("number", sorted(DYNAMIC_COLORS))
def test_dynamic_colour_sets_queries_and_resets(number):
    _, parser, transport = _terminal()
    query = f"\x1b]{number};?\x07"
    power_on = _reply(parser, transport, query)

    parser.feed(f"\x1b]{number};#123456\x07")
    assert _reply(parser, transport, query) == f"\x1b]{number};{format_rgb((0x12, 0x34, 0x56))}\x07"

    parser.feed(f"\x1b]{number + 100}\x07")
    assert _reply(parser, transport, query) == power_on


@pytest.mark.parametrize("number", [n for n, role in DYNAMIC_COLORS.items() if ROLES[role]])
def test_unset_dynamic_colour_reports_the_colour_it_stands_for(number):
    _, parser, transport = _terminal()
    unset = ROLES[DYNAMIC_COLORS[number]]
    stands_for = next(n for n, role in DYNAMIC_COLORS.items() if role == unset)
    parser.feed(f"\x1b]{stands_for};#abcdef\x07")
    assert _reply(parser, transport, f"\x1b]{number};?\x07") == f"\x1b]{number};{format_rgb((0xAB, 0xCD, 0xEF))}\x07"


def test_each_further_spec_sets_the_next_dynamic_colour():
    """xterm: OSC 10 ; fg ; bg sets the text foreground, then the background."""
    board, parser, transport = _terminal()
    parser.feed("\x1b]10;#010203;#040506\x07")
    assert (board.palette.foreground, board.palette.background) == ((1, 2, 3), (4, 5, 6))
    assert _reply(parser, transport, "\x1b]18;?;?;?\x07") == "".join(  # stops after OSC 19
        f"\x1b]{n};{format_rgb(rgb)}\x07" for n, rgb in ((18, board.palette.cursor), (19, (4, 5, 6)))
    )


# --- palette and special colour resets (OSC 104, 105) --- #


def test_osc104_resets_the_listed_palette_entries_or_all():
    _, parser, transport = _terminal()
    power_on = [_reply(parser, transport, f"\x1b]4;{n};?\x07") for n in (1, 2)]
    parser.feed("\x1b]4;1;#111111;2;#222222\x07")
    parser.feed("\x1b]104;1\x07")
    assert _reply(parser, transport, "\x1b]4;1;?\x07") == power_on[0]
    assert _reply(parser, transport, "\x1b]4;2;?\x07") == f"\x1b]4;2;{format_rgb((0x22, 0x22, 0x22))}\x07"
    parser.feed("\x1b]104\x07")
    assert _reply(parser, transport, "\x1b]4;2;?\x07") == power_on[1]


def test_osc105_resets_a_special_colour_only_to_one_the_model_has():
    """xterm 407 resets a special colour to its resource, and leaves it when that is not set."""
    _, parser, transport = _terminal()
    parser.feed("\x1b]5;0;#102030\x07")  # the bold colour
    assert _reply(parser, transport, "\x1b]5;0;?\x07") == f"\x1b]5;0;{format_rgb((0x10, 0x20, 0x30))}\x07"
    parser.feed("\x1b]105\x07\x1b]104\x07")
    assert _reply(parser, transport, "\x1b]5;0;?\x07") == f"\x1b]5;0;{format_rgb((0x10, 0x20, 0x30))}\x07"


def test_a_model_whose_colours_are_settings_takes_the_venues():
    """xterm's colours are its resources, so a chrome's venue sets them, and the OSC resets go back to them."""
    board, parser, _ = _terminal(model=XTERM)
    venue = TerminalCaps(colours=((1, (1, 2, 3)), ("foreground", (4, 5, 6)), ("background", (7, 8, 9))))
    board.set_caps(venue)
    palette = board.palette
    assert (palette.colors[1], palette.foreground, palette.background) == ((1, 2, 3), (4, 5, 6), (7, 8, 9))
    parser.feed("\x1b]4;1;#ffffff\x07\x1b]10;#ffffff\x07\x1b]104\x07\x1b]110\x07")
    assert (palette.colors[1], palette.foreground) == ((1, 2, 3), (4, 5, 6))


def test_a_model_whose_colours_are_hardware_keeps_its_own():
    board, _, _ = _terminal(model=VT340)
    board.set_caps(TerminalCaps(colours=(("foreground", (4, 5, 6)),)))
    assert board.palette.foreground == (117, 117, 117)
