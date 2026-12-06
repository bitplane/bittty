"""Phase 4: capability probing — parsing and env fallback (on a real pty pair)."""

import os
import threading
import tty as tty_module

import pytest

from bittty.caps import TerminalCaps
from bittty.terminals.probe import PROBE_QUERY, color_depth_from_env, parse_probe_replies, probe_caps


def test_color_depth_from_env():
    assert color_depth_from_env({"COLORTERM": "truecolor"}) == "truecolor"
    assert color_depth_from_env({"COLORTERM": "24bit"}) == "truecolor"
    assert color_depth_from_env({"TERM": "xterm-256color"}) == "256"
    assert color_depth_from_env({"TERM": "xterm"}) == "16"
    assert color_depth_from_env({"TERM": "dumb"}) == "unknown"
    assert color_depth_from_env({}) == "unknown"


def test_parse_probe_replies_full():
    # Two CPRs measure § as width 2; the other physical replies follow.
    buf = "\x1b[1;1R\x1b[1;3R\x1b]11;rgb:1a1a/2b2b/3c3c\x1b\\\x1b[6;32;16t\x1b[4;800;600t\x1b[5;1080;1920t\x1b[?2027;1$y\x1b[?62;c"
    caps = parse_probe_replies(buf, {"COLORTERM": "truecolor"})
    assert caps.color_depth == "truecolor"
    assert caps.colours == (("background", (0x1A, 0x2B, 0x3C)),)
    assert caps.cell_px == (16, 32)  # (width, height); reply was 6;height;width
    assert caps.window_px == (600, 800)
    assert caps.screen_px == (1920, 1080)
    assert caps.ambiguous_width == 2
    assert caps.grapheme_mode == "set"


def test_the_venues_colours_are_asked_for_and_read():
    """The 16 ANSI colours (OSC 4), the text's and the cursor's (OSC 10, 11, 12): xterm answers each
    entry asked for in an OSC 4 of its own, and with BEL or ST as it was asked."""
    assert "\x1b]4;" + ";".join(f"{n};?" for n in range(16)) + "\x07" in PROBE_QUERY
    assert all(f"\x1b]{n};?\x07" in PROBE_QUERY for n in (10, 11, 12))
    buf = "\x1b]4;1;rgb:cdcd/0000/0000\x07\x1b]4;15;rgb:ff/ff/ff\x1b\\\x1b]10;rgb:0101/0202/0303\x07"
    buf += "\x1b]12;rgb:abab/cdcd/efef\x07\x1b[?62;c"
    caps = parse_probe_replies(buf, {})
    assert caps.colours == (
        (1, (0xCD, 0, 0)),
        (15, (0xFF, 0xFF, 0xFF)),
        ("foreground", (1, 2, 3)),
        ("cursor", (0xAB, 0xCD, 0xEF)),
    )


def test_colour_replies_are_read_as_x11_scales_them():
    """X11's rgb: scales each channel by its digits to 16 bits, of which a screen of 8 shows the top
    8: a is aa, and 00ff is 00."""
    caps = parse_probe_replies("\x1b]4;1;rgb:a/0/f\x07\x1b]4;2;rgb:abc/00ff/fff\x07\x1b[?62;c", {})
    assert caps.colours == ((1, (0xAA, 0, 0xFF)), (2, (0xAB, 0, 0xFF)))


def test_parse_probe_replies_empty_is_env_only():
    caps = parse_probe_replies("", {"TERM": "xterm-256color"})
    assert caps == TerminalCaps(color_depth="256")  # depth from env, geometry unknown


def test_probe_non_tty_returns_env_caps():
    # fd None -> never touches stdin, never blocks; env-derived depth only
    written = []
    caps = probe_caps(None, written.append, {"COLORTERM": "truecolor"})
    assert caps.color_depth == "truecolor"
    assert caps.cell_px is None and caps.colours == ()
    assert caps.ambiguous_width is None
    assert caps.grapheme_mode is None
    assert written == []  # no query emitted on a non-tty


@pytest.fixture
def tty():
    """A real pty pair in raw mode: the probe reads the slave, the test answers on the master."""
    master, slave = os.openpty()
    tty_module.setraw(slave)
    yield master, slave
    os.close(master)
    os.close(slave)


def test_probe_reads_width_replies_until_da(tty):
    master, slave = tty
    written = []

    def answer(query):
        written.append(query)
        os.write(master, b"\x1b[1;1R\x1b[1;3R\x1b[?62;c")

    caps = probe_caps(slave, answer, {}, timeout=2.0)

    assert caps.ambiguous_width == 2
    assert caps.grapheme_mode == "unsupported"
    assert written == [PROBE_QUERY]


def test_probe_timeout_keeps_width_unknown(tty):
    _, slave = tty
    written = []

    caps = probe_caps(slave, written.append, {}, timeout=0.1)

    assert caps.ambiguous_width is None
    assert caps.grapheme_mode == "unsupported"
    assert written == [PROBE_QUERY]


def test_probe_does_not_consume_reply_shaped_paste_or_terminate_on_it(tty):
    master, slave = tty
    pasted = b"\x1b[200~\x1b[?31u\x1b[?62;c\x1b[201~"

    def answer(query):
        # The paste arrives first; the real replies follow in a later read.
        os.write(master, pasted)
        threading.Timer(0.1, os.write, (master, b"\x1b[?5u\x1b[?62;c")).start()

    typed = []
    caps = probe_caps(slave, answer, {}, timeout=2.0, on_input=typed.append)
    assert caps.kitty_keyboard_flags == 5
    assert typed == [pasted]


def test_a_background_reply_the_probe_cannot_read_is_still_consumed(tty):
    master, slave = tty
    typed = []
    caps = probe_caps(
        slave, lambda query: os.write(master, b"ab\x1b]11;?\x1b\\\x1b[?62;c"), {}, timeout=2.0, on_input=typed.append
    )
    assert caps.colours == ()
    assert typed == [b"ab"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (0, "unsupported"),
        (1, "set"),
        (2, "reset"),
        (3, "permanently-set"),
        (4, "permanently-reset"),
    ],
)
def test_grapheme_mode_probe_statuses(status, expected):
    assert parse_probe_replies(f"\x1b[?2027;{status}$y", {}).grapheme_mode == expected


def test_grapheme_width_probe_detects_always_on_clustering_without_mode_reply():
    positions = "\x1b[1;1R\x1b[1;2R\x1b[1;1R\x1b[1;3R"
    assert parse_probe_replies(positions, {}).grapheme_mode == "permanently-set"


def test_grapheme_width_probe_overrides_unrecognised_mode_reply():
    positions = "\x1b[1;1R\x1b[1;2R\x1b[1;1R\x1b[1;3R"
    assert parse_probe_replies(positions + "\x1b[?2027;0$y", {}).grapheme_mode == "permanently-set"


def test_mutable_grapheme_mode_reply_takes_precedence_over_width_probe():
    positions = "\x1b[1;1R\x1b[1;2R\x1b[1;1R\x1b[1;3R"
    assert parse_probe_replies(positions + "\x1b[?2027;2$y", {}).grapheme_mode == "reset"


def test_legacy_grapheme_width_does_not_claim_clustering():
    positions = "\x1b[1;1R\x1b[1;2R\x1b[1;1R\x1b[1;6R"
    assert parse_probe_replies(positions, {}).grapheme_mode is None


@pytest.mark.parametrize(
    ("positions", "expected"),
    [
        ("\x1b[4;7R\x1b[4;8R", 1),
        ("\x1b[4;7R\x1b[4;9R", 2),
        ("\x1b[4;7R\x1b[5;8R", None),
        ("\x1b[4;7R\x1b[4;10R", None),
        ("\x1b[4;7R", None),
    ],
)
def test_ambiguous_width_probe_validation(positions, expected):
    assert parse_probe_replies(positions, {}).ambiguous_width == expected


def test_probe_query_measures_and_cleans_up_width_samples():
    assert PROBE_QUERY.count("\x1b[6n") == 4
    assert "§" in PROBE_QUERY
    assert "⛓️‍💥" in PROBE_QUERY
    assert PROBE_QUERY.count("\x1b[2K") == 2
    assert "\x1b[?2027$p" in PROBE_QUERY
    assert PROBE_QUERY.endswith("\x1b[c")


def test_terminal_caps_rejects_invalid_ambiguous_width():
    with pytest.raises(ValueError):
        TerminalCaps(ambiguous_width=3)


def test_terminal_caps_rejects_invalid_grapheme_mode():
    with pytest.raises(ValueError):
        TerminalCaps(grapheme_mode="maybe")
