"""DECRQCRA rectangle checksum and XTGETTCAP termcap query responders."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import XTERM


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


def test_xtgettcap_keys_are_not_sent_nor_echoed():
    board = Board(width=10, height=3, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(b"\x1b[12l" + _query("kp5").encode())  # SRM reset: local echo on
    assert wire.data == [_answer(("kp5", "5"))]
    assert board.blitter.current_page.get_line_text(0).strip() == ""
