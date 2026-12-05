"""xterm extras: title modes (XTSMTITLE/XTRMTITLE), pointer mode (XTSMPOINTER) and XTREPORTSGR.

Replies captured from xterm 407.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, LINUX, XTERM
from bittty.present import PointerModeChanged, XPropertyChanged
from tests.unit.helpers import Recorder


def _run(sequence, model=XTERM):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    return board, wire, recorder.events


# --- title modes --- #


@pytest.mark.parametrize(
    ("sequence", "reply"),
    [
        ("\x1b]2;héllo\x1b\\\x1b[21t", "\x1b]lhéllo\x1b\\"),
        ("\x1b[>1t\x1b]2;héllo\x1b\\\x1b[21t", "\x1b]l68C3A96C6C6F\x1b\\"),  # query in hex: the UTF-8 bytes
        ("\x1b[>1t\x1b]1;python\x1b\\\x1b[20t", "\x1b]L707974686F6E\x1b\\"),
        ("\x1b[>0t\x1b]2;414243\x1b\\\x1b[21t", "\x1b]lABC\x1b\\"),  # set in hex
        ("\x1b[>0t\x1b]2;414243\x1b\\\x1b]2;4142zz\x1b\\\x1b[21t", "\x1b]lABC\x1b\\"),  # bad hex: unchanged
        ("\x1b[>0;1t\x1b[>0;1T\x1b]2;414243\x1b\\\x1b[21t", "\x1b]l414243\x1b\\"),  # reset
        ("\x1b[>1t\x1b[>T\x1b]2;AB\x1b\\\x1b[21t", "\x1b]l4142\x1b\\"),  # a bare reset resets nothing
        ("\x1b[>1t\x1b[!p\x1b]2;AB\x1b\\\x1b[21t", "\x1b]l4142\x1b\\"),  # DECSTR keeps them
        ("\x1b[>1t\x1bc\x1b]2;AB\x1b\\\x1b[21t", "\x1b]lAB\x1b\\"),  # RIS does not
        ("\x1b[>3t\x1b]2;héllo\x1b\\\x1b[21t", "\x1b]lhéllo\x1b\\"),  # the UTF-8 modes change nothing here
    ],
)
def test_title_modes(sequence, reply):
    """xterm 407's, read back with XTWINOPS 20 and 21, which xterm's default disallowedWindowOps
    refuses and bittty's own model allows."""
    _, wire, _ = _run(sequence, BITTTY)
    assert wire.data == [reply]


@pytest.mark.parametrize(
    ("setup", "report"),
    [
        ("", ">0;0;0;0t"),
        ("\x1b[>1t", ">0;1;0;0t"),
        ("\x1b[>0;3t", ">1;0;0;1t"),
        ("\x1b[>0;1;2;3t\x1b[>1T", ">1;0;1;1t"),
        ("\x1b[>0;1;2;3t\x1b[>1T\x1b[>T\x1b[>9t", ">1;0;1;1t"),
    ],
)
def test_decrqss_reports_the_title_modes(setup, report):
    _, wire, _ = _run(setup + "\x1bP$q>t\x1b\\")
    assert wire.data == [f"\x1bP1$r{report}\x1b\\"]


# --- pointer mode --- #


def test_pointer_mode_goes_to_the_chrome():
    _, _, events = _run("\x1b[>2p\x1b[>p\x1b[>9p\x1b[>0p")
    assert [e.mode for e in events if isinstance(e, PointerModeChanged)] == [2, 1, 0]


# --- XTREPORTSGR --- #

CELLS = "\x1b[H\x1b[1;31mAB\x1b[0;4mC\x1b[1mD\x1b[0m"


@pytest.mark.parametrize(
    ("rectangle", "reply"),
    [
        ("1;1;1;2", "0;1;91"),  # bold red as xterm writes it, bright (boldColors)
        ("1;1;1;3", "0"),
        ("1;3;1;4", "0;4"),
        ("1;4;1;4", "0;1;4"),
        ("1;5;1;5", "0"),
        ("5;5;1;1", "0"),
    ],
)
def test_xtreportsgr_reports_what_the_cells_share(rectangle, reply):
    _, wire, _ = _run(CELLS + f"\x1b[{rectangle}#|")
    assert wire.data == [f"\x1b[{reply}m"]


def test_xtreportsgr_reports_colours_in_their_colon_forms():
    _, wire, _ = _run("\x1b[2;1H\x1b[38;5;100;48;2;1;2;3;7mE\x1b[0m\x1b[2;1;2;1#|")
    assert wire.data == ["\x1b[0;7;38:5:100;48:2::1:2:3m"]


def test_a_terminal_without_the_extras_ignores_them():
    _, wire, events = _run("\x1b[>1t\x1b]2;AB\x1b\\\x1b[>2p\x1b[1;1;1;1#|", LINUX)
    assert wire.data == [] and not [e for e in events if isinstance(e, PointerModeChanged)]


# --- the title stack, Sun's titles, and the OSC number --- #


@pytest.mark.parametrize(
    ("sequence", "reply"),
    [
        ("", "\x1b[0;10#S"),  # how many titles are pushed, and the most it keeps
        ("\x1b[22;0t\x1b[22;0t", "\x1b[2;10#S"),
        ("\x1b[22;0;3t", "\x1b[0;10#S"),  # a slot is not a push
        ("\x1b[22;0t" * 11, "\x1b[11;10#S"),  # the ring of ten overwrites, and counts on
    ],
)
def test_xttitlepos_reports_the_title_stack(sequence, reply):
    _, wire, _ = _run(sequence + "\x1b[#S")
    assert wire.data == [reply]


@pytest.mark.parametrize(
    ("sequence", "reply"),
    [
        ("\x1b]lhello\x1b\\\x1b[21t", "\x1b]lhello\x1b\\"),  # Sun's window title: XTWINOPS 21's reply sets it
        ("\x1b]Lpy\x1b\\\x1b[20t", "\x1b]Lpy\x1b\\"),  # and its icon label
        ("\x1b]2lfoo\x1b\\\x1b[21t", "\x1b]lfoo\x1b\\"),  # read where xterm reads the number
    ],
)
def test_suns_titles(sequence, reply):
    _, wire, _ = _run(sequence, BITTTY)
    assert wire.data == [reply]


def test_suns_titles_are_xterms():
    board, _, _ = _run("\x1b]lhello\x1b\\", LINUX)
    assert board.title.title != "hello"


# --- XTQALLOWED, XTQDISALLOWED and XTQALLOWABLE --- #

WINDOW_OPS = (
    "RestoreWin,MinimizeWin,SetWinPosition,SetWinSizePixels,RaiseWin,LowerWin,RefreshWin,SetWinSizeChars,"
    "MaximizeWin,FullscreenWin,GetWinState,GetWinPosition,GetWinSizePixels,GetWinSizeChars,GetScreenSizeChars,"
    "GetIconTitle,GetWinTitle,PushTitle,PopTitle,SetWinLines,ColumnMode"
)


@pytest.mark.parametrize(
    ("query", "reply"),
    [
        # every category but the paste controls: the xterm bittty is, with each op it does allowed
        ("60", "60;allowColorOps,allowFontOps,allowMouseOps,allowTcapOps,allowTitleOps,allowWindowOps"),
        # the ops xterm's resources list as disallowed, which the allowed categories override
        ("61;allowColorOps", "61;SetColor,GetColor,GetAnsiColor"),
        ("61;allowFontOps", "61;SetFont,GetFont"),
        (
            "61;allowMouseOps",
            "61;X10,Locator,VT200Click,VT200Hilite,AnyButton,AnyEvent,FocusEvent,Extended,SGR,URXVT,AlternateScroll",
        ),
        ("61;allowPasteControls", "61;NUL,EOT,ENQ,BS,ESC,DEL,STTY"),
        ("61;allowTcapOps", "61;SetTcap,GetTcap"),
        ("61;allowTitleOps", "61"),
        ("61;allowWindowOps", f"61;{WINDOW_OPS},SetXprop,GetSelection,SetSelection,GetChecksum,SetChecksum"),
        ("61;allowWinOps", f"61;{WINDOW_OPS},SetXprop,GetSelection,SetSelection,GetChecksum,SetChecksum"),
        ("61;nonsense", "61"),
        # every op a category has
        ("62;allowColorOps", "62;SetColor,GetColor,GetAnsiColor"),
        (
            "62;allowPasteControls",
            "62;NUL,SOH,STX,ETX,EOT,ENQ,ACK,BEL,BS,HT,LF,VT,FF,CR,SO,SI,DLE,DC1,DC2,DC3,DC4,NAK,SYN,ETB,CAN,EM,SUB,"
            "ESC,FS,GS,RS,US,NL,C0,DEL,STTY",
        ),
        ("62;allowWindowOps", f"62;{WINDOW_OPS},GetChecksum,SetChecksum,GetSelection,SetSelection,SetXprop"),
        ("62;allowTitleOps", "62"),
    ],
)
def test_the_allowed_ops_are_reported_as_xterm_does(query, reply):
    """Replies captured from xterm 407, run with allowFontOps, allowTcapOps and allowWindowOps."""
    _, wire, _ = _run(f"\x1b]{query}\x07\x1b]{query}\x1b\\")
    assert wire.data == [f"\x1b]{reply}\x07", f"\x1b]{reply}\x1b\\"]  # ended as the query was


def test_disallowed_and_allowable_ops_need_a_category():
    _, wire, _ = _run("\x1b]61\x07\x1b]62\x07")
    assert wire.data == []


# --- X properties --- #


def test_osc_3_sets_and_deletes_an_x_property():
    _, _, events = _run("\x1b]3;WM_NAME=hello\x07\x1b]3;WM_NAME\x07")
    assert [e for e in events if isinstance(e, XPropertyChanged)] == [
        XPropertyChanged("WM_NAME", "hello"),
        XPropertyChanged("WM_NAME", None),
    ]


# --- HP memory lock --- #


@pytest.mark.parametrize(
    ("sequence", "reply"),
    [
        ("\x1b[5;3H\x1bl\x1bP$qr\x1b\\\x1b[6n", ["\x1bP1$r5;24r\x1b\\", "\x1b[5;3R"]),  # lock above the cursor's row
        ("\x1b[5;1H\x1bl\x1bm\x1bP$qr\x1b\\", ["\x1bP1$r1;24r\x1b\\"]),  # and unlock
        ("\x1b[24;1H\x1bl\x1bP$qr\x1b\\", ["\x1bP1$r1;24r\x1b\\"]),  # no lock that leaves no region
        ("\x1b[3;10r\x1b[5;1H\x1bl\x1bP$qr\x1b\\", ["\x1bP1$r5;10r\x1b\\"]),  # the bottom margin stays
        ("\x1b[5;1H\x1bF\x1b[6n", ["\x1b[5;1R"]),  # ESC F only with hpLowerleftBugCompat, which is off
    ],
)
def test_hp_memory_lock_sets_the_top_margin(sequence, reply):
    _, wire, _ = _run(sequence)
    assert wire.data == reply


@pytest.mark.parametrize(("sgr", "reply"), [("1;31", "0;1;91"), ("1;38;5;1", "0;1;31")])
def test_bold_text_is_written_in_xterms_bold_colour(sgr, reply):
    """xterm 407 (captured): the cell keeps the brightened colour, which XTREPORTSGR reports."""
    board, wire, _ = _run(f"\x1b[2;1H\x1b[{sgr}mX\x1b[0m\x1b[2;1;2;1#|")
    assert wire.data == [f"\x1b[{reply}m"]


def test_bold_does_not_brighten_on_a_terminal_without_bold_colours():
    board, _, _ = _run("\x1b[1;31mX", BITTTY)
    assert board.blitter.current_page.get_cell(0, 0)[0].fg.value == 1
