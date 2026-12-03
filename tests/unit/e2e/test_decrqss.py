"""DECRQSS (DCS $q ... ST): reporting the current setting back to the host."""

import pytest

from bittty import Board, MemoryConnection, MemoryPrinter
from bittty.model import VT510, XTERM


def _driver(model=None):
    board = Board(width=80, height=24, model=model)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board.parser, transport


def test_decrqss_reports_current_sgr():
    parser, transport = _driver()
    parser.feed("\x1b[1;31m")  # bold, red
    parser.feed("\x1bP$qm\x1b\\")  # DECRQSS for SGR
    assert transport.data == ["\x1bP1$r0;1;31m\x1b\\"]


def test_decrqss_reports_default_sgr_as_zero():
    parser, transport = _driver()
    parser.feed("\x1bP$qm\x1b\\")
    assert transport.data == ["\x1bP1$r0m\x1b\\"]


def test_decrqss_reports_scroll_region():
    parser, transport = _driver()
    parser.feed("\x1b[3;20r")  # DECSTBM
    parser.feed("\x1bP$qr\x1b\\")
    assert transport.data == ["\x1bP1$r3;20r\x1b\\"]


def test_decrqss_reports_cursor_style():
    parser, transport = _driver()
    parser.feed("\x1b[4 q")  # steady underline
    parser.feed("\x1bP$q q\x1b\\")
    assert transport.data == ["\x1bP1$r4 q\x1b\\"]


def test_decrqss_unsupported_request_reports_invalid():
    """xterm 407 (captured) and kitty answer with no setting, not the request."""
    parser, transport = _driver()
    parser.feed("\x1bP$qZ\x1b\\")  # not a setting we can report
    assert transport.data == ["\x1bP0$r\x1b\\"]


def test_vt510_printer_settings_use_dec_framing_and_restorable_payloads():
    parser, transport = _driver(VT510)
    parser.feed("\x1b[2$s\x1b[3)p\x1b[850*p\x1b[2;1*u\x1b[3;7*r")
    for request in ("$s", ")p", "*p", "*u", "*r", "+w"):
        parser.feed(f"\x1bP$q{request}\x1b\\")

    assert transport.data == [
        "\x1bP0$r2$s\x1b\\",
        "\x1bP0$r3)p\x1b\\",
        "\x1bP0$r850*p\x1b\\",
        "\x1bP0$r2;1*u\x1b\\",
        "\x1bP0$r1;6*r\x1b\\",  # the host line's settings come first
        "\x1bP0$r2;6*r\x1b\\",
        "\x1bP0$r3;7*r\x1b\\",
        "\x1bP0$r1;1;1;1+w\x1b\\",
        "\x1bP0$r2;1;1;1+w\x1b\\",
    ]


def test_flow_control_decrqss_emits_transmit_then_receive():
    parser, transport = _driver(VT510)
    parser.feed("\x1b[2;1;4;1*s\x1b[2;2;2;1*s")
    parser.feed("\x1bP$q*s\x1b\\")
    assert transport.data == [
        "\x1bP0$r1;1;4;1*s\x1b\\",  # the host line's settings come first
        "\x1bP0$r1;2;1;1*s\x1b\\",
        "\x1bP0$r2;1;4;1*s\x1b\\",
        "\x1bP0$r2;2;2;1*s\x1b\\",
    ]


def test_vt510_decrqss_uses_dec_validity_for_existing_and_invalid_settings():
    parser, transport = _driver(VT510)
    parser.feed("\x1bP$qm\x1b\\\x1bP$qZ\x1b\\")
    assert transport.data == ["\x1bP0$r0m\x1b\\", "\x1bP1$r\x1b\\"]


def test_non_configurable_model_does_not_expose_attached_configuration():
    parser, transport = _driver(XTERM)
    parser.sink.printer.attach(MemoryPrinter())
    parser.feed("\x1bP$q$s\x1b\\")
    assert transport.data == ["\x1bP0$r\x1b\\"]


@pytest.mark.parametrize(
    ("setup", "setting", "reply"),
    [
        ("\x1b[?69h\x1b[5;40s", "s", "5;40s"),  # DECSLRM
        ("", "s", "1;80s"),  # reported even with margin mode off
        ("", "t", "24t"),  # DECSLPP
        ("", "*|", "24*|"),  # DECSNLS
        ("", "$|", "80$|"),  # DECSCPP
        ('\x1b[1"q', '"q', '1"q'),  # DECSCA
        ('\x1b[1"q\x1b[2"q', '"q', '0"q'),
        ("", "*x", "0*x"),  # DECSACE powers on as stream
        ("\x1b[2*x", "*x", "2*x"),
        ('\x1b[63;1"p', '"p', '63;1"p'),  # DECSCL: 7-bit controls
    ],
)
def test_decrqss_reports_settings_as_xterm_does(setup, setting, reply):
    """Replies captured from xterm 407 (80x24)."""
    parser, transport = _driver()
    parser.feed(setup)
    parser.feed(f"\x1bP$q{setting}\x1b\\")
    assert transport.data == [f"\x1bP1$r{reply}\x1b\\"]


@pytest.mark.parametrize(
    ("decscl", "reply"), [('\x1b[62"p', b'\x901$r62;0"p\x9c'), ('\x1b[63;2"p', b'\x901$r63;0"p\x9c')]
)
def test_decscl_selecting_eight_bit_controls_answers_in_them(decscl, reply):
    """A bare level (or Ps2 = 0 or 2) selects 8-bit controls, so the DECRQSS reply comes back as
    DCS ... ST in single bytes, as xterm 407 sends it (raw C1 even in UTF-8 mode)."""
    parser, transport = _driver()
    parser.feed(decscl)
    parser.feed('\x1bP$q"p\x1b\\')
    assert transport.data == [reply]


@pytest.mark.parametrize(
    ("sgr", "reply"),
    [
        ("1", "0;1m"),
        ("6", "0;5m"),
        ("38;5;9", "0;91m"),
        ("48;5;9", "0;101m"),
        ("38;5;16", "0;38:5:16m"),
        ("38;2;1;2;3", "0;38:2::1:2:3m"),
        ("38:2::1:2:3", "0;38:2::1:2:3m"),
        ("38:2:1:2:3", "0;38:2::1:2:3m"),  # no colour-space field
        ("38:2:0:1:2:3", "0;38:2::1:2:3m"),
        ("48:2::1:2:3", "0;48:2::1:2:3m"),
        ("38:2::1:2:3;48:5:7", "0;38:2::1:2:3;47m"),
        ("38;2;1;2;3;4", "0;4;38:2::1:2:3m"),  # RGB takes exactly three
        ("38;2;1;2", "0;38:2::1:2:0m"),  # missing components are 0
        ("38:2:::1:2", "0;38:2::0:1:2m"),  # so are empty colon arguments
        ("38;5;;1", "0;1m"),  # but an empty semicolon argument voids the colour it belongs to
        ("38;2;;1;2;3", "0;3m"),
        ("48;2;1;;", "0m"),
        ("38;5", "0;30m"),
        ("38:5:", "0;30m"),
        ("38:5", "0m"),
        ("38:2", "0m"),
        ("38:2::300:2:3", "0m"),  # out of range: ignored
        ("38;5;300", "0m"),
        ("31;39", "0m"),
        ("59", "0m"),
        ("4;24", "0m"),
    ],
)
def test_decrqss_reports_sgr_as_xterm_does(sgr, reply):
    """Replies captured from xterm 407."""
    parser, transport = _driver()
    parser.feed(f"\x1b[{sgr}m\x1bP$qm\x1b\\")
    assert transport.data == [f"\x1bP1$r{reply}\x1b\\"]


@pytest.mark.parametrize("sgr", ["38;5;;1", "38;2;;1;2;3", "38;5;<", "38:5:x", "48;2;1;;"])
def test_malformed_colour_arguments_do_not_raise(sgr):
    parser, transport = _driver()
    parser.feed(f"\x1b[{sgr}m\x1bP$qm\x1b\\")
    assert transport.data[0].startswith("\x1bP1$r")


def test_sgr_4_is_a_single_underline_again():
    """4 means 4:1 (kitty), so it replaces a curly underline rather than keeping its style."""
    parser, transport = _driver()
    parser.feed("\x1b[4:3m\x1b[4m\x1bP$qm\x1b\\")
    assert transport.data == ["\x1bP1$r0;4m\x1b\\"]


@pytest.mark.parametrize(
    ("setup", "asked", "reply"),
    [
        ("", ">4m", "\x1bP1$r>4;0m\x1b\\"),  # XTQMODKEYS by DECRQSS
        ("", ">7m", "\x1bP1$r>7;0m\x1b\\"),
        ("", ">1;2m", "\x1bP1$r>1;2m\x1b\\"),  # the first number is the resource
        ("\x1b[>1n", ">1m", "\x1bP1$r>1;-1m\x1b\\"),  # a disabled one as it is
        ("", ">1f", "\x1bP1$r>1;0m\x1b\\"),  # XTQFMTKEYS, answered with m as xterm does
        ("\x1b[>4;1f", ">4f", "\x1bP1$r>4;1m\x1b\\"),
        ("", ">5m", "\x1bP0$r\x1b\\"),  # modifyStringKeys is not among them
        ("", ">8m", "\x1bP0$r\x1b\\"),
        ("", ">m", "\x1bP0$r\x1b\\"),
    ],
)
def test_decrqss_reports_the_key_resources(setup, asked, reply):
    """Replies captured from xterm 407."""
    board = Board(model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f"{setup}\x1bP$q{asked}\x1b\\".encode())
    assert wire.data == [reply]


@pytest.mark.parametrize(
    ("sgr", "reply"),
    [
        ("1;31", "0;1;91"),  # bold brightens the eight colours of SGR 30-37 (boldColors)
        ("31;1", "0;1;91"),
        ("1;30", "0;1;90"),
        ("1;37", "0;1;97"),
        ("1;91", "0;1;91"),
        ("1;31m\x1b[22", "0;31"),  # and not bold, they are themselves again
        ("1;38;5;1", "0;1;31"),  # not one chosen by number (sgr_38_xcolors)
        ("1;38:5:1", "0;1;31"),
        ("38;5;1m\x1b[1", "0;1;31"),
        ("1;31m\x1b[38;5;2", "0;1;32"),
        ("1;38;5;1m\x1b[31", "0;1;91"),  # until 30-37 choose it again
        ("1;38;2;255;0;0", "0;1;38:2::255:0:0"),
        ("2;31", "0;2;31"),  # faint is not bold
        ("1;41", "0;1;41"),  # nor is the background brightened
        ("1;31m\x1b[#{\x1b[0m\x1b[#}", "0;1;91"),
        ("31m\x1b[30#{\x1b[1m\x1b[#}", "0;1;91"),
    ],
)
def test_decrqss_reports_xterms_bold_colour(sgr, reply):
    """Replies captured from xterm 407: setExtendedFG keeps colours 0-7 as 8-15 while bold."""
    board = Board(model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f"\x1b[0m\x1b[{sgr}m\x1bP$qm\x1b\\".encode())
    assert wire.data == [f"\x1bP1$r{reply}m\x1b\\"]


def test_a_saved_cursor_keeps_how_its_colour_was_chosen():
    board = Board(model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(b"\x1b[1;38;5;1m\x1b7\x1b[0;31m\x1b8\x1bP$qm\x1b\\\x1b[22;1m\x1bP$qm\x1b\\")
    assert wire.data == ["\x1bP1$r0;1;31m\x1b\\", "\x1bP1$r0;1;31m\x1b\\"]


def test_decrqss_reports_superscript_and_subscript_after_overline():
    """mintty's order: ... 53, 73, 74."""
    parser, transport = _driver()
    parser.feed("\x1b[74;53;73m\x1bP$qm\x1b\\")
    assert transport.data == ["\x1bP1$r0;53;73;74m\x1b\\"]
