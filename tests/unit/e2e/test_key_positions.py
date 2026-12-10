"""The VT420's and VT510's key position mode: DECKPM, its DECEKBD reports, and DECSMKR.

With DECKPM set, a key sends its position, as the LK401's specification names them (Figure 3.2,
after ISO 4169), and the state of the eight modifier keys as two hex digits: APC : ppp mm. The
report stays open: the next keystroke goes after a slash, a repeat is a period, and the state
goes only in a report's first keystroke, when it has changed. A change of state starts a new
report; anything else the terminal sends ends the open one first. DECSMKR chooses what each
modifier key does: modifies (1), reports its transitions (2), or nothing (3).
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import VT220, VT420, VT510

E = "\x1b"
M = KeyModifiers
APC, ST = f"{E}_", f"{E}\\"


@pytest.fixture(params=[VT420, VT510], ids=["vt420", "vt510"])
def model(request):
    return request.param


def _board(model):
    board = Board(width=20, height=4, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(b"\x1b[?81h")
    return board, wire


def _wire(wire):
    return "".join(part if isinstance(part, str) else part.decode("latin-1") for part in wire.data)


def _press(board, *keys, mods=M.NONE, event_type="press"):
    for key in keys:
        board.display.input_key(KeyEvent(key, mods, event_type))


def test_the_manuals_first_example(model):
    """An a, four right arrows (three of them repeats), a left arrow and a b; then a report ends it."""
    board, wire = _board(model)
    _press(board, "a", "right")
    _press(board, "right", "right", "right", event_type="repeat")
    _press(board, "left", "b")
    assert _wire(wire) == f"{APC}:C0100/B18.../B16/B05"
    board.feed_host_data(b"\x1b[c")
    assert _wire(wire).startswith(f"{APC}:C0100/B18.../B16/B05{ST}{E}[?64;")


def test_the_manuals_second_example(model):
    """A left Shift and an A: the Shift's change of state starts the report."""
    board, wire = _board(model)
    _press(board, "left_shift", mods=M.SHIFT)
    _press(board, "a", mods=M.SHIFT)
    assert _wire(wire) == f"{APC}:B9901/C01"


def test_a_change_of_state_starts_a_new_report(model):
    board, wire = _board(model)
    _press(board, "a")
    _press(board, "a", mods=M.SHIFT | M.CTRL)
    _press(board, "a")
    assert _wire(wire) == f"{APC}:C0100{ST}{APC}:C0109{ST}{APC}:C0100"


def test_after_another_report_the_state_goes_only_if_it_changed(model):
    board, wire = _board(model)
    _press(board, "a")
    board.feed_host_data(b"\x1b[5n")
    _press(board, "b")
    assert _wire(wire) == f"{APC}:C0100{ST}{E}[0n{APC}:B05"


@pytest.mark.parametrize(
    ("key", "position"),
    [
        ("f1", "G99"), ("f6", "G05"), ("f14", "G14"), ("help", "G15"), ("menu", "G16"), ("f20", "G23"),
        ("`", "E00"), ("0", "E10"), ("=", "E12"), ("backspace", "E13"), ("\x7f", "E13"),
        ("tab", "D00"), ("q", "D01"), ("]", "D12"), ("\\", "C12"), ("enter", "C13"), ("\r", "C13"),
        ("<", "B00"), ("/", "B10"), (" ", "A02"), ("A", "C01"), ("!", "E01"),
        ("find", "E16"), ("delete", "E18"), ("pagedown", "D18"), ("up", "C17"), ("down", "B17"),
        ("pf1", "E20"), ("pf4", "E23"), ("kp_subtract", "D23"), ("kp_separator", "C23"),
        ("kp_0", "A20"), ("kp_decimal", "A22"), ("kp_enter", "A23"),
    ],
)  # fmt: skip
def test_the_lk401_positions(model, key, position):
    board, wire = _board(model)
    _press(board, key)
    assert _wire(wire) == f"{APC}:{position}00"


def test_a_key_the_lk401_lacks_and_a_release_send_nothing(model):
    board, wire = _board(model)
    _press(board, "home")
    _press(board, "a", event_type="release")
    assert wire.data == []


def test_alt_reports_its_transitions_and_modifies_nothing(model):
    """The default for the Alt Function keys: 'Report up or down transitions.'"""
    board, wire = _board(model)
    _press(board, "a")
    _press(board, "left_alt", mods=M.ALT)
    _press(board, "a", mods=M.ALT)
    _press(board, "left_alt", event_type="release")
    _press(board, "right_alt", mods=M.ALT)
    assert _wire(wire) == f"{APC}:C0100/A01/C01/A01/A09"


def test_the_modifier_keys_states(model):
    board, wire = _board(model)
    _press(board, "right_shift", mods=M.SHIFT)
    _press(board, "right_shift", event_type="release")
    _press(board, "left_control", mods=M.CTRL)
    _press(board, "caps_lock", mods=M.CTRL | M.CAPS_LOCK)
    assert _wire(wire) == f"{APC}:B1102{ST}{APC}:B1100{ST}{APC}:C9908{ST}{APC}:C000C"


def test_decsmkr_makes_alt_a_modifier(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[5;1;6;1+r")
    _press(board, "left_alt", mods=M.ALT)
    _press(board, "a", mods=M.ALT)
    _press(board, "right_alt", mods=M.ALT)
    assert _wire(wire) == f"{APC}:A0110/C01{ST}{APC}:A0930"


def test_decsmkr_makes_shift_report_and_modify_nothing(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[1;2+r")
    _press(board, "left_shift", mods=M.SHIFT)
    _press(board, "a", mods=M.SHIFT)
    _press(board, "left_shift", event_type="release")
    assert _wire(wire) == f"{APC}:B9900/C01/B99"


def test_decsmkr_disables_every_modifier_key_and_0_restores_them(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[0;3+r")
    _press(board, "left_shift", "left_alt", mods=M.SHIFT | M.ALT)
    _press(board, "a", mods=M.SHIFT | M.ALT | M.CTRL)
    board.feed_host_data(b"\x1b[0;0+r")
    _press(board, "a", mods=M.SHIFT)
    assert _wire(wire) == f"{APC}:C0100{ST}{APC}:C0101"


@pytest.mark.parametrize("bad", [b"\x1b[9;1+r", b"\x1b[1;4+r"])
def test_decsmkr_ignores_a_pair_that_is_not_one(model, bad):
    board, wire = _board(model)
    board.feed_host_data(bad + b"\x1b[5;1+r")  # a later pair still counts
    _press(board, "left_alt", mods=M.ALT)
    assert _wire(wire) == f"{APC}:A0110"


@pytest.mark.parametrize("reset", [b"\x1b[?81l", b"\x1b[!p"])
def test_leaving_key_position_mode_ends_the_report(model, reset):
    """DECSTR: 'Keyboard position mode: character codes' (VT510 table 5-9)."""
    board, wire = _board(model)
    _press(board, "a")
    board.feed_host_data(reset)
    board.display.input_key(KeyEvent("a", text="a"))
    assert _wire(wire) == f"{APC}:C0100{ST}a"


@pytest.mark.parametrize(("decstr_model", "state"), [(VT420, "01"), (VT510, "00")])
def test_decstr_restores_the_modifier_keys_on_a_vt420(decstr_model, state):
    """VT420 RM table 13-1: 'Modifier keys perform default functions.' The VT510's table 5-9 has
    no DECSMKR row."""
    board, wire = _board(decstr_model)
    board.feed_host_data(b"\x1b[0;3+r\x1b[!p\x1b[?81h")
    _press(board, "a", mods=M.SHIFT)
    assert _wire(wire) == f"{APC}:C01{state}"


def test_ris_restores_the_modifier_keys(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[0;3+r\x1bc\x1b[?81h")
    _press(board, "a", mods=M.SHIFT)
    assert _wire(wire) == f"\x13\x11{APC}:C0101"  # RIS sends XOFF and XON


def test_eight_bit_controls(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b G")
    _press(board, "a")
    board.feed_host_data(b"\x1b[?81l")
    assert b"".join(part if isinstance(part, bytes) else part.encode() for part in wire.data) == b"\x9f:C0100\x9c"


def test_a_locked_keyboard_sends_no_positions(model):
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[2h")
    _press(board, "a")
    assert wire.data == []


def test_what_a_key_sends_is_its_character_code(model):
    """XTGETTCAP and DECRQKD ask what a key sends, not where it is."""
    board, wire = _board(model)
    assert board.keyboard.sends(KeyEvent("a", text="a")) == b"a"
    assert wire.data == []


def test_a_vt220_has_no_key_position_mode():
    board, wire = _board(VT220)
    board.display.input_key(KeyEvent("a", text="a"))
    assert _wire(wire) == "a"


def test_a_disabled_key_is_not_taken_for_its_twin(model):
    """The Shift flag comes with the right Shift held: it is the right Shift's, and that is disabled."""
    board, wire = _board(model)
    board.feed_host_data(b"\x1b[2;3+r")
    _press(board, "right_shift", mods=M.SHIFT)
    _press(board, "a", mods=M.SHIFT)
    assert _wire(wire) == f"{APC}:C0100"
