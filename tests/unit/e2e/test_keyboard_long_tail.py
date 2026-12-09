"""Wire-level coverage for DECUDK, DECARM and mintty Escape modes.

References: VT220 Programmer Reference, sections 4.15, 4.17 and 4.18;
https://github.com/mintty/mintty/wiki/CtrlSeqs#escape-keycode
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers
from bittty.connections import MemoryConnection
from bittty.model import BITTTY, KITTY, VT100, VT220, VT510, XTERM
from bittty.terminals import StdioTerminal
from tests.unit.helpers import Recorder


def driver(model=BITTTY):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def define(board, body, params="0;1"):
    board.feed_host_data(f"\x1bP{params}|{body}\x1b\\".encode())


def programmed(board):
    """What each shifted F6-F20 sends where it no longer sends its default."""
    plain = Board(model=board.model).keyboard
    keys = {n: KeyEvent(f"f{n}", KeyModifiers.SHIFT) for n in range(6, 21)}
    return {n: sent for n, key in keys.items() if (sent := board.keyboard.sends(key)) != plain.sends(key)}


def test_udk_clear_merge_delete_and_shift():
    board, wire = driver()
    define(board, "17/4142;18/43")
    board.display.input_key(KeyEvent("f6"))
    board.display.input_key(KeyEvent("f6", KeyModifiers.SHIFT))
    assert wire.data == ["\x1b[17~", b"AB"]
    define(board, "17/44", "1;1")
    assert programmed(board) == {6: b"D", 7: b"C"}
    define(board, "17/", "1;1")
    assert programmed(board) == {7: b"C"}
    define(board, "19/45")
    assert programmed(board) == {8: b"E"}


def test_udk_lock_status_operator_unlock_and_resets():
    board, wire = driver()
    board.feed_host_data(b"\x1b[?25n")
    define(board, "17/41", "")  # omitted parameters clear, then lock
    board.feed_host_data(b"\x1b[?25n")
    assert wire.text == "\x1b[?20n\x1b[?21n"
    define(board, "17/42", "1;1")  # cannot unlock from DECUDK
    board.feed_host_data(b"\x1b[!p")
    assert programmed(board) == {6: b"A"}
    assert board.keyboard.user_keys.locked
    board.keyboard.user_keys.locked = False
    define(board, "17/42")
    assert programmed(board) == {6: b"B"}
    board.feed_host_data(b"\x1bc")
    assert programmed(board) == {}
    assert not board.keyboard.user_keys.locked


def test_udk_bytes_and_keyboard_lock():
    board, wire = driver()
    define(board, "17/0080ff1b")
    event = KeyEvent("f6", KeyModifiers.SHIFT)
    board.display.input_key(event)
    assert wire.data == [b"\x00\x80\xff\x1b"]
    board.feed_host_data(b"\x1b[2h")
    board.display.input_key(event)
    assert len(wire.data) == 1


def test_udk_capacity_is_sequential_and_released_by_deletion():
    board, _ = driver(VT220)
    define(board, "17/" + "41" * 250 + ";18/" + "42" * 7)
    assert programmed(board) == {6: b"A" * 250}
    define(board, "17/;18/" + "42" * 256, "1;1")
    assert programmed(board) == {7: b"B" * 256}


def test_udk_fragmented_bytes_and_screen_switch():
    sequence = b"\x1bP0;1|17/ff0080\x1b\\"
    for split in range(len(sequence) + 1):
        board, wire = driver()
        board.feed_host_data(sequence[:split])
        board.feed_host_data(sequence[split:])
        board.feed_host_data(b"\x1b[?1049h")
        board.display.input_key(KeyEvent("f6", KeyModifiers.SHIFT))
        board.feed_host_data(b"\x1b[?1049l")
        board.display.input_key(KeyEvent("f6", KeyModifiers.SHIFT))
        assert wire.data == [b"\xff\x00\x80"] * 2


@pytest.mark.parametrize("params", ["2;1", "1;2", "1;1;5", "$q", "+1", "99"])
def test_invalid_udk_header_does_not_clear_or_lock(params):
    board, _ = driver()
    define(board, "17/41")
    define(board, "17/42", params)
    assert programmed(board) == {6: b"A"}
    assert not board.keyboard.user_keys.locked


def test_udk_bad_entries_do_not_become_text_or_replace_valid_keys():
    board, _ = driver()
    define(board, "17/41")
    define(board, "17/GG;18/4;19/4 1;999/43;20/44", "1;1")
    assert programmed(board) == {6: b"A", 9: b"D"}
    assert board.capture_text() == ""


@pytest.mark.parametrize(
    "model,supported", [(VT100, False), (KITTY, False), (VT220, True), (VT510, True), (XTERM, True)]
)
def test_udk_repertoire(model, supported):
    board, wire = driver(model)
    define(board, "17/41")
    board.feed_host_data(b"\x1b[?25n")
    if model is XTERM:
        board.feed_host_data(b"\x1b[?1061h")  # xterm sends them from its VT220 keyboard only
    assert bool(programmed(board)) == supported
    assert wire.text == ("\x1b[?20n" if supported else "")


def test_kitty_takes_precedence_over_udk_and_escape_modes():
    board, wire = driver()
    define(board, "17/41")
    board.feed_host_data(b"\x1b[?7727;7728h\x1b[>31u")
    board.display.input_key(KeyEvent("f6", KeyModifiers.SHIFT))
    board.display.input_key(KeyEvent("escape"))
    assert wire.text == "\x1b[17;2~\x1b[27u"


@pytest.mark.parametrize("model", [BITTTY, VT100, VT220, VT510])
def test_auto_repeat_filters_only_explicit_repeats(model):
    board, wire = driver(model)
    board.feed_host_data(b"\x1b[?8l")
    board.display.input_key(KeyEvent("a", event_type="repeat", text="a"))
    board.display.input_key(KeyEvent("a", text="a"))
    board.display.input_key(KeyEvent("a"))  # legacy APIs do not invent repeat facts
    board.display.input_text("a")
    board.display.input_paste("a")
    assert wire.text == "aaaa"
    board.feed_host_data(b"\x1b[?8h")
    board.display.input_key(KeyEvent("a", event_type="repeat", text="a"))
    assert wire.text == "aaaaa"


def test_auto_repeat_filter_precedes_echo_bells_and_kitty_encoding():
    board, wire = driver()
    recorder = Recorder()
    board.display.attach(recorder)
    board.feed_host_data(b"\x1b[12l\x1b[?44h\x1b[?8l\x1b[>31u")
    board.cursor.x = board.width - 1
    recorder.events.clear()
    board.display.input_key(KeyEvent("a", event_type="repeat", text="a"))
    assert wire.data == []
    assert recorder.events == []
    assert board.capture_text() == ""
    board.display.input_key(KeyEvent("a", event_type="release"))
    assert wire.text == "\x1b[97;1:3u"


@pytest.mark.parametrize("mode,default", [(8, 1), (7727, 2), (7728, 2)])
def test_mode_query_save_restore_screen_and_reset(mode, default):
    board, wire = driver()
    board.feed_host_data(f"\x1b[?{mode}$p\x1b[?{mode}s\x1b[?{mode}{'l' if default == 1 else 'h'}".encode())
    board.feed_host_data(b"\x1b[?1049h\x1b[?1049l")
    assert board.modes.mode_status(True, mode) == 3 - default
    board.feed_host_data(f"\x1b[?{mode}r\x1b[?{mode}$p".encode())
    assert wire.text == f"\x1b[?{mode};{default}$y" * 2
    board.feed_host_data(f"\x1b[?{mode}{'l' if default == 1 else 'h'}\x1bc".encode())
    assert board.modes.mode_status(True, mode) == default


def test_xterm_does_not_advertise_new_modes():
    board, wire = driver(XTERM)
    board.feed_host_data(b"\x1b[?8l\x1b[?7727;7728h")
    for mode, status in ((8, 4), (7727, 0), (7728, 0)):  # xterm 407 knows DECARM but fixes it reset
        assert board.modes.mode_status(True, mode) == status
    board.display.input_key(KeyEvent("escape"))
    assert wire.text == "\x1b"


def test_escape_precedence_modifiers_raw_input_and_paste():
    board, wire = driver()
    board.feed_host_data(b"\x1b[?7728;1039h")
    board.display.input_key(KeyEvent("\x1b"))
    board.display.input_key(KeyEvent("escape", KeyModifiers.ALT))
    board.display.input_key(KeyEvent("[", KeyModifiers.CTRL))
    assert wire.text == "\x1c\x1b\x1c\x1b"
    wire.data.clear()
    board.feed_host_data(b"\x1b[?7727h")
    for mod in (KeyModifiers.NONE, KeyModifiers.SHIFT, KeyModifiers.ALT, KeyModifiers.CTRL):
        board.display.input_key(KeyEvent("escape", mod))
    board.display.input("\x1b")
    board.display.input_paste("\x1b")
    assert wire.text == "\x1bO[" * 4 + "\x1b\x1b"
    wire.data.clear()
    board.feed_host_data(b"\x1b[>4;2m")
    board.display.input_key(KeyEvent("escape", KeyModifiers.CTRL))
    assert wire.text == "\x1b[27;5;27~"


def test_application_escape_distinguishes_keypad_navigation():
    board, wire = driver()
    board.feed_host_data(b"\x1b=\x1b[?7727h")
    board.display.input_key(KeyEvent("kp_up"))
    board.display.input_key(KeyEvent("up"))
    assert wire.text == "\x1bOx\x1b[A"
    wire.data.clear()
    board.feed_host_data(b"\x1b[?1h")
    board.display.input_key(KeyEvent("kp_up"))
    assert wire.text == "\x1bOA"


def test_stdio_escape_fragmentation_and_paste():
    terminal = StdioTerminal()
    wire = MemoryConnection()
    terminal.board.host.attach(wire)
    terminal.board.feed_host_data(b"\x1b[?7728h")
    terminal.handle_input(b"\x1b")
    assert not wire.data
    terminal.flush_pending_input()
    assert wire.text == "\x1c"
    for part in (b"\x1b", b"O", b"["):
        terminal.handle_input(part)
    assert wire.text == "\x1c\x1c"
    terminal.handle_input(b"\x1b[200~\x1b\x1b[201~")
    assert wire.text == "\x1c\x1c\x1b"


def test_xterm_sends_user_keys_only_from_its_vt220_keyboard():
    """xterm 407 stores DECUDK strings but its default keyboard sends Shift-F6 as CSI 17;2~."""
    board, wire = driver(XTERM)
    define(board, "17/4142")
    board.display.input_key(KeyEvent("f6", KeyModifiers.SHIFT))
    board.feed_host_data(b"\x1b[?1061h")
    board.display.input_key(KeyEvent("f6", KeyModifiers.SHIFT))
    assert wire.data == ["\x1b[17;2~", b"AB"]
