"""The Terminal ID: which terminal a DEC terminal says it is when asked for its primary DA.

On the VT220 it is a Set-Up field that only answers in VT100 mode (VT220 RM 4.17.1.1). The VT510
lets the host choose it with DECTID, CSI Ps , q, in either mode; RIS recalls Set-Up, and with it
the VT510's own ID (VT510 RM). xterm 407 has DECTID only at level 5, which the XTERM model never
reaches: captured under Xvfb, it ignores DECTID at its default decTerminalID of 420.
"""

from dataclasses import replace

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, VT220, VT510, XTERM

E = "\x1b"


def _replies(model, data):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(data.encode())
    return "".join(wire.data)


@pytest.mark.parametrize(
    ("terminal_id", "level", "answer"),
    [
        (None, "61", VT220.da1_response),  # the VT220 ID
        (f"{E}[?1;2c", "61", f"{E}[?1;2c"),  # VT100: "a VT100 terminal with AVO"
        (f"{E}[?1;0c", "61", f"{E}[?1;0c"),  # VT101
        (f"{E}[?6c", "61", f"{E}[?6c"),  # VT102
        (f"{E}[?6c", "62", VT220.da1_response),  # only in VT100 mode
    ],
)
def test_the_vt220s_terminal_id_answers_da_in_vt100_mode(terminal_id, level, answer):
    """Set-Up's Terminal ID chooses the primary DA in VT100 mode. DECID asks the same."""
    model = replace(VT220, vt100_mode_da1=terminal_id)
    assert _replies(model, f'{E}[{level};1"p{E}[c{E}Z') == answer * 2


@pytest.mark.parametrize(
    ("ps", "answer"),
    [
        ("0", f"{E}[?1;2c"),  # VT100
        ("1", f"{E}[?1;0c"),  # VT101
        ("2", f"{E}[?6c"),  # VT102
        ("5", f"{E}[?62;1;2;7;8c"),  # VT220, North American
        ("7", f"{E}[?63;1;2;7;8c"),  # VT320
        ("9", f"{E}[?64;1;2;7;8;9;15;18;21c"),  # VT420
        ("10", VT510.da1_response),  # VT510, the default
    ],
)
def test_dectid_selects_the_vt510s_primary_da(ps, answer):
    assert _replies(VT510, f"{E}[{ps},q{E}[c{E}Z") == answer * 2


@pytest.mark.parametrize("ps", ["", "3", "11"])
def test_an_id_dectid_does_not_list_changes_nothing(ps):
    """As xterm 407 at decTerminalID 525 does."""
    assert _replies(VT510, f"{E}[1,q{E}[{ps},q{E}[c") == f"{E}[?1;0c"


def test_dectid_works_in_vt100_mode():
    """The VT510 RM: it has no effect in VT52 mode, and no other limit. The change of level is a RIS,
    which sends XOFF and XON."""
    assert _replies(VT510, f'{E}[61;1"p{E}[0,q{E}[c') == f"\x13\x11{E}[?1;2c"


@pytest.mark.parametrize(("reset", "answer"), [(f"{E}c", "\x13\x11" + VT510.da1_response), (f"{E}[!p", f"{E}[?1;0c")])
def test_ris_recalls_the_vt510_id_and_decstr_keeps_the_choice(reset, answer):
    """RIS "replaces all set-up features with their saved settings"; DECSTR's table leaves the ID."""
    assert _replies(VT510, f"{E}[1,q{reset}{E}[c") == answer


@pytest.mark.parametrize("model", [XTERM, BITTTY])
def test_models_without_dectid_ignore_it(model):
    assert _replies(model, f"{E}[0,q{E}[c") == model.da1_response
