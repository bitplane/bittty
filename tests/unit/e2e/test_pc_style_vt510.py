"""The VT510's enhanced PC keyboard in PC style, its factory default, and in VT style (VT510 RM ch. 8).

PC style (8.2.1): Home sends CSI H and Delete DEL (table 8-2), the numeric keypad sends editing
sequences with Num Lock off and numerals with it on, Shift reversing it (table 8-4), F1-F5 send
their sequences, and the local functions move to Scroll Lock and Print Screen (table 8-5). In
application mode the keypad sends the VT layout's sequences, its Num Lock, /, * and - keys PF1-PF4
and + the comma's (table 8-3). VT style is table 8-3 in numeric mode too, and the VT layout's
editing and local function keys. Neither changes the VT keyboard.
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers, MemoryConnection, MemoryPrinter
from bittty.model import VT510

E = "\x1b"
CSI, SS3, DEL = E + "[", E + "O", "\x7f"
M = KeyModifiers
S, C, A = M.SHIFT, M.CTRL, M.ALT
PC_LAYOUT, NUM_LOCK, APPLICATION = f"{E}[2;1 }}", f"{E}[?108h", f"{E}="


def _board(setup=PC_LAYOUT, *, pc_style=True):
    board = Board(width=10, height=3, model=VT510)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.keyboard.pc_style = pc_style
    board.feed_host_data(setup.encode())
    return board, wire


def _sends(board, key, mods=M.NONE):
    return board.keyboard.sends(KeyEvent(key, mods)).decode("latin-1")


def test_pc_style_is_the_pc_keyboards_factory_default():
    assert Board(width=10, height=3, model=VT510).keyboard.pc_style


@pytest.mark.parametrize(
    ("key", "mods", "pc_style", "vt_style"),
    [
        ("home", M.NONE, f"{CSI}H", f"{CSI}1~"), ("delete", M.NONE, DEL, f"{CSI}3~"),
        ("home", S, f"{CSI}H", f"{CSI}1~"),  # Shift is not coded for the editing keys
        ("insert", M.NONE, f"{CSI}2~", f"{CSI}2~"), ("end", M.NONE, f"{CSI}4~", f"{CSI}4~"),
        ("pageup", M.NONE, f"{CSI}5~", f"{CSI}5~"), ("pagedown", M.NONE, f"{CSI}6~", f"{CSI}6~"),
        ("home", C, f"{CSI}1;5~", f"{CSI}1;5~"), ("delete", A, f"{CSI}3;3~", f"{CSI}3;3~"),  # DECFNK's
    ],
)  # fmt: skip
def test_table_8_2_editing_keys(key, mods, pc_style, vt_style):
    assert _sends(_board()[0], key, mods) == pc_style
    assert _sends(_board(pc_style=False)[0], key, mods) == vt_style


def test_the_vt_keyboard_keeps_the_vt_layouts_keys():
    board, _ = _board("")
    assert (_sends(board, "home"), _sends(board, "delete")) == (f"{CSI}1~", f"{CSI}3~")


# Each keypad key, by both of the chrome's names for it: Num Lock's, not the chrome's, says which it sends.
KEYPAD = [
    ("kp_insert", "kp_0", f"{CSI}2~", "0"), ("kp_end", "kp_1", f"{CSI}4~", "1"),
    ("kp_down", "kp_2", f"{CSI}B", "2"), ("kp_pagedown", "kp_3", f"{CSI}6~", "3"),
    ("kp_left", "kp_4", f"{CSI}D", "4"), ("kp_begin", "kp_5", "", "5"),
    ("kp_right", "kp_6", f"{CSI}C", "6"), ("kp_home", "kp_7", f"{CSI}H", "7"),
    ("kp_up", "kp_8", f"{CSI}A", "8"), ("kp_pageup", "kp_9", f"{CSI}5~", "9"),
    ("kp_delete", "kp_decimal", DEL, "."),
]  # fmt: skip


@pytest.mark.parametrize(("editing", "numeral", "off", "on"), KEYPAD)
def test_table_8_4_num_lock_chooses_editing_keys_or_numerals(editing, numeral, off, on):
    board, _ = _board()
    assert [_sends(board, key, mods) for key in (editing, numeral) for mods in (M.NONE, S)] == [off, on] * 2
    board.feed_host_data(NUM_LOCK.encode())
    assert [_sends(board, key, mods) for key in (editing, numeral) for mods in (M.NONE, S)] == [on, off] * 2


@pytest.mark.parametrize("lock", ["", NUM_LOCK])
def test_table_8_4_the_top_row_plus_and_enter_send_themselves(lock):
    board, _ = _board(PC_LAYOUT + lock)
    keys = ("num_lock", "kp_divide", "kp_multiply", "kp_subtract", "kp_add", "kp_enter")
    assert [_sends(board, key) for key in keys] == ["", "/", "*", "-", "+", "\r"]


APPLICATION_KEYS = {
    "num_lock": f"{SS3}P", "kp_divide": f"{SS3}Q", "kp_multiply": f"{SS3}R", "kp_subtract": f"{SS3}S",
    "kp_add": f"{SS3}l", "kp_decimal": f"{SS3}n", "kp_delete": f"{SS3}n", "kp_enter": f"{SS3}M",
    "kp_0": f"{SS3}p", "kp_insert": f"{SS3}p", "kp_end": f"{SS3}q", "kp_5": f"{SS3}u", "kp_begin": f"{SS3}u",
    "kp_9": f"{SS3}y",
}  # fmt: skip


@pytest.mark.parametrize("pc_style", [True, False])
@pytest.mark.parametrize("lock", ["", NUM_LOCK])
def test_table_8_3_application_mode_is_the_vt_layouts_in_either_style(pc_style, lock):
    board, _ = _board(PC_LAYOUT + APPLICATION + lock, pc_style=pc_style)
    assert {key: _sends(board, key) for key in APPLICATION_KEYS} == APPLICATION_KEYS


@pytest.mark.parametrize("lock", ["", NUM_LOCK])
def test_table_8_3_vt_style_numeric_mode(lock):
    board, _ = _board(PC_LAYOUT + lock, pc_style=False)
    keys = ("num_lock", "kp_divide", "kp_multiply", "kp_subtract", "kp_add", "kp_enter", "kp_end", "kp_1")
    assert [_sends(board, key) for key in keys] == [f"{SS3}P", f"{SS3}Q", f"{SS3}R", f"{SS3}S", "+", "\r", "1", "1"]


def test_the_chromes_num_lock_sets_the_terminals():
    board, wire = _board()
    board.display.input_key(KeyEvent("kp_1", M.NUM_LOCK))
    board.display.input_key(KeyEvent("kp_end"))
    assert "".join(wire.data) == f"1{CSI}4~"


# --- Table 8-5: the local function keys --- #


def _printing(pc_style=True):
    board, wire = _board(pc_style=pc_style)
    paper = MemoryPrinter()
    board.printer.attach(paper)
    board.feed_host_data(b"top\r\nmid\r\nend\x1b[2;3r\x1b[?19l")  # DECPEX reset: the scrolling region
    return board, wire, paper


def test_pc_style_print_screen_prints():
    board, _, paper = _printing()
    board.display.input_key(KeyEvent("print_screen"))
    assert bytes(paper.data) == b"mid\r\nend\r\n"
    paper.data.clear()
    board.display.input_key(KeyEvent("print_screen", S))  # Print Composed Main Display
    assert bytes(paper.data) == b"top\r\nmid\r\nend\r\n"


def test_pc_style_ctrl_print_screen_toggles_autoprint():
    board, _, paper = _printing()
    board.display.input_key(KeyEvent("print_screen", C))
    board.feed_host_data(b"\r\nmore\r\n")
    assert bytes(paper.data) == b"top\r\nmore\r\n"


def test_pc_style_scroll_lock_holds_the_screen():
    board, _ = _board()
    board.display.input_key(KeyEvent("scroll_lock"))
    board.feed_host_data(b"held")
    assert board.capture_text().strip() == ""
    board.display.input_key(KeyEvent("scroll_lock"))
    assert board.capture_text().strip() == "held"


@pytest.mark.parametrize("declfkc", ["", f"{E}[0;3*}}"])  # DECLFKC is the VT style's F1-F4
def test_pc_style_f1_to_f5_send_their_sequences(declfkc):
    board, wire = _board(PC_LAYOUT + declfkc)
    board.feed_host_data(b"hello")
    for n in range(1, 6):
        board.display.input_key(KeyEvent(f"f{n}"))
    board.display.input_key(KeyEvent("f3", C))  # not Hard Reset
    assert "".join(wire.data) == f"{CSI}11~{CSI}12~{CSI}13~{CSI}14~{CSI}15~{CSI}13;5~"
    assert board.capture_text().strip() == "hello"


def test_vt_style_keeps_the_vt_keyboards_local_function_keys():
    """8.3: "In VT Style, F13 (Print Screen), F14 (Scroll Lock), and F15 (Pause) send their
    corresponding function key sequences." F15 is Help."""
    board, wire, paper = _printing(pc_style=False)
    for key in ("print_screen", "scroll_lock", "pause", "f2"):
        board.display.input_key(KeyEvent(key))
    board.display.input_key(KeyEvent("print_screen", C))
    assert bytes(paper.data) == b"mid\r\nend\r\n"
    assert "".join(wire.data) == f"{CSI}25~{CSI}26~{CSI}28~{CSI}25;5~"


@pytest.mark.parametrize(("setup", "sent"), [(PC_LAYOUT, f"{CSI}Z"), ("", "\t")])
def test_shift_tab_is_cbt_on_the_pc_keyboard(setup, sent):
    """8.4.3: "With an enhanced PC keyboard, pressing Shift/Tab causes a CBT sequence, CSI Z, to be
    transmitted. A horizontal tabulation code (HT, 0/9) is transmitted when a VT keyboard is used." """
    for pc_style in (True, False):
        assert _sends(_board(setup, pc_style=pc_style)[0], "tab", S) == sent


# --- Caps Lock held: keyboard extension (8.3, 8.4.2, tables 8-3 and 8-5) --- #

CAPS_DOWN, CAPS_UP = KeyEvent("caps_lock"), KeyEvent("caps_lock", M.CAPS_LOCK, "release")


def _extended(board, *events):
    """Each event with Caps Lock held, the chrome's lock having toggled on its press."""
    board.display.input_key(CAPS_DOWN)
    for event in events:
        board.display.input_key(event)
    board.display.input_key(CAPS_UP)


def _a(board):
    return board.keyboard.sends(KeyEvent("a", M.CAPS_LOCK, text="A", shifted_key="A"))


@pytest.mark.parametrize("pc_style", [True, False])
def test_caps_lock_with_f1_to_f10_sends_f11_to_f20(pc_style):
    board, wire = _board(pc_style=pc_style)
    _extended(board, KeyEvent("f1"), KeyEvent("f5", C), KeyEvent("f10"))
    board.display.input_key(KeyEvent("f11"))
    assert "".join(wire.data) == f"{CSI}23~{CSI}28;5~{CSI}34~{CSI}23~"  # F15 is Help


def test_pressing_and_releasing_caps_lock_toggles_the_terminals_lock():
    """The terminal's lock goes by the key, not by the chrome's lock it reports."""
    board, _ = _board()
    _extended(board)
    assert (board.modes.caps_lock_mode, _a(board)) == (True, b"A")
    board.display.input_key(KeyEvent("caps_lock", M.CAPS_LOCK))
    board.display.input_key(KeyEvent("caps_lock", event_type="release"))
    assert (board.modes.caps_lock_mode, _a(board)) == (False, b"a")


def test_an_extension_keystroke_does_not_toggle_the_lock():
    """8.4.2: "The lock state is not toggled when an extension keystroke is pressed." """
    board, _ = _board()
    _extended(board, KeyEvent("f1", M.CAPS_LOCK))
    assert (board.modes.caps_lock_mode, _a(board)) == (False, b"a")


def test_pc_style_extension_local_functions():
    """Table 8-5, PC style: Ctrl with Lock and Print Screen resets hard, and Ctrl with Lock and Pause
    answers back. Set-Up, Break and Disconnect are Lock with Print Screen, with Pause, and Shift with
    Lock and Pause, which bittty does not have: they do nothing, and print nothing."""
    board, wire, paper = _printing()
    board.console.answerback.set_up("ab")
    _extended(board, KeyEvent("print_screen"), KeyEvent("pause"), KeyEvent("pause", S), KeyEvent("pause", C))
    assert (bytes(paper.data), "".join(wire.data), board.capture_text().strip()) == (b"", "ab", "top\nmid\nend")
    _extended(board, KeyEvent("print_screen", C))
    assert board.capture_text().strip() == ""


@pytest.mark.parametrize(
    ("setup", "pc_style", "sent"),
    [(APPLICATION, True, f"{SS3}m"), (APPLICATION, False, f"{SS3}m"), ("", False, "-"), ("", True, "+")],
)
def test_table_8_3_caps_lock_with_plus_is_the_vt_layouts_minus(setup, pc_style, sent):
    """Table 8-4, PC style's numeric mode, has no such key: + is +."""
    board, wire = _board(PC_LAYOUT + setup, pc_style=pc_style)
    _extended(board, KeyEvent("kp_add"))
    assert "".join(wire.data) == sent


def test_asking_what_a_key_sends_holds_no_caps_lock():
    board, _ = _board()
    board.keyboard.sends(CAPS_DOWN)
    assert (_sends(board, "f1"), board.modes.caps_lock_mode) == (f"{CSI}11~", False)


def test_the_vt_keyboard_has_no_extension_keys():
    board, wire = _board("")
    _extended(board, KeyEvent("f6"))
    assert "".join(wire.data) == f"{CSI}17~"


# --- The Num Lock key (table 8-5: Num Lock State in both styles, VT/IBM Style with Lock) --- #


@pytest.mark.parametrize(("pc_style", "sent"), [(True, ""), (False, f"{SS3}P")])
def test_the_num_lock_key_toggles_the_terminals_lock_in_either_style(pc_style, sent):
    """In VT style the key is PF1 too (table 8-3). Once the chrome reports the key, the terminal goes by
    it, not by the chrome's lock: a press toggles it, and neither a release nor the flag does."""
    board, wire = _board(pc_style=pc_style)
    board.display.input_key(KeyEvent("num_lock"))
    board.display.input_key(KeyEvent("num_lock", M.NUM_LOCK, "release"))
    assert (board.modes.num_lock_mode, "".join(wire.data)) == (True, sent)
    board.display.input_key(KeyEvent("num_lock", M.NUM_LOCK))
    board.display.input_key(KeyEvent("kp_end", M.NUM_LOCK))
    assert board.modes.num_lock_mode is False


def test_the_num_lock_key_chooses_the_keypads_legends():
    board, wire = _board()
    board.display.input_key(KeyEvent("num_lock"))
    board.display.input_key(KeyEvent("kp_end"))
    board.display.input_key(KeyEvent("num_lock", M.NUM_LOCK))
    board.display.input_key(KeyEvent("kp_end", M.NUM_LOCK))
    assert "".join(wire.data) == f"1{CSI}4~"


@pytest.mark.parametrize("pc_style", [True, False])
def test_lock_with_num_lock_toggles_vt_and_pc_style(pc_style):
    """Table 8-5's function 53, ± VT/IBM Style. It is an extension keystroke: neither lock toggles,
    and Num Lock sends nothing."""
    board, wire = _board(pc_style=pc_style)
    _extended(board, KeyEvent("num_lock"))
    assert board.keyboard.pc_style is not pc_style
    assert (board.modes.num_lock_mode, board.modes.caps_lock_mode, "".join(wire.data)) == (False, False, "")


def test_asking_what_num_lock_sends_toggles_nothing():
    board, _ = _board(pc_style=False)
    assert (_sends(board, "num_lock"), board.modes.num_lock_mode) == (f"{SS3}P", False)


@pytest.mark.parametrize(("setup", "up"), [(f'{E}[61"p' + PC_LAYOUT, f"{CSI}A"), (PC_LAYOUT + f"{E}[?2l", f"{E}A")])
def test_pc_styles_editing_keys_send_nothing_in_vt100_and_vt52_modes(setup, up):
    """As the VT keyboard's editing keys, and the terminals' before it; the keypad's arrows are the
    mode's arrows, and Delete's DEL is ASCII."""
    board, _ = _board(setup)
    assert [_sends(board, key) for key in ("home", "kp_1", "kp_0", "kp_8", "delete")] == ["", "", "", up, DEL]
