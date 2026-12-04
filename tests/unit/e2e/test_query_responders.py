"""DECRQCRA rectangle checksum and XTGETTCAP termcap query responders: xterm's, kitty's and VTE's."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import GNOME, KITTY, LINUX, SCREEN, TMUX, URXVT, VT100, VT220, VT340, VT420, VT510, XTERM


def _term(width=10, height=3):
    board = Board(width=width, height=height)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


def _reply(transport):
    return "".join(transport.data)


def test_decrqcra_checksums_a_rectangle():
    board, parser, transport = _term()
    parser.feed("AB")  # cells (0,0)=A (1,0)=B
    parser.feed("\x1b[1;1;1;1;1;2*y")  # DECRQCRA pid=1, rows/cols 1..1 / 1..2
    # negated 16-bit sum of 'A'(65) + 'B'(66) = -(131) & 0xFFFF = 0xFF7D
    assert _reply(transport) == "\x1bP1!~FF7D\x1b\\"


def test_decrqcra_defaults_to_full_screen():
    board, parser, transport = _term(width=4, height=2)
    parser.feed("\x1b[1*y")  # pid=1, rectangle omitted -> whole screen (8 spaces)
    # 8 * 0x20 = 256; -(256) & 0xFFFF = 0xFF00
    assert _reply(transport) == "\x1bP1!~FF00\x1b\\"


def _query(*names):
    return "\x1bP+q" + ";".join(name.encode().hex().upper() for name in names) + "\x1b\\"


def _answer(*pairs):
    """xterm's reply: DCS 1 + r name=value;... ST, names and values in hex."""
    return "\x1bP1+r" + ";".join(f"{n.encode().hex().upper()}={v.encode().hex().upper()}" for n, v in pairs) + "\x1b\\"


def _xtgettcap(*sequences, model=XTERM):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data("".join(sequences).encode())
    return wire.data


# What xterm 407 answered, its keyboard as it comes (allowTcapOps on).
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TN", "xterm"),
        ("name", "xterm"),
        ("Co", "256"),
        ("colors", "256"),
        ("RGB", "8"),
        ("kcuu1", "\x1b[A"),
        ("ku", "\x1b[A"),
        ("khome", "\x1b[H"),
        ("kHOM", "\x1b[1;2H"),
        ("kLFT", "\x1b[1;2D"),
        ("kind", "\x1b[1;2B"),
        ("kri", "\x1b[1;2A"),
        ("kf1", "\x1bOP"),
        ("k;", "\x1b[21~"),
        ("kf13", "\x1b[25~"),
        ("kf63", "\x1b[84~"),
        ("kdch1", "\x1b[3~"),
        ("kbs", "\x7f"),
        ("kcbt", "\x1b[Z"),
        ("kent", "\r"),
        ("ka3", "\x1b[5~"),
        ("kclr", ""),  # no such key on a PC keyboard: an empty string
        ("khlp", "\x1b[28~"),
        ("kHLP", "\x1b[28;2~"),
        ("kp5", "5"),
        ("kUP3", "\x1b[1;3A"),
        ("kDN8", "\x1b[1;8B"),
        ("kDC5", "\x1b[3;5~"),
        ("kNXT5", "\x1b[6;5~"),
        ("kpADD", "+"),  # the keypad's operators, Shift held as kUP holds it, and with 3-8
        ("kpADD3", "+"),
        ("kpCMA", ","),
        ("kpDIV", "/"),
        ("kpDOT", "."),
        ("kpMUL", "*"),
        ("kpSUB", "-"),
        ("kpZRO", "0"),
        ("kpZRO5", "0"),
        ("kpSUB8", "-"),
    ],
)
def test_xtgettcap_answers_as_xterm_does(name, value):
    assert _xtgettcap(_query(name)) == [_answer((name, value))]


@pytest.mark.parametrize("name", ["kHOM2", "kADD", "Smulx", "indn", "XYZ"])
def test_xtgettcap_names_xterm_does_not_know(name):
    assert _xtgettcap(_query(name)) == ["\x1bP0+r\x1b\\"]


def test_xtgettcap_answers_several_names_in_one_reply():
    assert _xtgettcap(_query("kcuu1", "kcud1", "TN")) == [
        _answer(("kcuu1", "\x1b[A"), ("kcud1", "\x1b[B"), ("TN", "xterm"))
    ]


def test_xtgettcap_stops_at_the_first_name_it_does_not_know():
    assert _xtgettcap(_query("kcuu1", "XYZ", "kcud1")) == ["\x1bP1+r6B63757531=1B5B41;\x1b\\"]


def test_xtgettcap_answers_with_what_the_key_sends_now():
    """DECCKM and DECKPAM change the keys, and their answers."""
    assert _xtgettcap("\x1b[?1h", _query("kcuu1")) == [_answer(("kcuu1", "\x1bOA"))]
    assert _xtgettcap("\x1b=", _query("kp1", "kent")) == [_answer(("kp1", "\x1bOq"), ("kent", "\x1bOM"))]


def test_xtgettcap_keypad_operators_carry_their_modifiers_under_deckpam():
    """xterm 407, keypad application mode: kpADD is Shift-+, so ESC O 2 k."""
    names = ("kp5", "kpADD", "kpADD3", "kpCMA", "kpDIV", "kpDOT", "kpMUL", "kpSUB", "kpZRO", "kpZRO5", "kpSUB8")
    sends = ("u", "2k", "3k", "2l", "2o", "2n", "2j", "2m", "2p", "5p", "8m")
    assert _xtgettcap("\x1b=", _query(*names)) == [_answer(*((n, "\x1bO" + v) for n, v in zip(names, sends)))]


def test_xtgettcap_keys_are_not_sent_nor_echoed():
    board = Board(width=10, height=3, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(b"\x1b[12l" + _query("kp5").encode())  # SRM reset: local echo on
    assert wire.data == [_answer(("kp5", "5"))]
    assert board.blitter.current_page.get_line_text(0).strip() == ""


def _kitty(name, value=None):
    """kitty's reply to one name: 1 + r name=value with the value in lower-case hex, a flag with no
    value, 0 + r for a name it has not (terminfo.py, get_capabilities)."""
    hexed = name.encode().hex().upper()
    if value is None:
        return f"\x1bP0+r{hexed}\x1b\\"
    return f"\x1bP1+r{hexed}" + ("" if value is True else "=" + value.encode().hex()) + "\x1b\\"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TN", "xterm-kitty"),
        ("name", "xterm-kitty"),
        ("colors", "256"),
        ("Co", "256"),  # termcap's name
        ("am", True),
        ("Tc", True),
        ("xn", None),  # termcap's name for a flag, which kitty looks up only among numbers and strings
        ("kcuu1", "\x1bOA"),  # a string without parameters, its \E and octal escapes decoded
        ("ku", "\x1bOA"),
        ("bel", "^G"),  # and nothing else decoded
        ("Se", "\x1b[0\\sq"),
        ("Smulx", "\\E[4:%p1%dm"),  # with parameters, as written
        ("smxx", "\x1b[9m"),
        ("Ts", "\x1b[9m"),  # kitty's own termcap name for it
        ("Sync", "\\EP=%p1%ds\\E\\\\"),
        ("nonsense", None),
    ],
)
def test_kitty_answers_from_its_terminfo(name, value):
    assert _xtgettcap(_query(name), model=KITTY) == [_kitty(name, value)]


def test_kitty_answers_each_name_in_a_reply_of_its_own():
    assert _xtgettcap(_query("am", "nonsense", "colors"), model=KITTY) == [
        _kitty("am", True),
        _kitty("nonsense"),
        _kitty("colors", "256"),
    ]


def test_kitty_stops_at_a_name_that_is_not_hex():
    assert _xtgettcap("\x1bP+q616D;zz;616D\x1b\\", model=KITTY) == [_kitty("am", True)]


@pytest.mark.parametrize("model", [VT100, VT220, VT340, VT420, VT510, LINUX, SCREEN, TMUX, URXVT])
def test_terminals_without_xtgettcap_say_nothing(model):
    """tmux has no handler for it, screen hands it to the terminal outside, and the console, urxvt and
    DEC's terminals never had it."""
    assert _xtgettcap(_query("TN", "kcuu1"), model=model) == []


def _vte(*pairs):
    """VTE's reply: every name it has a value for, as sent, in one DCS 1 + r; with none, DCS 0 + r."""
    if not pairs:
        return "\x1bP0+r\x1b\\"
    return "\x1bP1+r" + ";".join(f"{n}={v.encode().hex().upper()}" for n, v in pairs) + "\x1b\\"


def _hex(name):
    return name.encode().hex().upper()


@pytest.mark.parametrize(
    ("names", "answered"),
    [
        (["TN"], [("TN", "xterm-256color")]),  # whatever TERM says
        (["name", "Co", "colors", "RGB"], [("name", "xterm-256color"), ("Co", "256"), ("colors", "256"), ("RGB", "8")]),
        (["kcuu1", "Smulx", "kf1"], [("kcuu1", "\x1b[A"), ("kf1", "\x1bOP")]),  # past a name it does not know
        (["kf36", "kf63", "kclr", "kund"], []),  # keys that send nothing are left out
        (["Smulx"], []),
    ],
)
def test_vte_answers_the_names_it_knows_and_skips_the_rest(names, answered):
    """VTE's vteseq.cc, XTERM_RQTCAP: one reply, names it has no value for left out."""
    reply = _vte(*((_hex(name), value) for name, value in answered))
    assert _xtgettcap(_query(*names), model=GNOME) == [reply]


def test_vte_skips_a_name_that_is_not_hex_and_echoes_names_as_sent():
    assert _xtgettcap("\x1bP+qzz;544e;e4\x1b\\", model=GNOME) == [_vte(("544e", "xterm-256color"))]
