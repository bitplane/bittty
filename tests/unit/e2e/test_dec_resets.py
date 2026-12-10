"""DECSR, the VT420's and VT510's secure reset, and DECTST, the confidence tests from the VT100 on.

DECSR sets the terminal to its power-up state as RIS does, without the disconnect, and confirms
with DECSRC when the host gave it a number (VT510 RM, DECSR and DECSRC). Of DECTST's tests only
the power-up self-test shows anything without loopback connectors: the terminal resets (VT100
user guide, VT102 user guide ch. 5, VT220 RM 4.19.1, VT510 RM).
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, VT100, VT102, VT220, VT320, VT420, VT510, XTERM

E = "\x1b"
DIRTY = f"hello{E}[?6h{E}[2;3r"  # text, origin mode and a scroll region


def _run(model, data):
    board = Board(width=20, height=4, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(data.encode())
    return board, "".join(wire.data)


def _was_reset(board):
    return board.capture_text().strip() == "" and not board.modes.origin_mode and board.blitter.scroll_bottom == 3


@pytest.mark.parametrize("model", [VT420, VT510, BITTTY])
@pytest.mark.parametrize(("pr", "reply"), [("", ""), ("0", f"{E}[0*q"), ("16383", f"{E}[16383*q")])
def test_secure_reset_resets_and_confirms_its_number(model, pr, reply):
    board, replies = _run(model, f"{DIRTY}{E}[{pr}+p")
    assert _was_reset(board)
    assert replies == reply


@pytest.mark.parametrize("model", [VT420, VT510])
def test_secure_reset_works_in_vt100_mode(model):
    """ "DECSR works in all conformance levels (level 1 or higher)." The VT510's change of level is a
    RIS, with XOFF and XON; DECSR sends neither."""
    board, replies = _run(model, f'{E}[61;1"p{DIRTY}{E}[7+p')
    assert _was_reset(board)
    assert replies == ("\x13\x11" if model is VT510 else "") + f"{E}[7*q"


@pytest.mark.parametrize("model", [VT220, VT320, XTERM])
def test_terminals_before_the_vt420_have_no_secure_reset(model):
    board, replies = _run(model, f"{DIRTY}{E}[7+p")
    assert not _was_reset(board)
    assert replies == ""


@pytest.mark.parametrize("model", [VT100, VT102])
@pytest.mark.parametrize(
    ("ps", "resets"), [("", True), ("0", True), ("1", True), ("9", True), ("2", False), ("4", False)]
)
def test_the_vt100s_power_up_self_test_resets_it(model, ps, resets):
    """ESC [ 2 ; Ps y, Ps a sum of weights: 1 the power-up test, 2 and 4 loopback tests, 8 repeat.
    "If Ps is 0, no test is performed but the VT100 is reset." """
    board, _ = _run(model, f"{DIRTY}{E}[2;{ps}y")
    assert _was_reset(board) is resets


@pytest.mark.parametrize("model", [VT220, VT320, VT420, VT510, BITTTY])
@pytest.mark.parametrize(("tests", "resets"), [("0", True), ("1", True), ("2;1", True), ("2", False), ("3;6", False)])
def test_the_power_up_self_test_resets_a_vt220_and_after(model, tests, resets):
    """CSI 4 ; Ps ; ... y, each Ps a test: 0 is all of 1, 2, 3 and 6, and 1 the power-up self-test."""
    board, _ = _run(model, f"{DIRTY}{E}[4;{tests}y")
    assert _was_reset(board) is resets


@pytest.mark.parametrize(("model", "form"), [(VT100, "4;1"), (VT220, "2;1"), (XTERM, "4;1"), (XTERM, "2;1")])
def test_dectst_in_another_form_or_none_does_nothing(model, form):
    board, _ = _run(model, f"{DIRTY}{E}[{form}y")
    assert not _was_reset(board)
