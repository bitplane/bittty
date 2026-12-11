"""ENQ answerback, ECMA-48 SL/SR panning, and the DEC bell volumes."""

import pytest

from bittty import Board, KeyEvent, MemoryConnection
from bittty.model import VT220, VT510, XTERM
from bittty.present import Bell
from tests.unit.helpers import Recorder


def _term():
    board = Board(width=10, height=3)
    return board, board.parser


def test_enq_transmits_the_answerback_string():
    board, parser = _term()
    transport = MemoryConnection()
    board.host.attach(transport)
    board.console.answerback.set_up("bittty")

    parser.feed("\x05")  # ENQ
    assert "".join(transport.data) == "bittty"


def test_enq_sends_nothing_when_unset():
    board, parser = _term()
    transport = MemoryConnection()
    board.host.attach(transport)

    parser.feed("\x05")  # ENQ with the default empty answerback
    assert transport.data == []


def _answerback(model, data, answerback=""):
    board = Board(width=10, height=3, model=model)
    board.console.answerback.set_up(answerback)  # Set-Up's, saved
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(data.encode())
    return "".join(wire.data)


@pytest.mark.parametrize(
    ("declans", "sent"),
    [
        ("\x1bP1v626974747479\x1b\\", "bittty"),  # hex pairs
        ("\x1bP1v4f6B\x1b\\", "Ok"),  # either case
        ("\x1bP1v\x1b\\", ""),  # no message at all
        ("\x1bP1v" + "41" * 30 + "\x1b\\", "A" * 30),  # 30 characters at most
        ("\x1bP1v" + "41" * 31 + "\x1b\\", "saved"),  # more is ignored
        ("\x1bP2v41\x1b\\", "saved"),  # "ignored if any number other than 1 is specified"
        ("\x1bPv41\x1b\\", "saved"),
        ("\x1bP1v4\x1b\\", "saved"),  # not hex pairs
        ("\x1bP1v4G\x1b\\", "saved"),
    ],
)
def test_declans_loads_the_answerback_message(declans, sent):
    """DCS 1 v D...D ST (VT510 RM): from 0 to 30 characters, as hex pairs."""
    assert _answerback(VT510, declans + "\x05", "saved") == sent


def test_ris_recalls_the_saved_answerback_and_decstr_keeps_the_loaded_one():
    """RIS "replaces all set-up features with their saved settings", sending XOFF and XON."""
    loaded = "\x1bP1v4F4B\x1b\\"
    assert _answerback(VT510, loaded + "\x1b[!p\x05\x1bc\x05", "saved") == "OK\x13\x11saved"


@pytest.mark.parametrize("model", [VT220, XTERM])
def test_terminals_without_declans_keep_their_answerback(model):
    assert _answerback(model, "\x1bP1v4F4B\x1b\\\x05", "saved") == "saved"


def test_scroll_left_pans_data_left():
    board, parser = _term()
    parser.feed("ABCDE")  # row 0: "ABCDE"
    parser.feed("\x1b[2 @")  # SL 2 — data moves two columns left
    assert board.blitter.current_page.get_line_text(0).rstrip() == "CDE"


def test_scroll_right_pans_data_right():
    board, parser = _term()
    parser.feed("ABCDE")
    parser.feed("\x1b[2 A")  # SR 2 — data moves two columns right
    assert board.blitter.current_page.get_line_text(0).rstrip() == "  ABCDE"


def test_scroll_left_defaults_to_one_column():
    board, parser = _term()
    parser.feed("ABCDE")
    parser.feed("\x1b[ @")  # SL with no parameter -> 1
    assert board.blitter.current_page.get_line_text(0).rstrip() == "BCDE"


@pytest.mark.parametrize(
    ("ps", "volume"), [(0, "off"), (1, "off"), (2, "low"), (4, "low"), (5, "high"), (8, "high"), (9, "high")]
)
def test_decswbv_sets_the_warning_bell_volume(ps, volume):
    """xterm, after the VT520: 0 or 1 off, 2-4 low, 5-8 high; out of range is ignored (power-on is high)."""
    board, parser = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed(f"\x1b[{ps} t\x07")
    assert recorder.of(Bell) == [Bell(volume=volume)]


@pytest.mark.parametrize(("ps", "volume"), [(0, "high"), (1, "off"), (3, "low"), (8, "high")])
def test_the_margin_bell_rings_at_decsmbvs_volume(ps, volume):
    """xterm, after the VT520: DECSMBV's 0 is high, unlike DECSWBV's; the warning bell keeps its own volume."""
    board, parser = _term()
    recorder = Recorder()
    board.display.attach(recorder)
    parser.feed(f"\x1b[?44h\x1b[2 t\x1b[{ps} u\x1b[1;{board.width}H")
    board.display.input_key(KeyEvent("x", text="x"))  # a keystroke in the margin zone rings the margin bell
    parser.feed("\x07")
    assert recorder.of(Bell) == [Bell(volume=volume), Bell(volume="low")]


def test_decrqss_reports_the_bell_volumes():
    board, parser = _term()
    wire = MemoryConnection()
    board.host.attach(wire)
    parser.feed("\x1b[3 t\x1b[5 u\x1bP$q t\x1b\\\x1bP$q u\x1b\\")
    assert wire.data == ["\x1bP1$r3 t\x1b\\", "\x1bP1$r5 u\x1b\\"]


def _rung(sequence, model):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(sequence.encode())
    return [bell.volume for bell in recorder.of(Bell)], wire.data


def test_the_vt510_reads_zero_the_other_way_round():
    """The VT510 reference: DECSWBV's "0 or none" is high, and DECSMBV's is off (its power-on)."""
    assert _rung("\x1b[1 t\x1b[0 t\x07\x1bP$q u\x1b\\", VT510) == (["high"], ["\x1bP0$r0 u\x1b\\"])


def test_a_terminal_without_bell_volumes_ignores_them():
    """The VT220 has one bell volume: DECSWBV is not a control it knows (nor DECRQSS, to ask)."""
    assert _rung("\x1b[1 t\x07\x1bP$q t\x1b\\", VT220) == (["high"], [])
