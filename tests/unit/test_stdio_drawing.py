"""What StdioTerminal draws: its output is fed to a second board standing in for the venue, an
xterm, and that board's screen is what the user would see."""

import pytest

from bittty import Board, MemoryConnection, TerminalCaps
from bittty.model import BITTTY, VT340, XTERM
from bittty.style import Color, Style
from bittty.terminals import StdioTerminal
from bittty.terminals.colors import in_palette

TRUECOLOR = TerminalCaps(color_depth="truecolor")


@pytest.fixture(autouse=True)
def venue_size(monkeypatch):
    monkeypatch.setenv("COLUMNS", "10")
    monkeypatch.setenv("LINES", "3")


def _terminal(model, caps=TRUECOLOR):
    terminal = StdioTerminal(Board(width=10, height=3, model=model))
    terminal.set_caps(caps)
    return terminal


def _shown(capsys, terminal, venue=None, now=0.0):
    """The venue after the terminal paints a frame at `now`: one already shown goes on from where it was."""
    capsys.readouterr()
    terminal.dirty = True
    terminal.next_frame = 0.0
    terminal.tick(now)
    venue = venue or Board(width=10, height=3, model=XTERM)
    venue.feed_host_data(capsys.readouterr().out.encode())
    return venue


def _cell(venue, x=0, y=0):
    return venue.blitter.current_page.grid[y][x]


def _rgb(colour):
    return Color("rgb", colour)


# --- a style in the palette's colours --- #


def test_text_without_colours_is_drawn_in_the_roles():
    palette = Board(width=10, height=3, model=VT340).palette
    style = in_palette(Style(), palette)
    assert (style.fg, style.bg) == (_rgb((117, 117, 117)), _rgb((0, 0, 0)))


def test_indexed_colours_are_the_tables():
    palette = Board(width=10, height=3, model=XTERM).palette
    style = in_palette(Style(fg=Color("indexed", 1), bg=Color("rgb", (1, 2, 3))), palette)
    assert (style.fg, style.bg) == (_rgb((205, 0, 0)), _rgb((1, 2, 3)))


@pytest.mark.parametrize(
    ("attributes", "colour"),
    [
        ({"bold": True}, (202, 202, 202)),  # bold's colour
        ({"bold": True, "blink": True}, (0, 0, 0)),  # blink's goes first (xterm's MapToColorMode)
        ({"underline": True}, (117, 117, 117)),  # not enabled
    ],
)
def test_attributes_with_colours_of_their_own_draw_text_without_colours_in_them(attributes, colour):
    palette = Board(width=10, height=3, model=VT340).palette
    palette.roles["blink"], palette.enabled["blink"] = (0, 0, 0), True
    palette.roles["underline"] = (1, 1, 1)
    assert in_palette(Style(**attributes), palette).fg == _rgb(colour)
    assert in_palette(Style(fg=Color("indexed", 2), **attributes), palette).fg == _rgb(palette.colors[2])


def test_reverse_swaps_and_a_reversed_screen_swaps_the_defaults():
    palette = Board(width=10, height=3, model=VT340).palette
    assert in_palette(Style(reverse=True), palette).fg == _rgb((0, 0, 0))
    assert in_palette(Style(), palette, reverse_screen=True).fg == _rgb((0, 0, 0))
    assert in_palette(Style(reverse=True), palette, reverse_screen=True).fg == _rgb((117, 117, 117))


def test_partnered_draws_each_entrys_partner():
    palette = Board(width=10, height=3, model=VT340).palette
    style = in_palette(Style(bold=True), palette, partnered=True)
    assert (style.fg, style.bg) == (_rgb((66, 66, 66)), _rgb((117, 117, 117)))


def test_blinking_drawn_by_the_chrome_is_not_left_to_the_venue():
    palette = Board(width=10, height=3, model=VT340).palette
    assert not in_palette(Style(blink=True), palette, blinks=True).blink
    assert in_palette(Style(blink=True), palette).blink


# --- the terminal --- #


def test_the_last_column_of_a_row_is_not_erased(capsys):
    """xterm's EL at the end of a full row erases its last column, as its cursor waits there."""
    terminal = _terminal(XTERM, TerminalCaps())
    terminal.board.feed_host_data(b"0123456789")
    assert _shown(capsys, terminal).capture_text().splitlines()[0] == "0123456789"


def test_on_a_truecolor_venue_the_board_is_drawn_in_its_palettes_colours(capsys):
    terminal = _terminal(VT340)
    terminal.board.feed_host_data(b"X")
    style, char = _cell(_shown(capsys, terminal), 0)
    assert (char, style.fg, style.bg) == ("X", _rgb((117, 117, 117)), _rgb((0, 0, 0)))


def test_without_truecolor_colours_are_left_to_the_venue(capsys):
    terminal = _terminal(VT340, TerminalCaps(color_depth="256"))
    terminal.board.feed_host_data(b"X")
    style, _ = _cell(_shown(capsys, terminal))
    assert (style.fg, style.bg) == (None, None)


def test_a_venues_colours_are_the_boards_until_the_child_changes_them(capsys):
    terminal = _terminal(XTERM, TerminalCaps(color_depth="truecolor", colours=(("foreground", (1, 2, 3)),)))
    terminal.board.feed_host_data(b"X\r\nY")
    venue = _shown(capsys, terminal)
    assert _cell(venue)[0].fg == _rgb((1, 2, 3))
    terminal.board.feed_host_data(b"\x1b]10;#040506\x07")
    venue = _shown(capsys, terminal, venue)
    assert _cell(venue)[0].fg == _cell(venue, 0, 1)[0].fg == _rgb((4, 5, 6))  # every row, not only the changed


def test_a_vt340_blinks_its_text_through_the_partners(capsys):
    terminal = _terminal(VT340)
    terminal.board.feed_host_data(b"\x1b[5mX\x1b[25m\x1b[3;1H")
    venue = _shown(capsys, terminal, now=0.0)
    assert _cell(venue)[0].fg == _rgb((117, 117, 117)) and not _cell(venue)[0].blink
    venue = _shown(capsys, terminal, venue, now=terminal.blink_ms / 1000)
    assert (_cell(venue)[0].fg, _cell(venue)[0].bg) == (_rgb((0, 0, 0)), _rgb((117, 117, 117)))


def test_an_xterm_leaves_blinking_to_the_venue(capsys):
    terminal = _terminal(XTERM)
    terminal.board.feed_host_data(b"\x1b[5mX")
    assert _cell(_shown(capsys, terminal))[0].blink


def test_a_vt340_draws_its_cursor_in_the_partners(capsys):
    terminal = _terminal(VT340)
    terminal.board.feed_host_data(b"\x1b[2;3H")
    venue = _shown(capsys, terminal)
    assert venue.modes.cursor_visible is False  # the venue's own cursor is hidden
    assert (_cell(venue, 2, 1)[0].fg, _cell(venue, 2, 1)[0].bg) == (_rgb((0, 0, 0)), _rgb((117, 117, 117)))
    terminal.board.feed_host_data(b"\x1b[3;1H")  # it moves: the cell it left is drawn as it is
    venue = _shown(capsys, terminal, venue)
    assert _cell(venue, 2, 1)[0].bg == _rgb((0, 0, 0))


def test_an_xterm_leaves_the_cursor_to_the_venue(capsys):
    terminal = _terminal(XTERM)
    terminal.board.feed_host_data(b"\x1b[2;3H")
    venue = _shown(capsys, terminal)
    assert venue.modes.cursor_visible and (venue.cursor.x, venue.cursor.y) == (2, 1)


def test_a_vt340_cursor_over_an_image_shows_its_pixels_partners(capsys):
    """Red, entry 1, under the cursor shows as entry 6's yellow (hackerb9, cursorblink.sh)."""
    terminal = _terminal(VT340)
    terminal.board.feed_host_data(b"\x1bP0;1q#5;2;100;0;0!10~-!10~-!10~-!10~\x1b\\\x1b[1;1H")
    assert _cell(_shown(capsys, terminal))[0].bg == _rgb((202, 202, 51))


def test_a_change_of_the_venues_theme_is_the_boards(capsys):
    """The venue's 2031 report makes the terminal ask its colours again; with the answers (up to
    the DA that ends them) the board takes them, and tells a child that asked under 2031."""
    terminal = _terminal(BITTTY)
    child = MemoryConnection()
    terminal.board.host.attach(child)
    terminal.board.feed_host_data(b"\x1b[?2031h")
    capsys.readouterr()
    terminal.handle_input("\x1b[?997;2n")
    asked = capsys.readouterr().out
    assert "\x1b]10;?\x07\x1b]11;?\x07" in asked and asked.endswith("\x1b[c")
    terminal.handle_input("\x1b]10;rgb:0000/0000/0000\x1b\\\x1b]11;rgb:ffff/ffff/ffff\x1b\\")
    assert terminal.board.palette.background == (0, 0, 0)  # not until the answers are all in
    terminal.handle_input("\x1b[?62;c")
    assert (terminal.board.palette.foreground, terminal.board.palette.background) == ((0, 0, 0), (255, 255, 255))
    assert child.data == ["\x1b[?997;2n"]


def test_the_venue_is_asked_for_2031_and_given_it_back(capsys):
    terminal = _terminal(XTERM)
    terminal.setup_terminal()
    assert "\x1b[?2031h" in capsys.readouterr().out
    terminal.restore_terminal()
    assert "2031r" in capsys.readouterr().out
