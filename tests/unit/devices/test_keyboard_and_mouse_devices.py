import io

from bittty import Board, MemoryConnection, constants
from bittty.connections import StreamConnection
from bittty.keyboard import KeyEvent, KeyModifiers
from bittty.model import XTERM
from bittty.mouse import MouseButton, MouseEvent


def board_with_pty():
    board = Board(width=20, height=5)
    board.host.attach(MemoryConnection())
    return board


def test_keyboard_device_encodes_keys_and_application_cursor_mode():
    board = board_with_pty()

    board.display.input_key(KeyEvent("up"))
    board.modes.cursor_application_mode = True
    board.display.input_key(KeyEvent("down"))
    board.display.input_key(KeyEvent("a", KeyModifiers.CTRL))

    assert board.host.connection.data == ["\x1b[A", "\x1bOB", "\x01"]
    assert board.host.connection is board.host.connection


def test_keyboard_device_encodes_function_and_numpad_keys():
    board = board_with_pty()

    board.display.input_key(KeyEvent("f1"))
    board.display.input_key(KeyEvent("f5", KeyModifiers.CTRL))
    board.display.input_key(KeyEvent("kp_5"))
    board.modes.numeric_keypad = False
    board.display.input_key(KeyEvent("kp_enter"))

    assert board.host.connection.data == ["\x1bOP", "\x1b[15;5~", "5", "\x1bOM"]


def test_keyboard_device_backarrow_mode():
    board = board_with_pty()

    board.display.input_key(KeyEvent(constants.BS))
    board.modes.backarrow_key_sends_bs = True
    board.display.input_key(KeyEvent(constants.BS))

    assert board.host.connection.data == [constants.DEL, constants.BS]


def test_alt_sends_escape_for_plain_and_control_characters():
    board = board_with_pty()
    board.modes.alt_sends_escape = True

    board.display.input_key(KeyEvent("x", KeyModifiers.ALT))
    board.display.input_key(KeyEvent("c", KeyModifiers.ALT | KeyModifiers.CTRL))

    assert board.host.connection.data == ["\x1bx", "\x1b\x03"]


def test_alt_sends_escape_beats_modify_other_keys_level_one():
    """xterm filterAltMeta: at level 1 an escape-prefixed or bare Alt stays legacy; level 2 reports it."""
    board = board_with_pty()
    board.modes.alt_sends_escape = True
    board.feed_host_data(b"\x1b[>4;1m")
    board.display.input_key(KeyEvent("x", KeyModifiers.ALT))
    board.feed_host_data(b"\x1b[>4;2m")
    board.display.input_key(KeyEvent("x", KeyModifiers.ALT))

    assert board.host.connection.data == ["\x1bx", "\x1b[27;3;120~"]


def test_meta_sets_the_eighth_bit_as_a_utf8_character():
    """xterm 407 in a UTF-8 locale: Meta-x is U+00F8, not a lone 0xF8 byte."""
    output = io.BytesIO()
    board = Board(model=XTERM)
    board.host.attach(StreamConnection(io.BytesIO(), output))

    board.display.input_key(KeyEvent("x", KeyModifiers.META))

    assert output.getvalue() == b"\xc3\xb8"


def test_meta_sends_escape_takes_precedence_over_eight_bit_input():
    board = board_with_pty()
    board.modes.eight_bit_input = True
    board.modes.meta_sends_escape = True

    board.display.input_key(KeyEvent("x", KeyModifiers.META))

    assert board.host.connection.data == ["\x1bx"]


def test_meta_policy_beats_modify_other_keys_level_one():
    board = board_with_pty()
    board.modes.eight_bit_input = True
    board.modes.meta_sends_escape = True
    board.feed_host_data(b"\x1b[>4;1m")
    board.display.input_key(KeyEvent("x", KeyModifiers.META))
    board.feed_host_data(b"\x1b[>4;2m")
    board.display.input_key(KeyEvent("x", KeyModifiers.META))

    assert board.host.connection.data == ["\x1bx", "\x1b[27;9;120~"]


def test_alt_on_cursor_keys_stays_a_modifier_parameter():
    """xterm 407: neither mode 1035 nor 1039 turns Alt-Up into an ESC prefix."""
    board = board_with_pty()

    board.display.input_key(KeyEvent("up", KeyModifiers.ALT))
    board.modes.special_modifiers = False
    board.display.input_key(KeyEvent("up", KeyModifiers.ALT))
    board.modes.alt_sends_escape = True
    board.display.input_key(KeyEvent("up", KeyModifiers.ALT))

    assert board.host.connection.data == ["\x1b[1;3A"] * 3


def test_mouse_device_caches_position_and_gates_tracking():
    board = board_with_pty()
    mouse = board.mouse

    board.display.input_mouse(MouseEvent(10, 5, "press", MouseButton.LEFT))
    assert (mouse.x, mouse.y) == (10, 5)
    assert board.host.connection.data == []

    board.parser.feed("\x1b[?1000h")
    board.parser.feed("\x1b[?1006h")
    board.display.input_mouse(MouseEvent(10, 5, "press", MouseButton.LEFT, KeyModifiers.SHIFT))

    assert board.host.connection.data == ["\x1b[<4;10;5M"]


def test_mouse_device_move_requires_any_tracking():
    board = board_with_pty()
    board.parser.feed("\x1b[?1000h")
    board.parser.feed("\x1b[?1006h")

    board.display.input_mouse(MouseEvent(1, 2, "move"))
    assert board.host.connection.data == []

    board.parser.feed("\x1b[?1003h")
    board.display.input_mouse(MouseEvent(1, 2, "move"))
    assert board.host.connection.data == ["\x1b[<35;1;2M"]


def test_mouse_pointer_is_a_register_not_a_composite():
    """The pointer lives in board registers for the chrome to render; video stays pure."""
    board = Board(width=20, height=10)

    board.mouse.show = True
    board.mouse.x = 5
    board.mouse.y = 3

    assert (board.mouse.x, board.mouse.y, board.mouse.show) == (5, 3, True)
    lines = board.capture_pane().split("\n")
    assert lines[2][4] == " "  # nothing composited into video memory


def test_input_mouse_basic():
    """Test basic mouse input functionality."""
    board = Board(width=80, height=24)

    # Enable mouse tracking
    board.parser.feed("\x1b[?1000h")

    # Test mouse press
    board.display.input_mouse(MouseEvent(10, 5, "press", MouseButton.MIDDLE))

    # Mouse position should be cached
    assert board.mouse.x == 10
    assert board.mouse.y == 5


def test_input_mouse_sgr_mode():
    """Test mouse input with SGR mode."""
    board = Board(width=80, height=24)

    # Enable SGR mouse mode
    board.parser.feed("\x1b[?1006h")
    board.parser.feed("\x1b[?1000h")

    # Test mouse press with modifiers
    modifiers = KeyModifiers.SHIFT | KeyModifiers.CTRL
    board.display.input_mouse(MouseEvent(15, 8, "press", MouseButton.MIDDLE, modifiers))

    # Should handle the input without errors
    assert board.mouse.x == 15
    assert board.mouse.y == 8


def test_mouse_device_legacy_encoding_without_sgr():
    """Mode 1000 without 1006 reports in the X10 byte encoding, not silence.

    X10 reports are bytes, not text: the coordinates are 8-bit and a real PTY
    takes them through write_bytes. This asserted str while the old test double
    lacked write_bytes and HostPort fell back to a latin-1 decode — a path no
    real connection takes.
    """
    board = board_with_pty()
    board.parser.feed("\x1b[?1000h")

    board.display.input_mouse(MouseEvent(10, 5, "press", MouseButton.LEFT))
    assert board.host.connection.data == [b"\x1b[M" + bytes((32 + 0, 32 + 10, 32 + 5))]

    board.host.connection.data.clear()
    board.display.input_mouse(MouseEvent(10, 5, "release", MouseButton.LEFT))
    # A legacy release cannot name its button: low bits are 3.
    assert board.host.connection.data == [b"\x1b[M" + bytes((32 + 3, 32 + 10, 32 + 5))]


def test_legacy_mouse_uses_raw_bytes_on_a_real_pty_connection():
    output = io.BytesIO()
    board = Board(width=300, height=20)
    board.host.attach(StreamConnection(io.BytesIO(), output))
    board.parser.feed("\x1b[?1000h")

    board.display.input_mouse(MouseEvent(200, 5, "press", MouseButton.LEFT))

    assert output.getvalue() == b"\x1b[M " + bytes((232, 37))


def test_utf8_mouse_encoding_extends_coordinates():
    board = board_with_pty()
    board.parser.feed("\x1b[?1000h")
    board.parser.feed("\x1b[?1005h")

    board.display.input_mouse(MouseEvent(200, 300, "press", MouseButton.LEFT))

    expected = "\x1b[M" + chr(32) + chr(232) + chr(332)
    assert board.host.connection.data == [expected]
    assert expected.encode() == b"\x1b[M \xc3\xa8\xc5\x8c"


def test_urxvt_mouse_uses_decimal_parameters_and_x10_button_offset():
    board = board_with_pty()
    board.parser.feed("\x1b[?1000h")
    board.parser.feed("\x1b[?1015h")

    board.display.input_mouse(MouseEvent(300, 400, "press", MouseButton.LEFT))
    board.display.input_mouse(MouseEvent(300, 400, "release", MouseButton.LEFT))

    assert board.host.connection.data == ["\x1b[32;300;400M", "\x1b[35;300;400M"]


def test_sgr_mouse_takes_precedence_over_other_coordinate_encodings():
    board = board_with_pty()
    board.parser.feed("\x1b[?1000h")
    board.parser.feed("\x1b[?1005h")
    board.parser.feed("\x1b[?1015h")
    board.parser.feed("\x1b[?1006h")

    board.display.input_mouse(MouseEvent(300, 400, "press", MouseButton.LEFT))

    assert board.host.connection.data == ["\x1b[<0;300;400M"]


def test_alternate_scroll_sends_cursor_keys_only_on_the_alternate_screen():
    board = board_with_pty()
    board.modes.alternate_scroll_mode = True

    board.display.input_mouse(MouseEvent(5, 5, "press", MouseButton.WHEEL_UP))
    board.blitter.switch_screen(True)
    board.display.input_mouse(MouseEvent(5, 5, "press", MouseButton.WHEEL_UP))
    board.display.input_mouse(MouseEvent(5, 5, "press", MouseButton.WHEEL_DOWN))

    assert board.host.connection.data == ["\x1b[A", "\x1b[B"]


def test_mouse_tracking_takes_precedence_over_alternate_scroll():
    board = board_with_pty()
    board.blitter.switch_screen(True)
    board.modes.alternate_scroll_mode = True
    board.parser.feed("\x1b[?1000h")
    board.parser.feed("\x1b[?1006h")

    board.display.input_mouse(MouseEvent(5, 5, "press", MouseButton.WHEEL_UP))

    assert board.host.connection.data == ["\x1b[<64;5;5M"]


def test_mouse_device_button_tracking_reports_drag_motion():
    """Mode 1002 reports motion while a button is held (and only then)."""
    board = board_with_pty()
    board.modes.set_private_modes((1002, 1006), True)

    board.display.input_mouse(MouseEvent(3, 3, "move"))
    assert board.host.connection.data == []  # no button held: no report

    board.display.input_mouse(MouseEvent(3, 3, "press", MouseButton.LEFT))
    board.host.connection.data.clear()
    board.display.input_mouse(MouseEvent(4, 3, "move"))
    assert board.host.connection.data == ["\x1b[<32;4;3M"]  # motion flag + dragged button 0

    board.display.input_mouse(MouseEvent(4, 3, "release", MouseButton.LEFT))
    board.host.connection.data.clear()
    board.display.input_mouse(MouseEvent(5, 3, "move"))
    assert board.host.connection.data == []  # button up again: silence


def test_input_key_modified_tilde_nav_keys():
    """Ctrl+PageUp must encode as ESC[5;5~, not ESC[1;55~."""
    board = board_with_pty()
    board.display.input_key(KeyEvent("pageup", KeyModifiers.CTRL))
    assert board.host.connection.data == ["\x1b[5;5~"]

    board.host.connection.data.clear()
    board.display.input_key(KeyEvent("up", KeyModifiers.CTRL))
    assert board.host.connection.data == ["\x1b[1;5A"]  # letter-final keys keep the 1;mod form


def test_wheel_events_do_not_stick_as_held_buttons():
    """Wheel presses (64/65) have no release; they must not fake a drag."""
    board = board_with_pty()
    board.modes.set_private_modes((1002, 1006), True)

    board.display.input_mouse(MouseEvent(5, 5, "press", MouseButton.WHEEL_UP))  # wheel up
    board.host.connection.data.clear()
    board.display.input_mouse(MouseEvent(6, 5, "move"))
    assert board.host.connection.data == []  # no button held: still no motion report
