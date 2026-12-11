"""The VT510's key programming: DECPFK, DECPAK, DECCKD, DECRQKD and DECRQKT, and its DECUDK.

Keys are named by keystation number: the VT layout's in Figure 8-4 of the VT510 RM, the enhanced
PC layout's in Figure 8-6. A definition is per key and modifier (1 normal, 2 Shift, 3 Alt,
4 Alt+Shift, 5 Ctrl, 6 Shift+Ctrl, 7 Alt+Ctrl, 8 all three): a local function from Table 8-5,
or with function 100 a user-defined sequence, sent to the host and the screen as its direction
says (0 normal, 1 the screen only, 2 the host only). The 804 bytes of key memory are shared with
DECUDK, and DECPKA's lock or DECUDK's stops them all.
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import BITTTY, VT220, VT510, XTERM

E = "\x1b"
M = KeyModifiers
F6, FIND, SELECT, A_KEY = 117, 75, 76, 31


def _board(model=VT510):
    board = Board(width=20, height=4, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _dcs(board, final, body):
    board.feed_host_data(f'{E}P"{final}{body}{E}\\'.encode())


def _sends(board, key, mods=M.NONE, text=None):
    return board.keyboard.sends(KeyEvent(key, mods, text=text))


def _replies(board, wire, data):
    wire.data.clear()
    board.feed_host_data(data.encode())
    return "".join(part if isinstance(part, str) else part.decode("latin-1") for part in wire.data)


# --- DECPFK --- #


@pytest.mark.parametrize("model", [VT510, BITTTY])
def test_decpfk_gives_a_function_key_a_sequence(model):
    board, _ = _board(model)
    shifted = _sends(board, "f6", M.SHIFT)
    _dcs(board, "x", f"{F6}/1/100/4142/0")
    assert _sends(board, "f6") == b"AB"
    assert _sends(board, "f6", M.SHIFT) == shifted  # each modifier its own


@pytest.mark.parametrize(
    ("mod", "mods"), [("2", M.SHIFT), ("3", M.ALT), ("5", M.CTRL), ("8", M.ALT | M.CTRL | M.SHIFT)]
)
def test_decpfk_defines_a_key_with_its_modifiers(mod, mods):
    board, _ = _board()
    plain = _sends(board, "f6")
    _dcs(board, "x", f"{F6}/{mod}/100/43")
    assert _sends(board, "f6", mods) == b"C"
    assert _sends(board, "f6") == plain


@pytest.mark.parametrize("mod", ["", "0"])
def test_no_modifier_is_normal(mod):
    board, _ = _board()
    _dcs(board, "x", f"{F6}/{mod}/100/43")
    assert _sends(board, "f6") == b"C"


def test_function_0_makes_a_key_inoperative():
    board, _ = _board()
    _dcs(board, "x", f"{FIND}/1/0")
    assert _sends(board, "find") == b""


def test_the_directions_of_a_user_defined_sequence():
    board, wire = _board()
    _dcs(board, "x", f"{F6}/1/100/4869/1;{F6}/2/100/4F4B/2;{F6}/5/100/5859")
    board.display.input_key(KeyEvent("f6"))  # local: the screen only
    board.display.input_key(KeyEvent("f6", M.SHIFT))  # remote: the host only
    board.display.input_key(KeyEvent("f6", M.CTRL))  # normal: the host, as any key
    assert board.capture_text().strip() == "Hi"
    assert b"".join(part if isinstance(part, bytes) else part.encode() for part in wire.data) == b"OKXY"


def test_local_functions_bittty_has():
    board, wire = _board()
    board.console.answerback.set_up("ab")
    _dcs(board, "x", f"{F6}/1/7;{F6}/2/10")  # Hard Reset, Send Answerback
    board.feed_host_data(b"hello")
    board.display.input_key(KeyEvent("f6", M.SHIFT))
    assert "".join(wire.data) == "ab"
    board.display.input_key(KeyEvent("f6"))  # and RIS clears the programmed keys with the rest
    assert board.capture_text().strip() == ""
    assert _sends(board, "f6", M.SHIFT) == b"\x1b[17;2~"  # DECFNK's


@pytest.mark.parametrize(
    "entry",
    [
        "999/1/100/41",  # no such key
        f"{A_KEY}/1/100/41",  # an alphanumeric key: DECPAK's
        f"{F6}/9/100/41",  # no such modifier
        f"{F6}/1/4/",  # no such local function
        f"{F6}/1/100/4",  # not hex pairs
        f"{F6}/1/100/41/3",  # no such direction
        f"{F6}/1/100/" + "41" * 256,  # 255 bytes at most
    ],
)
def test_an_invalid_definition_changes_nothing(entry):
    board, _ = _board()
    plain = _sends(board, "f6")
    _dcs(board, "x", f"{entry};{FIND}/1/100/5A")
    assert _sends(board, "f6") == plain
    assert _sends(board, "find") == b"Z"  # the rest of the string still loads


def test_the_pc_layout_numbers_its_keys_its_own_way():
    """Keystation 85 is Remove on the VT layout and Page Up on the enhanced PC layout."""
    board, _ = _board()
    board.feed_host_data(f"{E}[2;1 }}".encode())  # DECKBD: enhanced PC
    _dcs(board, "x", "85/1/100/50")
    assert _sends(board, "pageup") == b"P"
    assert _sends(board, "delete") != b"P"


# --- the lock and the memory --- #


@pytest.mark.parametrize("lock", [f"{E}[1+z", f"{E}P0;0|{E}\\"])
def test_a_lock_stops_key_programming(lock):
    board, _ = _board()
    plain = _sends(board, "f6")
    board.feed_host_data(lock.encode())
    _dcs(board, "x", f"{F6}/1/100/41")
    _dcs(board, "y", f"{A_KEY}/5A")
    _dcs(board, "z", f"{A_KEY}/{F6}")
    assert _sends(board, "f6") == plain
    assert _sends(board, "a", text="a") == b"a"


def test_programmed_keys_share_the_memory_and_decpka_2_frees_it():
    board, wire = _board()
    _dcs(board, "x", f"{F6}/1/100/" + "41" * 200)
    board.feed_host_data((f"{E}P1;1|18/" + "42" * 100 + f"{E}\\").encode())  # DECUDK: Shift/F7
    assert _replies(board, wire, f"{E}[+x") == f"{E}[804;504+y"
    board.feed_host_data(f"{E}[2+z".encode())  # the factory defaults
    assert _replies(board, wire, f"{E}[+x") == f"{E}[804;804+y"
    assert _sends(board, "f6") == b"\x1b[17~"


def test_a_definition_needs_room_in_the_memory():
    board, _ = _board()
    _dcs(board, "x", f"{F6}/1/100/" + "41" * 255 + f";{F6}/2/100/" + "42" * 255 + f";{F6}/5/100/" + "43" * 255)
    _dcs(board, "x", f"{FIND}/1/100/" + "44" * 40)  # 804 - 765 = 39 bytes free
    assert _sends(board, "find") != b"D" * 40


# --- DECPAK --- #


def test_decpak_gives_an_alphanumeric_key_its_codes():
    board, _ = _board()
    _dcs(board, "y", f"{A_KEY}/7A5A")
    assert _sends(board, "a", text="a") == b"z"
    assert _sends(board, "a", M.SHIFT, text="A") == b"Z"
    assert _sends(board, "a", M.CTRL) == b"\x1a"  # "the control code based on the Group 1 unshifted state"


def test_decpak_keeps_what_a_period_holds_the_place_of():
    board, _ = _board()
    _dcs(board, "y", f"{A_KEY}/.5A....05")
    assert _sends(board, "a", text="a") == b"a"
    assert _sends(board, "a", M.SHIFT, text="A") == b"Z"
    assert _sends(board, "a", M.CTRL) == b"\x05"


def test_decpak_alt_performs_a_function():
    board, _ = _board()
    _dcs(board, "y", f"{A_KEY}/./100/5859")
    assert _sends(board, "a", M.ALT) == b"XY"
    assert _sends(board, "a", text="a") == b"a"


def test_a_diacritical_makes_the_key_dead():
    """bittty has no compose: a key programmed with a diacritical mark sends nothing."""
    board, _ = _board()
    _dcs(board, "y", f"{A_KEY}/-7E")
    assert _sends(board, "a", text="a") == b""


@pytest.mark.parametrize("entry", [f"{F6}/41", f"{A_KEY}/4", f"{A_KEY}/4G", f"{A_KEY}/" + "41" * 8])
def test_an_invalid_alphanumeric_definition_changes_nothing(entry):
    board, _ = _board()
    _dcs(board, "y", entry)
    assert _sends(board, "a", text="a") == b"a"


# --- DECCKD --- #


def test_decckd_copies_a_keys_default_to_another():
    board, _ = _board()
    _dcs(board, "z", f"{A_KEY}/{F6};{FIND}/{SELECT}")
    assert _sends(board, "f6") == b"a"
    assert _sends(board, "f6", M.SHIFT) == b"A"
    assert _sends(board, "select") == b"\x1b[1~"


def test_decckd_copies_only_the_default():
    board, _ = _board()
    _dcs(board, "y", f"{A_KEY}/7A")
    _dcs(board, "z", f"{A_KEY}/{F6}")
    assert _sends(board, "f6") == b"a"


def test_decckd_onto_itself_restores_the_default():
    board, _ = _board()
    plain, shifted = _sends(board, "f6"), _sends(board, "f6", M.SHIFT)
    _dcs(board, "x", f"{F6}/1/100/41;{F6}/2/100/42")
    _dcs(board, "z", f"{F6}/{F6}")
    assert (_sends(board, "f6"), _sends(board, "f6", M.SHIFT)) == (plain, shifted)


# --- the reports --- #


@pytest.mark.parametrize(("ask", "reply"), [(F6, f"{E}[{F6};1,v"), (A_KEY, f"{E}[{A_KEY};0,v"), (999, "")])
def test_decrqkt_reports_a_keys_type(ask, reply):
    board, wire = _board()
    assert _replies(board, wire, f"{E}[{ask},u") == reply


def test_decrqkd_reports_a_function_key():
    """DECRPFK: as DECPFK defines it; the function number skipped while the key sends its default."""
    board, wire = _board()
    assert _replies(board, wire, f"{E}[{F6};1,w") == f'{E}P"}}{F6}/1//1B5B31377E/0{E}\\'
    _dcs(board, "x", f"{F6}/2/100/4142/2")
    assert _replies(board, wire, f"{E}[{F6};2,w") == f'{E}P"}}{F6}/2/100/4142/2{E}\\'
    _dcs(board, "x", f"{FIND}/1/0")
    assert _replies(board, wire, f"{E}[{FIND},w") == f'{E}P"}}{FIND}/1/0//0{E}\\'


def test_decrqkd_reports_an_alphanumeric_key():
    """DECRPAK: the seven states' codes, a period where a state has none, and the Alt function."""
    board, wire = _board()
    assert _replies(board, wire, f"{E}[{A_KEY},w") == f'{E}P"~{A_KEY}/6141....01{E}\\'
    _dcs(board, "y", f"{A_KEY}/7A5A/100/58/1")
    assert _replies(board, wire, f"{E}[{A_KEY};5,w") == f'{E}P"~{A_KEY}/7A5A....1A/100/58/1{E}\\'


@pytest.mark.parametrize("ask", ["999;1", f"{F6};9"])
def test_decrqkd_ignores_a_key_or_modifier_that_is_not(ask):
    board, wire = _board()
    assert _replies(board, wire, f"{E}[{ask},w") == ""


# --- the VT510's DECUDK --- #


def test_the_vt510s_decudk_defines_f1_to_f5_and_unshifted_keys():
    board, _ = _board()
    board.feed_host_data(f"{E}P1;1;1|11/41;17/42{E}\\".encode())  # Ps3 1: unshifted
    assert _sends(board, "f1") == b"A"
    assert _sends(board, "f6") == b"B"


def test_the_vt510s_decudk_directs_its_sequences():
    board, wire = _board()
    board.feed_host_data(f"{E}P1;1|17/4869/1{E}\\".encode())
    board.display.input_key(KeyEvent("f6", M.SHIFT))
    assert board.capture_text().strip() == "Hi"
    assert wire.data == []


def test_a_vt220_keeps_its_own_decudk():
    """Shifted F6-F20 only: a third parameter is not one of its DECUDK's."""
    board, _ = _board(VT220)
    board.feed_host_data(f"{E}P1;1;1|17/42{E}\\".encode())
    board.feed_host_data(f"{E}P1;1|11/41{E}\\".encode())
    assert _sends(board, "f6") == b"\x1b[17~"
    assert _sends(board, "f1", M.SHIFT) != b"A"


@pytest.mark.parametrize("model", [VT220, XTERM])
def test_terminals_without_key_programming_ignore_it(model):
    board, wire = _board(model)
    plain = _sends(board, "f6")
    _dcs(board, "x", f"{F6}/1/100/41")
    assert _sends(board, "f6") == plain
    assert _replies(board, wire, f"{E}[{F6},u{E}[{F6},w") == ""


def test_programmed_keys_work_in_vt100_mode_but_not_vt52():
    """'Works in all VT modes except VT52 mode'. DECSCL is a RIS, which clears them: the host
    programs its keys after it."""
    board, _ = _board()
    board.feed_host_data(f'{E}[61"p'.encode())  # DECSCL: VT100 mode
    _dcs(board, "x", f"{F6}/1/100/41")
    assert _sends(board, "f6") == b"A"
    board.feed_host_data(f"{E}[?2l".encode())  # VT52 mode
    assert _sends(board, "f6") != b"A"
    board.feed_host_data(f"{E}<".encode())
    assert _sends(board, "f6") == b"A"
