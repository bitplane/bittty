"""S7C1T / S8C1T (and DECSCL's second parameter): how the terminal sends the controls in its replies.

With 8-bit transmission each ESC Fe introducer in a reply goes as its one-byte C1 control: CSI as
0x9B, DCS as 0x90, OSC as 0x9D, ST as 0x9C, raw bytes even in UTF-8 (xterm 407 does the same). The
answerback is the user's text, not a control, and stays as sent.

Input goes the same way: the controls the keyboard and mouse generate (cursor and function keys,
modifyOtherKeys, mouse reports, bracketed-paste markers) start with their C1 introducer. An ESC
that Alt or Meta puts in front of a character is a prefix, not an introducer, and VT52 mode has
no C1 controls. The fixtures are what xterm 407 sent for each key, click and paste.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.keyboard import KeyEvent
from bittty.keyboard import KeyModifiers as M
from bittty.model import BITTTY, VT220, XTERM
from bittty.mouse import MouseButton, MouseEvent


def _replies(sequence, model=XTERM):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(sequence.encode())
    return [part if isinstance(part, bytes) else part.encode() for part in wire.data]


@pytest.mark.parametrize(
    ("query", "seven_bit", "eight_bit"),
    [
        ("\x1b[6n", b"\x1b[1;1R", b"\x9b1;1R"),  # CPR
        ("\x1bP$qm\x1b\\", b"\x1bP1$r0m\x1b\\", b"\x901$r0m\x9c"),  # DECRQSS
        ("\x1b]10;?\x07", None, None),  # OSC colour query: compared by introducer below
    ],
)
def test_replies_follow_the_transmission_mode(query, seven_bit, eight_bit):
    seven = _replies(query)
    eight = _replies("\x1b G" + query)
    if seven_bit is None:
        assert seven[0].startswith(b"\x1b]10;") and eight[0].startswith(b"\x9d10;")
        assert seven[0][5:] == eight[0][4:]
    else:
        assert (seven, eight) == ([seven_bit], [eight_bit])


def test_s7c1t_returns_to_seven_bit():
    assert _replies("\x1b G\x1b F\x1b[6n") == [b"\x1b[1;1R"]


@pytest.mark.parametrize(("decscl", "expected"), [('\x1b[62;1"p', b"\x1b[1;1R"), ('\x1b[62;0"p', b"\x9b1;1R")])
def test_decscl_chooses_the_transmission(decscl, expected):
    assert _replies(decscl + "\x1b[6n", VT220) == [expected]


def _sent(setup, act, model=XTERM):
    board = Board(model=model)
    board.feed_host_data(f"\x1b G{setup}".encode())
    wire = MemoryConnection()
    board.host.attach(wire)
    act(board.display)
    return b"".join(part if isinstance(part, bytes) else part.encode() for part in wire.data)


def _key(*args, **kwargs):
    return lambda port: port.input_key(KeyEvent(*args, **kwargs))


def _click(port):
    port.input_mouse(MouseEvent(8, 4, "press", MouseButton.LEFT))
    port.input_mouse(MouseEvent(8, 4, "release", MouseButton.LEFT))


@pytest.mark.parametrize(
    ("setup", "act", "expected"),
    [
        ("", _key("up"), b"\x9bA"),
        ("", _key("f5"), b"\x9b15~"),
        ("", _key("f1"), b"\x8fP"),
        ("", _key("insert"), b"\x9b2~"),
        ("", _key("home"), b"\x9bH"),
        ("", _key("up", M.SHIFT), b"\x9b1;2A"),
        ("\x1b[?1h", _key("up"), b"\x8fA"),  # DECCKM: SS3
        ("\x1b=", _key("kp_enter"), b"\x8fM"),  # DECKPAM
        ("", _key("tab", M.SHIFT), b"\x9bZ"),
        ("", _key("escape"), b"\x1b"),
        ("\x1b[?1036h", _key("[", M.META, text="["), b"\x1b["),  # xterm's Meta (Mod1) ESC is a prefix
        ("", _key("up", M.ALT), b"\x9b1;3A"),
        ("\x1b[>4;2m", _key("=", M.CTRL), b"\x9b27;5;61~"),  # modifyOtherKeys
        ("\x1b[?1000h", _click, b"\x9bM ($\x9bM#($"),
        ("\x1b[?1000h\x1b[?1006h", _click, b"\x9b<0;8;4M\x9b<0;8;4m"),
        ("\x1b[?1000h\x1b[?1015h", _click, b"\x9b32;8;4M\x9b35;8;4M"),
        ("\x1b[?1000h\x1b[?1005h", _click, b"\x9bM ($\x9bM#($"),
        ("\x1b[?2004h", lambda port: port.input_paste("hi"), b"\x9b200~hi\x9b201~"),
        ("\x1b[?2l", _key("up"), b"\x1bA"),  # VT52 mode has no C1 controls
    ],
)
def test_input_follows_the_transmission_mode(setup, act, expected):
    assert _sent(setup, act) == expected


@pytest.mark.parametrize(
    ("setup", "act", "expected"),
    [
        ("\x1b[>1u", _key("escape"), b"\x9b27u"),
        ("\x1b[>24u", lambda port: port.input_text("hi"), b"\x9b0;;104:105u"),  # text with no key
        ("\x1b[?7727h", _key("escape"), b"\x8f["),  # mintty's application Escape is SS3 [
    ],
)
def test_bittty_extensions_follow_it_too(setup, act, expected):
    """No reference terminal has both these and S8C1T; bittty introduces every control it generates the same way."""
    assert _sent(setup, act, BITTTY) == expected
