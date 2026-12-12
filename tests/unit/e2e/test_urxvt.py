"""rxvt-unicode as its source (9.31) has it: command.C, screen.C and rxvt.h."""

import pytest

from bittty import Board, KeyEvent, MemoryConnection, MouseButton, MouseEvent, TerminalCaps
from bittty.model import URXVT, XTERM
from bittty.colour.palette import format_rgb
from bittty.present import FontChanged, ScrollbackCleared, TitleChanged, ViewScrollRequest
from bittty.style import Color, Style
from bittty.terminals import Terminal
from bittty.terminals.colors import in_palette
from bittty.terminals.scrollback import MemoryScrollback
from tests.unit.helpers import Recorder

E = "\x1b"


def _run(text, model=URXVT):
    board = Board(width=20, height=6, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(text.encode())
    return board, wire, recorder


def _row(board, row=0):
    return board.blitter.current_page.get_line_text(row).rstrip()


def _ink(board, text):
    board.feed_host_data(text.encode() + b"X")
    return board.blitter.current_page.get_cell(0, 0)[0]


@pytest.mark.parametrize(
    ("sgr", "fg", "bg"),
    [
        ("1;31", 9, None),  # bold brightens the foreground's 0-7 (rxvt.h, fgcolor_of)
        ("1;38;5;2", 10, None),  # however it was chosen
        ("5;42", None, 10),  # and blink the background's (bgcolor_of)
        ("1;5;33;44", 11, 12),
        ("1;91", 9, None),  # bright already
        ("31", 1, None),
    ],
)
def test_bold_and_blink_brighten_the_eight_colours(sgr, fg, bg):
    board, _, _ = _run("")
    cell = _ink(board, f"{E}[{sgr}m")
    assert (cell.fg and cell.fg.value, cell.bg and cell.bg.value) == (fg, bg)


def test_secondary_device_attributes():
    _, wire, _ = _run(E + "[>c")
    assert wire.data == [E + "[>85;95;0c"]


def test_decstr_resets_the_modes_urxvt_lists():
    """command.C: after the soft reset, ?7 and ?25 set, ?1 3 4 5 6 9 66 1000 1001 1005 1006 1015 1049 reset."""
    modes = (1, 5, 66, 1000, 1006, 1049, 7)
    board, wire, _ = _run(E + "[?1;5;66;1000;1006;1049h" + E + "[?7l" + E + "[!p")
    board.feed_host_data("".join(f"{E}[?{mode}$p" for mode in modes).encode())
    assert wire.data == [E + f"[?{mode};{2 if mode != 7 else 1}$y" for mode in modes]


@pytest.mark.parametrize(
    ("modes", "report"),
    [
        ("?1006h" + E + "[?1015h", E + "[<0;3;2M"),  # SGR whenever 1006 is set
        ("?1015;1006h" + E + "[?1006l", E + "[32;3;2M"),  # then 1015
        ("?1015;1005h" + E + "[?1005l", E + "[32;3;2M"),  # resetting one leaves the others
        ("?1006h" + E + "[?1006l", E + '[M #"'),  # none: legacy
    ],
)
def test_mouse_encodings_are_three_bits(modes, report):
    """command.C, mouse_report: SGR if 1006 is set, else 1015, else 1005; each resets alone."""
    board, wire, _ = _run(E + "[?1000h" + E + "[" + modes)
    board.display.input_mouse(MouseEvent(3, 2, "press", MouseButton.LEFT))
    assert wire.text == report


def test_c1_code_points_are_dropped():
    """Without --enable-8bitctrls, U+0080-U+009F do nothing (process_nonprinting): U+009B is no CSI."""
    board, _, _ = _run("a\x9b2Jb\x84c")
    assert _row(board) == "a2Jbc"


@pytest.mark.parametrize(
    ("text", "title", "row"),
    [
        (E + "]2;ab\x07after", "ab", "after"),
        (E + "]2;ab\x0ecd\x07after", None, "cdafter"),  # another control abandons the OSC, taken with it
        (E + "]2;ab" + E + "Dcd\x07", None, "cd"),  # as does ESC and anything but \, which it takes
        (E + "]2;ab\x9cafter", "ab", "after"),  # 0x9C is ST
    ],
)
def test_oscs_end_as_get_to_st_ends_them(text, title, row):
    board, _, recorder = _run(text)
    titles = recorder.of(TitleChanged)
    assert (titles[-1].title if titles else None, _row(board)) == (title, row)


def test_lnm_changes_only_what_return_sends():
    """command.C: PrivMode_LFNL makes Return CR LF; a line feed from the host never returns the carriage."""
    board, wire, _ = _run("ab" + E + "[20h\ncd")
    assert (_row(board), _row(board, 1)) == ("ab", "  cd")
    board.display.input_key(KeyEvent("enter"))
    assert wire.data == ["\r\n"]


def test_return_sends_cr_lf_under_lnm_in_xterm_too():
    board, wire, _ = _run(E + "[20h", XTERM)
    board.display.input_key(KeyEvent("enter"))
    assert wire.data == ["\r\n"]


def test_cursor_report_ignores_origin_mode():
    """screen.C, scr_report_position: the row and column on the screen."""
    _, wire, _ = _run(E + "[3;6r" + E + "[?6h" + E + "[2;3H" + E + "[6n")
    assert wire.data == [E + "[4;3R"]


def test_enq_answers_as_a_vt100():
    """command.h, VT100_ANS: with no answerbackString set, ENQ answers ESC [ ? 1 ; 2 c."""
    _, wire, _ = _run("\x05")
    assert wire.data == [E + "[?1;2c"]


@pytest.mark.parametrize(
    ("text", "row"),
    [
        ("abcdef" + E + "[1;3H" + E + "[3K", "ab"),  # EL 3 erases to the right, as EL 0
        ("x" * 20 + E + "[3K", "x" * 20),  # but not while a wrap is pending (screen.C, scr_erase_line)
        (E + "[5g\tA", "                   A"),  # TBC 5 clears every stop, as 3 does
    ],
)
def test_erasing_and_tab_clearing(text, row):
    board, _, _ = _run(text)
    assert _row(board) == row


def test_osc_702_answers_the_version():
    """command.C, URxvt_version: the name, argv[0]'s (urxvt), and the major and first minor digit,
    then the request's terminator: for ESC \\, its ESC alone."""
    _, wire, _ = _run(E + "]702;?\x07" + E + "]702;?" + E + "\\")
    assert wire.data == [E + "]702;rxvt-unicode;urxvt;9;3\x07", E + "]702;rxvt-unicode;urxvt;9;3" + E]


def test_title_reports_are_empty_and_end_in_an_8_bit_st():
    """process_window_ops: the label and title only with insecure on, and \\234 to end them,
    a byte whatever the locale (tt_printf)."""
    _, wire, _ = _run(E + "]0;secret\x07" + E + "[20t" + E + "[21t")
    assert wire.data == [b"\x1b]L\x9c", b"\x1b]l\x9c"]


def test_decreqtparm_reports_a_fixed_line():
    """CSI_78: 128 for both speeds, past the VT100's 19200, whatever the line; Ps above 1 is not asked."""
    _, wire, _ = _run(E + "[x" + E + "[1x" + E + "[2x")
    assert wire.data == [E + "[2;1;1;128;128;1;0x", E + "[3;1;1;128;128;1;0x"]


@pytest.mark.parametrize(
    ("sgr", "style"),
    [
        ("1;21", Style(bold=False)),  # 21 is bold off, as 22 is
        ("5;26", Style(blink=False)),  # 26 is blink off, as 25 is
        ("6", Style(blink=True)),  # rapid blink is the one blink
        ("1;22", Style(bold=False)),  # with no faint, 22 leaves it be
        ("2", Style()),  # no faint, concealed, crossed-out or overlined text
        ("8", Style()),
        ("9", Style()),
        ("53", Style()),
        ("58;5;1", Style(blink=True, bold=True)),  # no underline colour: 58 is nothing, and 5 and 1 are themselves
        ("4:3", Style(bg=Color("indexed", 3))),  # the parser skips ':', so this is 43
        ("38:5:1", Style()),  # 3851
        ("1;;4", Style(underline=True)),  # an empty parameter is 0
        ("1;0;31", Style(fg=Color("indexed", 1))),
        ("38;5;100", Style(fg=Color("indexed", 100, by_number=True))),
        ("48;2;1;2;3", Style(bg=Color("rgb", (1, 2, 3)))),
        ("38;5", Style(blink=True)),  # too few to be a colour: 38 is nothing, and 5 is blink
        ("91;101", Style(fg=Color("indexed", 9), bg=Color("indexed", 9))),
    ],
)
def test_sgr_is_process_sgr_modes(sgr, style):
    board, _, _ = _run(E + f"[{sgr}m")
    assert board.style.current == style


def test_osc_702_ends_with_an_8_bit_st_as_a_byte():
    _, wire, _ = _run(E + "]702;?\x9c")
    assert wire.data == [b"\x1b]702;rxvt-unicode;urxvt;9;3\x9c"]


# --- OSC 704, 706, 707 and 708: the italic, bold, underline and border colours --- #


def test_an_unset_colour_answers_nothing_opaque():
    """process_color_seq: the pixel of a colour never set is the zeroed one, and an Xft colour not
    opaque answers as rgba."""
    _, wire, _ = _run(E + "]706;?\x07")
    assert wire.data == [E + "]706;rgba:0000/0000/0000/0000\x07"]


def test_a_colour_set_answers_as_rgb_ending_as_asked():
    _, wire, _ = _run(E + "]706;#ff8000\x07" + E + "]706;?" + E + "\\")
    assert wire.data == [E + "]706;rgb:ffff/8080/0000" + E]


def test_the_border_is_the_background_until_set():
    board, wire, _ = _run(E + "]708;?\x07")
    background = board.palette.colour("background")
    assert wire.data == [E + f"]708;{format_rgb(background)}\x07"]


def test_a_number_up_to_15_is_that_colour_as_it_is_now():
    """set_window_color: 0-7 and 8-15 alias the colour's own setting, which a later OSC 4 leaves be."""
    board, wire, _ = _run(E + "]704;9\x07")
    nine = board.palette.colors[9]
    board.feed_host_data((E + "]4;9;#010203\x07" + E + "]704;?\x07").encode())
    assert wire.data == [E + f"]704;{format_rgb(nine)}\x07"]


def test_an_empty_colour_changes_nothing():
    _, wire, _ = _run(E + "]707;#ffffff\x07" + E + "]707;\x07" + E + "]707;?\x07")
    assert wire.data == [E + "]707;rgb:ffff/ffff/ffff\x07"]


@pytest.mark.parametrize("osc", ["704", "10", "4;1"])
def test_a_colour_it_cannot_read_is_pink(osc):
    """rxvt_color::set: what XParseColor cannot read is pink, for every colour set_window_color sets."""
    _, wire, _ = _run(E + f"]{osc};nosuch\x07" + E + f"]{osc};?\x07")
    assert wire.data == [E + f"]{osc};rgb:ffff/6969/b4b4\x07"]


def test_a_number_up_to_15_is_that_colour_in_osc_4_and_10_too():
    board, wire, _ = _run(E + "]4;1;12\x07" + E + "]10;3\x07" + E + "]4;1;?\x07" + E + "]10;?\x07")
    twelve, three = board.palette.colors[12], board.palette.colors[3]
    assert wire.data == [E + f"]4;1;{format_rgb(twelve)}\x07", E + f"]10;{format_rgb(three)}\x07"]


def test_osc_4_passes_an_empty_colour_by():
    """XTerm_Color: set_window_color ignores an empty spec, and the pairs go on, where xterm's end."""
    board, _, _ = _run(E + "]4;1;;2;#010203\x07")
    assert board.palette.colors[2] == (1, 2, 3)


def test_osc_4_has_no_special_colours():
    """XTerm_Color: 0 to 255 (maxTermCOLOR), and the first number past them ends the pairs."""
    board, _, _ = _run(E + "]4;256;#010203;1;#010203\x07")
    assert board.palette.roles["bold"] is None and board.palette.colors[1] != (1, 2, 3)


@pytest.mark.parametrize(("osc", "role"), [("39", "foreground"), ("49", "background")])
def test_osc_39_and_49_are_the_text_colours(osc, role):
    """Rxvt_restoreFG and Rxvt_restoreBG: process_color_seq on the text's colours, answered by their number."""
    board, wire, _ = _run(E + f"]{osc};#010203\x07" + E + f"]{osc};?\x07")
    assert board.palette.colour(role) == (1, 2, 3)
    assert wire.data == [E + f"]{osc};rgb:0101/0202/0303\x07"]


# --- OSC 776, the cell; OSC 701, the locale --- #


def test_osc_776_answers_the_cell_and_its_baseline():
    board, wire, _ = _run("")
    board.caps = TerminalCaps(cell_px=(9, 18), cell_baseline=14)
    board.feed_host_data((E + "]776;?" + E + "\\" + E + "]776;x\x07").encode())
    assert wire.data == [E + "]776;9;18;14" + E]


def test_osc_776_answers_0_for_what_the_chrome_has_not_said():
    _, wire, _ = _run(E + "]776;?\x07")
    assert wire.data == [E + "]776;0;0;0\x07"]


def test_osc_701_is_answered_with_no_locale():
    """Without its insecure option urxvt answers with an empty name."""
    _, wire, _ = _run(E + "]701;?\x07")
    assert wire.data == [E + "]701;\x07"]


def test_a_byte_that_is_not_utf8_is_latin1():
    """next_char: what mbrtowc cannot read is the byte's own character, not U+FFFD."""
    board, _, _ = _run("")
    board.feed_host_data(b"\xe9\xc3\xa9\xe2\x82x")
    assert _row(board) == "\xe9\xe9\xe2x"  # U+0082 is a C1 control, which it drops


@pytest.mark.parametrize(
    ("locale", "data", "text"),
    [
        ("en_US.ISO-8859-1", b"\xe9\xc3\xa9", "\xe9\xc3\xa9"),
        ("ja_JP.eucJP", b"\xa4\xa2", "\u3042"),
        ("C", b"\xe9\xc3\xa9", "\xe9\xc3\xa9"),  # ASCII: each byte past it as Latin-1
        ("en_US", b"\xe9\xc3\xa9", "\xe9\xc3\xa9"),  # no codeset named: C's, here
        ("xx_XX.NOSUCH", b"\xe9\xc3\xa9", "\xe9\xc3\xa9"),  # no such locale: C
        ("C.UTF-8", b"\xe9\xc3\xa9", "\xe9\xe9"),
        ("", b"\xc3\xa9", "\xe9"),  # the locale it started in
    ],
)
def test_osc_701_reads_the_characters_in_the_locale(locale, data, text):
    board, _, _ = _run(E + "]701;en_US.ISO-8859-1\x07" + E + f"]701;{locale}\x07")
    board.feed_host_data(data)
    assert _row(board) == text


@pytest.mark.parametrize(
    ("sgr", "colour"),
    [
        ("1", "bold"),
        ("1;44", "bold"),  # whatever the background: only the foreground has to be the default
        ("1;3", "bold"),  # bold's first, then italic's, then underline's
        ("3;4", "italic"),
        ("4", "underline"),
        ("5", None),  # no colour for blink
        ("1;31", None),  # a foreground of its own
    ],
)
def test_text_with_the_default_foreground_is_drawn_in_its_attributes_colour(sgr, colour):
    """scr_refresh: once set, a colour draws bold, italic or underlined text whose foreground is
    the default; xterm's needs OSC 6, and no background of its own either."""
    colours = {"bold": (1, 0, 0), "italic": (0, 1, 0), "underline": (0, 0, 1)}
    board, _, _ = _run("".join(f"{E}]{n};#{bytes(colours[role]).hex()}\x07" for n, role in _ROLES.items()))
    style = _ink(board, E + f"[{sgr}m")
    drawn = in_palette(style, board.palette).fg
    expected = colours[colour] if colour else in_palette(Style(fg=style.fg), board.palette).fg.value
    assert drawn == Color("rgb", expected)


_ROLES = {706: "bold", 704: "italic", 707: "underline"}


def test_an_attribute_without_its_colour_is_drawn_as_the_next_that_has_one():
    board, _, _ = _run(E + "]707;#0000ff\x07")
    assert in_palette(_ink(board, E + "[3;4m"), board.palette).fg == Color("rgb", (0, 0, 255))


# --- OSC 710 to 713: the fonts, OSC 50 being 710 --- #


@pytest.mark.parametrize(
    ("number", "style"), [(50, "normal"), (710, "normal"), (711, "bold"), (712, "italic"), (713, "bold italic")]
)
def test_each_font_is_set_and_its_name_kept_secret(number, style):
    """URxvt_font: a query answers the name only with insecure on; empty, with the number asked by."""
    _, wire, recorder = _run(E + f"]{number};xft:Mono\x07" + E + f"]{number};?\x07")
    assert recorder.of(FontChanged) == [FontChanged("xft:Mono", style)]
    assert wire.data == [E + f"]{number};\x07"]


# --- OSC 720 and 721: the view up and down, and 0 erasing the saved lines --- #


@pytest.mark.parametrize(
    ("command", "rows"),
    [("720;5", -5), ("721;3", 3), ("720; -2", 2), ("721;4x", 4)],  # atoi's
)
def test_the_view_moves(command, rows):
    _, _, recorder = _run(E + f"]{command}\x07")
    assert recorder.of(ViewScrollRequest) == [ViewScrollRequest(rows)]


@pytest.mark.parametrize("command", ["720;0", "721;", "720;x"])
def test_no_lines_erase_the_saved_lines(command):
    board = Board(width=20, height=6, model=URXVT)
    board.host.attach(MemoryConnection())
    recorder = Recorder(keeps_scrollback=True)
    board.display.attach(recorder)
    board.feed_host_data((E + f"]{command}\x07").encode())
    assert recorder.of(ScrollbackCleared) == [ScrollbackCleared()]
    assert recorder.of(ViewScrollRequest) == []


def test_a_terminal_moves_its_view_back_into_history():
    board = Board(width=10, height=3, model=URXVT)
    board.host.attach(MemoryConnection())
    terminal = Terminal(board, MemoryScrollback())
    terminal.attach()
    board.feed_host_data(b"1\r\n2\r\n3\r\n4\r\n5\r\n6" + (E + "]720;2\x07").encode())
    assert terminal.view_offset() == 2
    board.feed_host_data((E + "]721;1\x07").encode())
    assert terminal.view_offset() == 1


def test_osc_4_answers_end_as_urxvts_do():
    _, wire, _ = _run(E + "]4;1;?" + E + "\\")
    assert wire.data[0].endswith("0000" + E)


def test_xterm_has_none_of_them():
    _, wire, recorder = _run(E + "]706;?\x07" + E + "]711;?\x07" + E + "]720;5\x07", model=XTERM)
    assert wire.data == [] and recorder.of(ViewScrollRequest) == [] and recorder.of(FontChanged) == []


def test_erasing_the_saved_lines_leaves_a_wrap_pending():
    board, _, _ = _run("x" * 20 + E + "]720;0\x07" + "y")
    assert (_row(board, 0), _row(board, 1)) == ("x" * 20, "y")
