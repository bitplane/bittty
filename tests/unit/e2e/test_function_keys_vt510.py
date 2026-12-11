"""The VT510's function keys: DECFNK's modifiers, its local function keys, and DECLFKC.

DECFNK (VT510 RM table 5-5): F1-F20, Help and Do send CSI Ps1 ; Ps2 ~ with Shift, Ctrl and Alt;
the editing keys with Ctrl and Alt (Prev and Next with Alt); the arrows with Alt, as CSI 7-10.
Ps2 is 1 + Shift 1, Alt 2, Ctrl 4. A modifier a key does not code is ignored. F1-F5 are local
function keys (table 8-5) unless DECLFKC has F1-F4 send their sequences; Ctrl with the up and
down arrows, Prev and Next pans.
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection, MemoryPrinter
from bittty.model import VT220, VT510, XTERM

E = "\x1b"
M = KeyModifiers
S, C, A = M.SHIFT, M.CTRL, M.ALT


def _board(model=VT510, width=10, height=3):
    board = Board(width=width, height=height, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _sends(board, key, mods=M.NONE):
    return board.keyboard.sends(KeyEvent(key, mods)).decode("latin-1")


@pytest.mark.parametrize(
    ("key", "mods", "sent"),
    [
        ("f6", M.NONE, "17~"), ("f6", S, "17;2~"), ("f6", A, "17;3~"), ("f6", S | A, "17;4~"),
        ("f6", C, "17;5~"), ("f6", S | C, "17;6~"), ("f6", A | C, "17;7~"), ("f6", S | A | C, "17;8~"),
        ("f4", M.NONE, "14~"), ("f4", C, "14;5~"), ("f11", A, "23;3~"), ("f14", S, "26;2~"),
        ("f17", C, "31;5~"), ("f20", A, "34;3~"), ("help", C, "28;5~"), ("menu", S, "29;2~"),
        ("find", C, "1;5~"), ("insert", A, "2;3~"), ("delete", A | C, "3;7~"), ("select", S, "4~"),
        ("find", S | A, "1;3~"), ("pageup", A, "5;3~"), ("pagedown", S, "6~"), ("pageup", A | C, "5;3~"),
        ("left", A, "7;3~"), ("down", A, "8;3~"), ("up", A, "9;3~"), ("right", S | A, "10;3~"),
        ("right", S, "C"), ("left", C, "D"), ("f1", A, "11;3~"), ("f5", A, "15;3~"),
    ],
)  # fmt: skip
def test_decfnk(key, mods, sent):
    board, _ = _board()
    assert _sends(board, key, mods) == f"{E}[{sent}"


def test_the_pc_layouts_editing_keys_are_the_vt_layouts():
    """Modified, Home is Find and End is Select, as DECFNK codes them: table 8-2's PC style sequences
    are the unmodified keys'."""
    board, _ = _board()
    board.feed_host_data(f"{E}[2;1 }}".encode())
    assert (_sends(board, "home", C), _sends(board, "end", A)) == (f"{E}[1;5~", f"{E}[4;3~")


def test_application_cursor_keys_keep_alts_sequence():
    board, _ = _board()
    board.feed_host_data(b"\x1b[?1h")
    assert (_sends(board, "up"), _sends(board, "up", A)) == (f"{E}OA", f"{E}[9;3~")


def test_a_shifted_key_sends_its_udk_when_one_is_defined():
    """'The DECFNK sequences become the factory default UDK sequences for shifted F6 through F20.'"""
    board, _ = _board()
    board.feed_host_data(b"\x1bP1;1|17/41\x1b\\")
    assert (_sends(board, "f6", S), _sends(board, "f7", S)) == ("A", f"{E}[18;2~")


@pytest.mark.parametrize(
    ("key", "mods"),
    [("f1", M.NONE), ("f1", S), ("f1", C), ("f2", M.NONE), ("f2", S), ("f2", C), ("f3", M.NONE), ("f3", C),
     ("f5", M.NONE), ("f5", S), ("f5", C), ("f1", A | C), ("f2", A | C),
     ("up", C), ("down", C), ("pageup", C), ("pagedown", C)],
)  # fmt: skip
def test_local_function_keys_send_nothing(key, mods):
    board, _ = _board()
    assert _sends(board, key, mods) == ""


def _printing():
    board, wire = _board()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    board.feed_host_data(b"top\r\nmid\r\nend\x1b[2;3r\x1b[?19l")  # DECPEX reset: the scrolling region
    return board, wire, paper


def test_print_follows_decpex_and_print_composed_main_display_does_not():
    board, _, paper = _printing()
    board.display.input_key(KeyEvent("f2"))
    assert bytes(paper.data) == b"mid\r\nend\r\n"
    paper.data.clear()
    board.display.input_key(KeyEvent("f2", S))
    assert bytes(paper.data) == b"top\r\nmid\r\nend\r\n"


def test_ctrl_f2_toggles_autoprint():
    board, _, paper = _printing()
    board.display.input_key(KeyEvent("f2", C))
    board.feed_host_data(b"\r\nmore\r\n")
    board.display.input_key(KeyEvent("f2", C))
    board.feed_host_data(b"less\r\n")
    assert bytes(paper.data) == b"top\r\nmore\r\n"  # DECSTBM took the cursor home


def test_ctrl_f3_resets_and_ctrl_f5_answers_back():
    board, wire = _board()
    board.console.answerback.set_up("ab")
    board.feed_host_data(b"hello")
    board.display.input_key(KeyEvent("f5", C))
    board.display.input_key(KeyEvent("f3", C))
    assert "".join(wire.data) == "ab\x13\x11"  # a hard reset sends XOFF and XON
    assert board.capture_text().strip() == ""


def test_decpfk_takes_the_same_local_functions():
    board, _, paper = _printing()
    board.feed_host_data(b'\x1bP"x117/1/2\x1b\\')  # F6: Print
    board.display.input_key(KeyEvent("f6"))
    assert bytes(paper.data) == b"mid\r\nend\r\n"


# --- DECLFKC --- #


def test_declfkc_has_a_key_send_its_sequence_unshifted_only():
    board, _, paper = _printing()
    board.feed_host_data(b"\x1b[2;2*}")
    assert [_sends(board, "f2", mods) for mods in (M.NONE, S, C, A)] == [f"{E}[12~", "", "", f"{E}[12;3~"]
    board.display.input_key(KeyEvent("f2", C))  # no Toggle Autoprint either
    board.feed_host_data(b"\r\n")
    assert bytes(paper.data) == b""


def test_declfkc_disables_all_four_and_restores_them():
    board, wire = _board()
    board.console.answerback.set_up("ab")
    board.feed_host_data(b"\x1b[0;3*}")
    assert [_sends(board, f"f{n}", mods) for n in (1, 2, 3, 4) for mods in (M.NONE, A)] == [""] * 8
    board.display.input_key(KeyEvent("f5", C))  # F5 is the operator's: Break, Disconnect, Answerback
    assert "".join(wire.data) == "ab"
    board.feed_host_data(b"\x1b[0;2*}\x1b[3;0*}")
    assert (_sends(board, "f1"), _sends(board, "f3"), _sends(board, "f4")) == (f"{E}[11~", "", f"{E}[14~")


def test_declfkc_makes_f4_a_local_function_key():
    """F4's local function is the VT420's Session: bittty has one session, so it does nothing."""
    board, _ = _board()
    board.feed_host_data(b"\x1b[4;1*}")
    assert (_sends(board, "f4"), _sends(board, "f4", A)) == ("", f"{E}[14;3~")


@pytest.mark.parametrize("bad", [b"\x1b[5;2*}", b"\x1b[1;4*}"])
def test_declfkc_skips_a_pair_that_is_not_one(bad):
    board, _ = _board()
    board.feed_host_data(bad + b"\x1b[1;2*}")
    assert (_sends(board, "f1"), _sends(board, "f5")) == (f"{E}[11~", "")


def test_ris_restores_the_local_function_keys():
    board, _ = _board()
    board.feed_host_data(b"\x1b[0;2*}\x1bc")
    assert _sends(board, "f2") == ""


@pytest.mark.parametrize("mode", ['\x1b[61"p\x1b[0;2*}', "\x1b[0;2*}\x1b[?2l"])
def test_f1_to_f4_send_nothing_in_vt100_and_vt52_modes(mode):
    """As the function keys of the terminals before it, which the VT510 RM does not say otherwise of:
    DECLFKC has them send their sequences, and VT100 and VT52 modes have none."""
    board, _ = _board()
    board.feed_host_data(mode.encode())
    assert [_sends(board, f"f{n}", mods) for n in range(1, 5) for mods in (M.NONE, A)] == [""] * 8


@pytest.mark.parametrize("model", [VT220, XTERM])
def test_other_terminals_keep_their_keys(model):
    board, _ = _board(model)
    before = [_sends(board, key, mods) for key in ("f1", "f2", "f6", "up") for mods in (M.NONE, S, C, A)]
    board.feed_host_data(b"\x1b[0;2*}")
    assert [_sends(board, key, mods) for key in ("f1", "f2", "f6", "up") for mods in (M.NONE, S, C, A)] == before
