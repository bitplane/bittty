"""xterm key modifier resources: XTMODKEYS, XTQMODKEYS and XTFMTKEYS.

Fixtures captured from xterm 407 (XTEST key events).
"""

import pytest

from bittty import Board, KeyEvent, KeyModifiers
from bittty.connections import MemoryConnection
from bittty.model import LINUX, XTERM

M = KeyModifiers


def driver(setup="", model=XTERM):
    board = Board(model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(setup.encode())
    wire.data.clear()
    return board, wire


def query(board, wire, resource):
    board.feed_host_data(f"\x1b[?{resource}m".encode())
    return "".join(wire.data.pop() for _ in list(wire.data))


@pytest.mark.parametrize(
    ("setup", "replies"),
    [
        ("", ["0;0", "1;2", "2;2", "3;0", "4;0", "5;0", "6;0", "7;0"]),
        (
            "\x1b[>0;1m\x1b[>1;3m\x1b[>2;0m\x1b[>3;1m\x1b[>4;2m",
            ["0;1", "1;3", "2;0", "3;1", "4;2", "5;0", "6;0", "7;0"],
        ),
        ("\x1b[>1;3m\x1b[>4;2m\x1b[>1m\x1b[>4m", ["0;0", "1;2", "2;2", "3;0", "4;0", "5;0", "6;0", "7;0"]),  # reset one
        ("\x1b[>1;3m\x1b[>4;2m\x1b[>m", ["0;0", "1;3", "2;2", "3;0", "4;2", "5;0", "6;0", "7;0"]),  # no reset-all
        ("\x1b[>1;9m", ["0;0", "1;9", "2;2", "3;0", "4;0", "5;0", "6;0", "7;0"]),  # stored as sent
        ("\x1b[>1;3m\x1b[>2;0m\x1b[>4;2m\x1b[!p", ["0;0", "1;2", "2;2", "3;0", "4;0", "5;0", "6;0", "7;0"]),  # DECSTR
        ("\x1b[>1;3m\x1b[>2;0m\x1b[>4;2m\x1bc", ["0;0", "1;2", "2;2", "3;0", "4;0", "5;0", "6;0", "7;0"]),  # RIS
    ],
)
def test_xtqmodkeys_reports_each_resource(setup, replies):
    board, wire = driver(setup)
    assert [query(board, wire, resource) for resource in range(8)] == [f"\x1b[>{reply}m" for reply in replies]


def test_xtqmodkeys_answers_each_parameter_and_an_unknown_resource_with_65535():
    """xterm 407: CSI ? 8 ; m ; 1 ; 4 m answers four times; an absent or unknown value is DEFAULT, sent unsigned."""
    board, wire = driver()
    board.feed_host_data(b"\x1b[?8m\x1b[?m\x1b[?1;4m")
    assert wire.data == ["\x1b[>8;65535m", "\x1b[>65535;65535m", "\x1b[>1;2m", "\x1b[>4;0m"]


def test_xtqfmtkeys_answers_in_xtfmtkeys_form():
    """xterm 407: CSI > Pp g, whose reply restores the format (ctlseqs gives CSI ? Pp g; the parse table does not)."""
    board, wire = driver("\x1b[>4;1f\x1b[>1;3f")
    board.feed_host_data(b"\x1b[>0;1;4;5;8g\x1b[>g")
    assert "".join(wire.data) == "\x1b[>0;0f\x1b[>1;3f\x1b[>4;1f\x1b[>5;0f\x1b[>8;65535f\x1b[>65535;65535f"


def test_a_private_tab_clear_is_nothing_on_xterm():
    """CSI ? g is in no parse table of xterm 407's: not TBC, and not answered."""
    board, wire = driver()
    board.feed_host_data(b"\x1b[9G\x1b[?0g\x1b[?3g")
    assert wire.data == [] and 8 in board.cursor.tab_stops


def test_query_is_not_sgr_on_a_terminal_without_modifier_resources():
    board, wire = driver(model=LINUX)
    board.feed_host_data(b"\x1b[?4mX")
    assert wire.data == []
    assert board.blitter.current_page.get_cell(0, 0)[0].underline is None


UP, END, F1, F5, F13 = "up", "end", "f1", "f5", "f13"


@pytest.mark.parametrize(
    ("setup", "key", "mods", "sent"),
    [
        # modifyCursorKeys
        ("\x1b[>1;0m", UP, M.SHIFT, "\x1b[2A"),
        ("\x1b[>1;0m", END, M.SHIFT, "\x1b[2F"),
        ("\x1b[>1;0m\x1b[?1h", UP, M.SHIFT, "\x1bO2A"),  # modifier first, SS3 kept
        ("\x1b[>1;1m\x1b[?1h", UP, M.SHIFT, "\x1b[2A"),  # modifier first, CSI prefix
        ("\x1b[>1;2m\x1b[?1h", UP, M.SHIFT, "\x1b[1;2A"),
        ("\x1b[>1;3m", UP, M.CTRL, "\x1b[>1;5A"),
        ("\x1b[>1;3m", END, M.SHIFT, "\x1b[>1;2F"),
        ("\x1b[>1;3m", "insert", M.CTRL, "\x1b[2;5~"),  # the editing keypad already has a parameter
        ("\x1b[>1;3m", UP, M.NONE, "\x1b[A"),
        ("\x1b[>1;4m", UP, M.SHIFT, "\x1b[27;2;57938~"),
        ("\x1b[>1;4m", UP, M.NONE, "\x1b[27;1;57938~"),
        ("\x1b[>1;4m", END, M.SHIFT, "\x1b[27;2;57943~"),
        ("\x1b[>1;4m", "insert", M.CTRL, "\x1b[27;5;57955~"),
        ("\x1b[>1;4m", "delete", M.SHIFT, "\x1b[27;2;127~"),
        ("\x1b[>1;4m", "find", M.SHIFT, "\x1b[27;2;57960~"),
        ("\x1b[>1;4m", F1, M.SHIFT, "\x1b[1;2P"),  # function keys follow their own resource
        ("\x1b[>1;9m", UP, M.NONE, "\x1b[27;1;57938~"),
        # modifyFunctionKeys
        ("\x1b[>2;0m", F1, M.SHIFT, "\x1bO2P"),
        ("\x1b[>2;0m", F5, M.SHIFT, "\x1b[15;2~"),
        ("\x1b[>2;1m", F1, M.CTRL, "\x1b[5P"),
        ("\x1b[>2;3m", F1, M.SHIFT, "\x1b[>1;2P"),
        ("\x1b[>2;3m", F13, M.CTRL, "\x1b[>25;5~"),
        ("\x1b[>2;3m", F5, M.NONE, "\x1b[15~"),
        ("\x1b[>2;4m", F1, M.NONE, "\x1b[27;1;58046~"),
        ("\x1b[>2;4m", F5, M.SHIFT, "\x1b[27;2;58050~"),
        ("\x1b[>2;4m", F13, M.CTRL, "\x1b[27;5;58058~"),
        ("\x1b[>2;4m", UP, M.SHIFT, "\x1b[1;2A"),
        # XTFMTKEYS: formatCursorKeys and formatFunctionKeys
        ("\x1b[>1;4m\x1b[>1;1f", UP, M.SHIFT, "\x1b[57938;2u"),
        ("\x1b[>2;4m\x1b[>2;1f", F5, M.SHIFT, "\x1b[58050;2u"),
        ("\x1b[>2;4m\x1b[>2;1f", F1, M.NONE, "\x1b[58046;1u"),
    ],
)
def test_modifier_resources_shape_special_keys(setup, key, mods, sent):
    board, wire = driver(setup)
    board.display.input_key(KeyEvent(key, mods))
    assert "".join(wire.data) == sent


@pytest.mark.parametrize(
    ("setup", "sent"),
    [
        ("\x1b[>4;2m", "\x1b[27;5;97~"),
        ("\x1b[>4;2m\x1b[>4;1f", "\x1b[97;5u"),  # formatOtherKeys
        ("\x1b[>4;2m\x1b[>4;1f\x1b[>4f", "\x1b[27;5;97~"),  # reset one
        ("\x1b[>4;2m\x1b[>4;1f\x1b[>f", "\x1b[97;5u"),  # no reset-all
        ("\x1b[>4;2m\x1b[>4;1f\x1b[!p\x1b[>4;2m", "\x1b[27;5;97~"),  # DECSTR restores the format
    ],
)
def test_format_other_keys(setup, sent):
    board, wire = driver(setup)
    board.display.input_key(KeyEvent("a", M.CTRL))
    assert "".join(wire.data) == sent


@pytest.mark.parametrize(
    ("event", "sent"),
    [
        (KeyEvent("a", M.ALT, text="a"), "\x1b[97;3u"),
        (KeyEvent("a", M.CTRL | M.SHIFT, shifted_key="A"), "\x1b[65;6u"),
        (KeyEvent("tab", M.CTRL), "\x1b[9;5u"),
        (KeyEvent("1", M.CTRL), "\x1b[49;5u"),
    ],
)
def test_format_other_keys_uses_csi_u(event, sent):
    board, wire = driver("\x1b[>4;2m\x1b[>4;1f")
    board.display.input_key(event)
    assert "".join(wire.data) == sent


def test_the_string_keys_resource_can_be_set():
    """xterm 407 sets modifyStringKeys (5), reserved as it is."""
    board, wire = driver("\x1b[>5;1m")
    assert query(board, wire, 5) == "\x1b[>5;1m"


@pytest.mark.parametrize(
    ("setup", "resource", "reply"),
    [
        ("\x1b[>1n", 1, "1;65535"),  # CSI > Ps n disables a resource: -1, sent unsigned
        ("\x1b[>n", 2, "2;65535"),  # with none, modifyFunctionKeys
        ("\x1b[>4n", 4, "4;65535"),
        ("\x1b[>5n", 5, "5;65535"),
        ("\x1b[>1n\x1b[>1;3m", 1, "1;3"),
        ("\x1b[>1n\x1b[>1m", 1, "1;2"),  # XTMODKEYS without a value restores it
    ],
)
def test_a_resource_is_disabled(setup, resource, reply):
    board, wire = driver(setup)
    assert query(board, wire, resource) == f"\x1b[>{reply}m"


@pytest.mark.parametrize(
    ("setup", "key", "mods", "sent"),
    [
        ("\x1b[>1n", "up", M.SHIFT | M.CTRL, "\x1b[A"),  # cursor keys lose their modifiers
        ("\x1b[>n", "f1", M.SHIFT, "\x1b[23~"),  # and function keys become later ones: shift adds 10
        ("\x1b[>n", "f1", M.CTRL, "\x1b[42~"),  # control 20
        ("\x1b[>n", "f2", M.CTRL | M.SHIFT, "\x1b[53~"),  # both 30
        ("\x1b[>n", "f5", M.ALT, "\x1b[15~"),  # and the other modifiers go
        ("\x1b[>n", "insert", M.SHIFT, "\x1b[2;2~"),  # the editing keypad keeps them: not a function key
        ("\x1b[>1n", "pageup", M.SHIFT, "\x1b[5;2~"),  # nor a cursor key
        ("\x1b[>4;2m\x1b[>4n", "a", M.CTRL, "\x01"),  # modifyOtherKeys disabled is off
    ],
)
def test_a_disabled_resource_sends_keys_without_modifiers(setup, key, mods, sent):
    """xterm 407's input.c: mfkNone drops the modifier parameter (modifyCursorKey), and shift and
    control pick a function key ctrlFKeys (10) or twice that further on. The editing keypad's
    modifiers are taken off only for a function key."""
    board, wire = driver(setup)
    board.display.input_key(KeyEvent(key, mods))
    assert "".join(wire.data) == sent
