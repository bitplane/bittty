"""The VT220's and its successors' F1-F5: local function keys that send no codes.

VT220 RM 3.2.4: "The first five keys (F1 through F5) labeled Hold Screen, Print Screen, Set-Up,
Data/Talk, and Break, do not send codes; they are local function keys", in every mode (table 3-4).
The VT320 and VT420 user guides give their functions: Print Screen prints and Ctrl-Print Screen
turns auto print mode on or off; Shift-Break disconnects and Ctrl-Break sends the answerback
message. "The Print Screen key does not work in printer controller mode" (VT320 UU chapter 6).

The VT420 has DECLFKC (VT420 RM chapter 11): F1-F4 perform their local function "either shifted,
unshifted, or with the Ctrl key" (Pf 1, the default), the unshifted key sends its sequence, CSI
11-14 ~ (table 3-6), and nothing with Shift or Ctrl (2), or the key is disabled (3). "Applications
cannot disable the F5 (Break) key."
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection, MemoryPrinter
from bittty.model import VT220, VT320, VT340, VT420

M = KeyModifiers
S, C, A = M.SHIFT, M.CTRL, M.ALT


@pytest.fixture(params=[VT220, VT320, VT340, VT420], ids=lambda model: model.name)
def model(request):
    return request.param


def _board(model):
    board = Board(width=10, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _sends(board, key, mods=M.NONE):
    return board.keyboard.sends(KeyEvent(key, mods)).decode("latin-1")


@pytest.mark.parametrize("mode", [b"", b'\x1b[61"p', b"\x1b[?2l"], ids=["vt200", "vt100", "vt52"])
def test_f1_to_f5_send_nothing(model, mode):
    board, _ = _board(model)
    board.feed_host_data(mode)
    assert [_sends(board, f"f{n}", mods) for n in range(1, 6) for mods in (M.NONE, S, C, A)] == [""] * 20


def test_f6_still_sends(model):
    board, _ = _board(model)
    assert _sends(board, "f6") == "\x1b[17~"


def _printing(model):
    board, wire = _board(model)
    paper = MemoryPrinter()
    board.printer.attach(paper)
    board.feed_host_data(b"top\r\nmid\r\nend\x1b[2;3r\x1b[?19l")  # DECPEX reset: the scrolling region
    return board, wire, paper


def test_print_screen_prints_by_decpex(model):
    board, _, paper = _printing(model)
    board.display.input_key(KeyEvent("f2"))
    assert bytes(paper.data) == b"mid\r\nend\r\n"


def test_print_screen_does_not_work_in_printer_controller_mode(model):
    board, _, paper = _printing(model)
    board.feed_host_data(b"\x1b[5i")
    board.display.input_key(KeyEvent("f2"))
    assert bytes(paper.data) == b""


def test_ctrl_print_screen_toggles_autoprint(model):
    board, _, paper = _printing(model)
    board.display.input_key(KeyEvent("f2", C))
    board.feed_host_data(b"\r\nmore\r\n")
    board.display.input_key(KeyEvent("f2", C))
    board.feed_host_data(b"less\r\n")
    assert bytes(paper.data) == b"top\r\nmore\r\n"  # DECSTBM took the cursor home


def test_ctrl_break_sends_the_answerback_message(model):
    board, wire = _board(model)
    board.console.answerback.set_up("ab")
    board.display.input_key(KeyEvent("f5", C))
    board.display.input_key(KeyEvent("f5"))
    assert "".join(wire.data) == "ab"


# --- the VT420's DECLFKC --- #


def test_the_vt420s_f1_to_f4_are_local_with_shift_ctrl_or_alt():
    """Alt is no modifier on the VT420 unless DECSMKR makes it one."""
    board, _, paper = _printing(VT420)
    board.display.input_key(KeyEvent("f2", S))
    board.display.input_key(KeyEvent("f2", A))
    assert bytes(paper.data) == b"mid\r\nend\r\n" * 2


def test_declfkc_has_the_vt420s_keys_send_unshifted_only():
    board, _ = _board(VT420)
    board.feed_host_data(b"\x1b[0;2*}")
    assert [_sends(board, f"f{n}") for n in range(1, 5)] == [f"\x1b[{code}~" for code in (11, 12, 13, 14)]
    assert [_sends(board, "f1", mods) for mods in (S, C)] == ["", ""]


def test_the_vt420s_f1_to_f4_send_nothing_in_vt100_mode():
    board, _ = _board(VT420)
    board.feed_host_data(b'\x1b[0;2*}\x1b[61"p\x1b[0;2*}')
    assert [_sends(board, f"f{n}") for n in range(1, 5)] == [""] * 4


def test_declfkc_disables_print_screen_and_restores_it():
    board, _, paper = _printing(VT420)
    board.feed_host_data(b"\x1b[2;3*}")
    board.display.input_key(KeyEvent("f2"))
    assert bytes(paper.data) == b""
    board.feed_host_data(b"\x1b[2;0*}")
    board.display.input_key(KeyEvent("f2"))
    assert bytes(paper.data) == b"mid\r\nend\r\n"


def test_declfkc_leaves_break_alone():
    board, wire = _board(VT420)
    board.console.answerback.set_up("ab")
    board.feed_host_data(b"\x1b[5;2*}\x1b[5;3*}")
    assert _sends(board, "f5") == ""
    board.display.input_key(KeyEvent("f5", C))
    assert "".join(wire.data) == "ab"


def test_ris_restores_the_vt420s_local_function_keys():
    board, _ = _board(VT420)
    board.feed_host_data(b"\x1b[0;2*}\x1bc")
    assert _sends(board, "f1") == ""


@pytest.mark.parametrize("older", [VT220, VT320, VT340], ids=lambda model: model.name)
def test_older_terminals_have_no_declfkc(older):
    board, _ = _board(older)
    board.feed_host_data(b"\x1b[0;2*}")
    assert _sends(board, "f1") == ""
