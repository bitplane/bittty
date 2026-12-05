"""rxvt-unicode as its source (9.31) has it: command.C, screen.C and rxvt.h."""

import pytest

from bittty import Board, KeyEvent, MemoryConnection, MouseButton, MouseEvent
from bittty.model import URXVT, XTERM
from bittty.present import TitleChanged
from bittty.style import Color, Style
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
