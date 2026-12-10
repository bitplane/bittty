"""DECSCL's operating levels. xterm 407's (decTerminalID 420) are captured under Xvfb: below a
control's level it is ignored, below a mode's level DECRQM does not know it, and some reports
shrink. DECSCL selects no level above the terminal's own, nor below 61.

DEC's terminals have two levels, VT100 mode and their own, and what VT100 mode ignores is from
each one's manual: the VT220 RM (ch. 4), EK-VT3XX-TP-002 (table 4-1), the VT420 user guide
(ch. 9) and the VT510 RM ("Available in: VT Level 4 mode only")."""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection
from bittty.model import VT220, VT320, VT340, VT420, VT510, XTERM

E = "\x1b"
XOFF_XON = "\x13\x11"  # what the VT420's and VT510's RIS sends
# ANSI DECRQM (IRM); DECRQM of DECOM, DECLRMM, DECKPM, DECKKDM, DECNCSM and DECNRCM; the keyboard
# DSR, DECXCPR, the macro space DSR, DA3 and DECRQSS of DECSCL; then DECSLRM and a CPR.
PROBE = (
    f'{E}[4$p{E}[?6$p{E}[?69$p{E}[?81$p{E}[?59$p{E}[?95$p{E}[?42$p{E}[?26n{E}[?6n{E}[?62n{E}[=c{E}P$q"p{E}\\'
    f"{E}[?69h{E}[5;6s{E}[1;5Habc{E}[6n"
)
LEVEL_4 = (
    f"{E}[4;2$y{E}[?6;2$y{E}[?69;2$y{E}[?81;4$y{E}[?59;4$y{E}[?95;0$y{E}[?42;2$y{E}[?27;1;0;0n{E}[?1;1;1R"
    f'{E}[0000*{{{E}P!|00000000{E}\\{E}P1$r64;1"p{E}\\{E}[2;6R'
)


@pytest.mark.parametrize(
    ("level", "replies"),
    [
        (
            "61",
            f"{E}[?6;2$y{E}[?69;0$y{E}[?81;0$y{E}[?59;0$y{E}[?95;0$y{E}[?42;0$y{E}[?1;1R{E}[1;8R",
        ),
        (
            "62;1",
            f"{E}[?6;2$y{E}[?69;0$y{E}[?81;0$y{E}[?59;0$y{E}[?95;0$y{E}[?42;2$y{E}[?27;1n{E}[?1;1R"
            f'{E}P1$r62;1"p{E}\\{E}[1;8R',
        ),
        (
            "63;1",
            f"{E}[4;2$y{E}[?6;2$y{E}[?69;0$y{E}[?81;0$y{E}[?59;4$y{E}[?95;0$y{E}[?42;2$y{E}[?27;1;0n{E}[?1;1;1R"
            f'{E}P1$r63;1"p{E}\\{E}[1;8R',
        ),
        ("64;1", LEVEL_4),
        ("65;1", LEVEL_4),  # above xterm's own: refused
        ("60", LEVEL_4),  # no level
    ],
)
def test_xterm_operating_levels(level, replies):
    board = Board(width=80, height=24, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f'{E}[{level}"p{PROBE}'.encode())
    assert "".join(wire.data) == replies


def test_a_lower_level_and_back_again():
    """DECSCL soft-resets, so the margins set at level 4 go with it, and come back with level 4."""
    board = Board(width=80, height=24, model=XTERM)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f'{E}[?69h{E}[63;1"p{E}[5;6s{E}[1;5Habc{E}[6n{E}[64;1"p{PROBE}'.encode())
    assert "".join(wire.data) == f"{E}[1;8R" + LEVEL_4.replace("?1;1;1R", "?1;8;1R")  # DECSCL leaves the cursor


def _replies(model, data):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(data.encode())
    return "".join(wire.data)


def _screen(model, data):
    board = Board(width=80, height=24, model=model)
    board.feed_host_data(data.encode())
    return board.blitter.current_page.get_line_text(0).rstrip()


@pytest.mark.parametrize(("model", "level"), [(VT320, "63"), (VT340, "63"), (VT420, "64"), (VT510, "64")])
def test_dec_terminals_power_on_at_their_own_level(model, level):
    """The factory default: level 3 on the VT330 and VT340, level 4 on the VT420 and VT510, 7-bit controls."""
    assert _replies(model, f'{E}P$q"p{E}\\') == f'{E}P0$r{level};1"p{E}\\'


@pytest.mark.parametrize(
    ("model", "asked", "selected"),
    [(VT320, "62", "63"), (VT420, "62", "64"), (VT420, "63", "64"), (VT510, "63", "64")],
)
def test_a_level_between_selects_the_dec_terminals_own(model, asked, selected):
    """A VT300 has no level 2 and a VT400 no level 2 or 3: those levels select its own, which includes them.
    The VT510's change of level is a RIS, which sends XOFF and XON."""
    reset = XOFF_XON if model is VT510 else ""
    assert _replies(model, f'{E}[{asked};1"p{E}P$q"p{E}\\') == f'{reset}{E}P0$r{selected};1"p{E}\\'


@pytest.mark.parametrize(("model", "asked"), [(VT320, "64"), (VT420, "65"), (VT510, "65"), (VT510, "60")])
def test_dec_terminals_select_no_level_above_their_own(model, asked):
    assert _replies(model, f'{E}[{asked};1"p{E}[?6$p') == f"{E}[?6;2$y"


# ECH 2 at the first column, then ICH 1 at the fourth.
EDITS = f"abcdef{E}[1;1H{E}[2X{E}[1;4H{E}[@"


@pytest.mark.parametrize(
    ("model", "level", "line"),
    [
        (VT220, "62", "  c def"),
        (VT220, "61", "abcdef"),
        (VT340, "63", "  c def"),
        (VT340, "61", "abcdef"),
        (VT420, "61", "abc def"),  # its guide marks ECH VT400 mode only, and not ICH
        (VT510, "61", "abcdef"),
    ],
)
def test_vt100_mode_has_no_erase_or_insert_character(model, level, line):
    assert _screen(model, f'{E}[{level};1"p{EDITS}') == line


# DECRQM of DECOM and DECLRMM, DECRQSS of DECSCL, the keyboard DSR, DA3, then DECSTR after DECOM.
REQUESTS = f'{E}[?6$p{E}[?69$p{E}P$q"p{E}\\{E}[?26n{E}[=c{E}[?6h{E}[!p{E}[?6$p'


@pytest.mark.parametrize(
    ("model", "replies"),
    [
        (VT340, ""),  # no DECRQM, DECRQSS, keyboard DSR or DECSTR
        (VT420, f"{E}[?27;1;0;1n"),  # no DECRQM, DECRQSS, DA3 or DECSTR
        # DECLRMM is level 4's, the keyboard's status only sent there, and DA3 is level 4's.
        (VT510, f'{XOFF_XON}{E}[?6;2$y{E}[?69;0$y{E}P0$r61;1"p{E}\\{E}[?27;1n{E}[?6;2$y'),
    ],
)
def test_what_vt100_mode_answers(model, replies):
    assert _replies(model, f'{E}[61"p{REQUESTS}') == replies


def test_the_vt510_resets_hard_on_a_change_of_level():
    """ "When you change the conformance level, the terminal performs a hard reset (RIS)" (VT510 RM)."""
    assert _screen(VT510, f'abc{E}[61"p') == ""
    assert _screen(VT340, f'abc{E}[61"p') == "abc"  # DECSTR, which leaves the screen


# ä and £, the multinational set's 0xE4 and 0xA3; CSI 1 m as the one-character CSI; IND as C1;
# then a character past the 8-bit code table.
EIGHT_BIT = "ä£\u009b1mX\u0084Y一"


@pytest.mark.parametrize(
    ("model", "level", "line"),
    [
        (VT220, "62", "ä£X"),  # bold, and IND takes Y to the next line
        (VT220, "61", "d#mXY一"),  # ESC 1 is nothing, and so is EOT
        (VT340, "63", "ä£X"),
        (VT340, "61", "d#mXY一"),
        (VT420, "61", "ä£X"),  # its guide and the VT510 RM don't say
        (VT510, "61", "ä£X"),
        (XTERM, "61", "ä£X"),  # nor does xterm
    ],
)
def test_vt100_mode_sets_the_8th_bit_of_received_characters_to_zero(model, level, line):
    """VT220 RM table 4-3 and EK-VT3XX-TP-002, level 1: "The terminal sets the eighth bit of all
    received characters to 0." bittty's host sends UTF-8, so the characters are code points; those
    above U+00FF are none of DEC's and stay."""
    assert _screen(model, f'{E}[{level};1"p{EIGHT_BIT}') == line


def test_the_8th_bit_comes_back_with_the_next_character_after_vt100_mode():
    assert _screen(VT340, f'{E}[61"p\u00e4{E}[63;1"p\u00e4') == "dä"


def _keys(model, setup, *events):
    """What each key sends, in turn."""
    board = Board(width=80, height=24, model=model)
    board.feed_host_data(setup.encode())
    return [board.keyboard.sends(event).decode() for event in events]


# The editing keys, F6-F20 with Help (F15) and Do (F16), and a typed DEC Supplemental character;
# then the arrows and PF keys, which every mode has.
KEYS = [
    *(KeyEvent(key) for key in ("find", "insert", "delete", "select", "pageup", "pagedown", "home", "end")),
    *(KeyEvent(f"f{n}") for n in range(6, 21)),
    KeyEvent("help"),
    KeyEvent("menu"),
    KeyEvent("e", text="\u00e9"),
    KeyEvent("up"),
    KeyEvent("pf1"),
]
VT100_MODE_KEYS = [""] * 13 + [E, "\b", "\n"] + [""] * 10 + [f"{E}[A", f"{E}OP"]
VT420_VT100_MODE_KEYS = [*VT100_MODE_KEYS[:-3], "\u00e9", *VT100_MODE_KEYS[-2:]]  # its guide doesn't say ASCII only
VT52_MODE_KEYS = [""] * 13 + [E, "\b", "\n"] + [""] * 9 + ["\u00e9", f"{E}A", f"{E}P"]
FULL_KEYBOARD = [
    *(f"{E}[{n}~" for n in (1, 2, 3, 4, 5, 6, 1, 4, 17, 18, 19, 20, 21, 23, 24, 25, 26, 28, 29, 31, 32, 33, 34)),
    f"{E}[28~",
    f"{E}[29~",
    "\u00e9",
    f"{E}[A",
    f"{E}OP",
]


@pytest.mark.parametrize(
    ("model", "setup", "sent"),
    [
        (VT220, f'{E}[62;1"p', FULL_KEYBOARD),
        (VT220, f'{E}[61"p', VT100_MODE_KEYS),
        (VT340, f'{E}[61"p', VT100_MODE_KEYS),
        (VT420, f'{E}[61"p', VT420_VT100_MODE_KEYS),
        (VT220, f"{E}[?2l", VT52_MODE_KEYS),  # VT52 mode from VT200 mode
        (VT420, f"{E}[?2l", VT52_MODE_KEYS),
        # The VT510 RM doesn't say: it goes as the terminals before it, but for ASCII only, which none says.
        (VT510, f'{E}[61"p', VT420_VT100_MODE_KEYS),
        (VT510, f"{E}[?2l", VT52_MODE_KEYS),
    ],
)
def test_vt100_mode_keyboard(model, setup, sent):
    """VT220 RM table 4-3, EK-VT3XX-TP-002 ("LEVEL 1 (VT100 Mode)" and table 3-4) and the VT420 user
    guide (ch. 9): in VT100 mode the keyboard sends ASCII only, and a key for a DEC Supplemental
    character transfers nothing. In VT100 and VT52 modes the editing keys and the special function
    keys send nothing, except F11, F12 and F13, which send ESC, BS and LF."""
    assert _keys(model, setup, *KEYS) == sent


@pytest.mark.parametrize("model", [VT220, VT340, VT420])
def test_user_defined_keys_only_operate_above_vt100_mode(model):
    """ "User-defined keys (UDKs) are only available in VT300 mode. UDKs do not work in VT100 and VT52
    modes." (EK-VT3XX-TP-002)"""
    shift_f6 = KeyEvent("f6", KeyModifiers.SHIFT)
    level = f'{E}[{model.conformance_level};1"p'
    assert _keys(model, f"{E}P0;1|17/4142{E}\\", shift_f6) == ["AB"]
    assert _keys(model, f'{E}P0;1|17/4142{E}\\{E}[61"p', shift_f6) == [""]
    assert _keys(model, f'{E}P0;1|17/4142{E}\\{E}[61"p{level}', shift_f6) == ["AB"]
    assert _keys(model, f"{E}P0;1|17/4142{E}\\{E}[?2l", shift_f6) == [""]


def test_vt100_mode_keeps_a_paste_whole():
    """A paste is the chrome's, not a key's, so VT100 mode's ASCII-only keyboard leaves it alone."""
    board = Board(width=80, height=24, model=VT220)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(f'{E}[61"p'.encode())
    board.keyboard.input_text("café")
    board.keyboard.input_paste("café")
    assert wire.text == "café"


@pytest.mark.parametrize(("model", "level"), [(VT320, "63"), (VT340, "63"), (VT420, "64")])
def test_decid_is_ignored_at_the_terminals_own_level(model, level):
    """ "In VT300 mode, the terminal ignores DECID" (EK-VT3XX-TP-002), and "In VT400 mode" (the VT420
    RM). In VT100 mode it answers as the primary DA does."""
    assert _replies(model, f'{E}[{level};1"p{E}Z') == ""
    assert _replies(model, f'{E}[61"p{E}Z{E}[c') == model.da1_response * 2


@pytest.mark.parametrize("model", [VT220, VT510])
def test_decid_answers_at_every_level_of_the_vt220_and_vt510(model):
    """The VT510 RM's table 4-7 lists ESC Z in its VT510 and VT100 columns."""
    level = f'{E}[{model.conformance_level};1"p'
    reset = XOFF_XON if model is VT510 else ""  # each change of level is a RIS
    assert _replies(model, f'{level}{E}Z{E}[61"p{E}Z') == reset + model.da1_response + reset + model.da1_response


@pytest.mark.parametrize("model", [VT220, VT510, XTERM])
def test_decid_is_also_the_c1_character_9_10(model):
    """The VT510 RM's C1 table: "DECID 9/10". xterm 407 answers the byte 0x9A too, run in 8-bit mode."""
    assert _replies(model, "\u009a") == model.da1_response
