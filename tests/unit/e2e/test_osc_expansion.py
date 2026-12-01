"""OSC expansion: pointer shape (22), font (50), dynamic colours (13/14/17/19),
their resets (113/114/117/119), and Kitty notifications (99)."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, KITTY, XTERM
from bittty.present import FontChanged, Notification, PointerShapeChanged
from tests.unit.helpers import Recorder


def _term(model=BITTTY):
    board = Board(width=20, height=3, model=model)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


def test_osc_22_sets_the_pointer_shape():
    board, parser, _ = _term()
    parser.feed("\x1b]22;pointer\x07")
    assert board.console.pointer_shape == "pointer"


def test_osc_50_sets_and_queries_the_font():
    board, parser, transport = _term()
    parser.feed("\x1b]50;Fira Code 12\x07")
    assert board.console.font == "Fira Code 12"
    parser.feed("\x1b]50;?\x07")
    assert transport.data[-1] == "\x1b]50;Fira Code 12\x07"


def test_dynamic_colour_set_and_query_roundtrip():
    board, parser, transport = _term()
    parser.feed("\x1b]13;rgb:ffff/0000/0000\x07")  # mouse foreground = red
    parser.feed("\x1b]13;?\x07")
    assert transport.data[-1] == "\x1b]13;rgb:ffff/0000/0000\x07"


def test_unset_dynamic_colour_query_falls_back_to_text_colour():
    board, parser, transport = _term()
    parser.feed("\x1b]10;?\x07")  # text foreground
    fg = transport.data[-1]
    parser.feed("\x1b]13;?\x07")  # mouse foreground, unset -> mirrors text fg
    mouse_fg = transport.data[-1]
    # same colour value, different OSC number
    assert fg.split(";", 1)[1] == mouse_fg.split(";", 1)[1]


def test_dynamic_colour_reset():
    board, parser, transport = _term()
    parser.feed("\x1b]17;rgb:1010/2020/3030\x07")  # highlight background
    assert board.palette.roles["highlight_background"] is not None
    parser.feed("\x1b]117;\x07")  # reset it
    assert board.palette.roles["highlight_background"] is None


def test_osc_99_is_a_desktop_notification():
    board, parser, _ = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed("\x1b]99;i=1:d=0;Build finished\x07")  # kitty: metadata ; payload
    assert Notification("Build finished") in recorder.events


def _notifications(*sequences):
    board, parser, _ = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    for sequence in sequences:
        parser.feed(sequence)
    return recorder.of(Notification)


def test_osc_9_is_a_desktop_notification():
    assert _notifications("\x1b]9;Build finished\x07") == [Notification("Build finished")]


@pytest.mark.parametrize(
    "text",
    ["4;1;50", "4;0", "9;C:\\src", "12", "1;500"],  # progress, working directory, prompt start, sleep
)
def test_conemus_osc_9_commands_are_not_notifications(text):
    """ConEmu (and Windows Terminal after it) numbers its OSC 9 commands 1 to 12."""
    assert _notifications(f"\x1b]9;{text}\x07") == []


def test_osc_777_notify_is_a_notification_and_nothing_else_is():
    """VTE's OSC 777: notify ; title ; body. Fedora's shell integration sends precmd and preexec."""
    notifications = _notifications("\x1b]777;precmd\x07", "\x1b]777;preexec\x07", "\x1b]777;notify;Done;All good\x07")
    assert notifications == [Notification("Done; All good")]


@pytest.mark.parametrize(
    ("text", "shape", "blinking"),
    [
        ("CursorShape=1", "bar", True),
        ("CursorShape=2", "underline", True),
        ("CursorShape=0;BlinkingCursorEnabled=0", "block", False),
        ("BlinkingCursorEnabled=false", "block", False),
    ],
)
def test_konsoles_osc_50_sets_the_cursor_not_the_font(text, shape, blinking):
    """Konsole's OSC 50 changes the profile: the cursor's shape (0 block, 1 I-beam, 2 underline) and blink,
    each from the default (DECSCUSR 0's) unless given."""
    board, parser, _ = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed(f"\x1b[6 q\x1b]50;{text}\x07")
    assert (board.cursor.shape, board.modes.cursor_blinking, board.console.font) == (shape, blinking, "")
    assert recorder.of(FontChanged) == []


def test_on_xterm_osc_50_is_always_a_font():
    board, parser, _ = _term(XTERM)
    parser.feed("\x1b]50;CursorShape=1\x07")
    assert (board.console.font, board.cursor.shape) == ("CursorShape=1", "block")


@pytest.mark.parametrize(
    ("text", "underline"),
    [
        ("1;1", True),
        ("1;0;1;1", True),  # pairs, the last for a colour winning
        ("0;1;1;1", True),
        ("1;bg;red;brightness;255", False),  # iTerm2's tab colour
        ("1;", False),  # xterm stops at a field that is no number
        ("1", False),
    ],
)
def test_osc_6_enables_special_colours_in_pairs(text, underline):
    """xterm 407 misc.c: OSC 6 is which ; value pairs, read until one is not a number."""
    board, parser, _ = _term()
    parser.feed(f"\x1b]6;{text}\x07")
    assert board.palette.enabled["underline"] is underline


def _pointer(model=KITTY):
    board, parser, wire = _term(model)
    recorder = Recorder()
    board.display.attach(recorder)
    return board, parser, wire, recorder


def test_kittys_pointer_shapes_are_a_stack():
    """kitty: OSC 22 ; > pushes, < pops, = (or no operator) sets the top; the names are CSS's or X's."""
    board, parser, _, recorder = _pointer()
    parser.feed("\x1b]22;>wait\x1b\\\x1b]22;>hand2\x1b\\\x1b]22;<\x1b\\\x1b]22;=text\x1b\\\x1b]22;<\x1b\\")
    assert recorder.of(PointerShapeChanged) == [
        PointerShapeChanged(shape) for shape in ("wait", "pointer", "wait", "text", "")
    ]


def test_kittys_pointer_shapes_are_queried():
    """kitty: 1 or 0 for each name, whether it is a CSS name; and what three special names stand for."""
    board, parser, wire, _ = _pointer()
    parser.feed("\x1b]22;?__current__\x1b\\\x1b]22;>wait,crosshair\x1b\\")
    parser.feed("\x1b]22;?pointer,hand2,nonsense,__current__,__default__,__grabbed__\x1b\\")
    assert wire.data == ["\x1b]22;0\x1b\\", "\x1b]22;1,0,0,crosshair,text,default\x1b\\"]


def test_kittys_pointer_shapes_are_kept_for_each_screen():
    board, parser, _, recorder = _pointer()
    parser.feed("\x1b]22;>wait\x1b\\\x1b[?1049h\x1b]22;>help\x1b\\\x1b[?1049l")
    assert recorder.of(PointerShapeChanged)[-3:] == [PointerShapeChanged(s) for s in ("", "help", "wait")]


def test_kitty_keeps_sixteen_pointer_shapes_dropping_the_oldest():
    board, parser, _, recorder = _pointer()
    names = ["wait", "help"] + ["text"] * 15
    parser.feed(f"\x1b]22;>{','.join(names)}\x1b\\" + "\x1b]22;<\x1b\\" * 16)
    assert recorder.of(PointerShapeChanged)[-2:] == [PointerShapeChanged("help"), PointerShapeChanged("")]


def test_an_unknown_pointer_shape_is_ignored_by_kitty():
    board, parser, _, recorder = _pointer()
    parser.feed("\x1b]22;>wait\x1b\\\x1b]22;>nonsense\x1b\\")
    assert recorder.of(PointerShapeChanged) == [PointerShapeChanged("wait")]


def test_xterms_pointer_shape_is_a_name_with_no_operators():
    """xterm 407 (xtermSetupPointer) looks the whole text up in the X cursor font; a name not there is its I-beam."""
    board, parser, wire, recorder = _pointer(XTERM)
    parser.feed("\x1b]22;?pointer\x07\x1b]22;watch\x07\x1b[?1049h")
    assert wire.data == [] and recorder.of(PointerShapeChanged) == [
        PointerShapeChanged(s) for s in ("?pointer", "watch")
    ]
