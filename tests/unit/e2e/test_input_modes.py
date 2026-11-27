"""Test terminal input modes and key translation."""

from bittty import Board, MemoryConnection
from bittty.keyboard import KeyEvent, KeyModifiers


def test_cursor_keys_normal_mode():
    """Test cursor keys in normal mode (DECCKM disabled)."""
    board = Board()
    board.host.attach(MemoryConnection())
    board.modes.cursor_application_mode = False

    # Arrow keys should send ESC[A format
    board.display.input_key(KeyEvent("up"))
    assert board.host.connection.data[-1] == "\x1b[A"

    board.display.input_key(KeyEvent("down"))
    assert board.host.connection.data[-1] == "\x1b[B"


def test_cursor_keys_application_mode():
    """Test cursor keys in application mode (DECCKM enabled)."""
    board = Board()
    board.host.attach(MemoryConnection())
    board.modes.cursor_application_mode = True

    # Arrow keys should send ESC OA format
    board.display.input_key(KeyEvent("up"))
    assert board.host.connection.data[-1] == "\x1bOA"

    board.display.input_key(KeyEvent("down"))
    assert board.host.connection.data[-1] == "\x1bOB"


def test_cursor_keys_application_mode_translates_input_stream():
    """Raw frontend streams may contain multiple cursor-key sequences."""
    board = Board()
    board.host.attach(MemoryConnection())
    board.modes.cursor_application_mode = True

    board.display.input("\x1b[B\x1b[B")

    assert board.host.connection.data[-1] == "\x1bOB\x1bOB"


def test_cursor_keys_application_mode_translates_embedded_sequence():
    board = Board()
    board.host.attach(MemoryConnection())
    board.modes.cursor_application_mode = True

    board.display.input("x\x1b[By")

    assert board.host.connection.data[-1] == "x\x1bOBy"


def test_modified_cursor_keys():
    """Test cursor keys with modifiers always use CSI format."""
    board = Board()
    board.host.attach(MemoryConnection())
    board.modes.cursor_application_mode = True  # Even in app mode

    # Modified cursor keys should always use CSI format
    board.display.input_key(KeyEvent("up", KeyModifiers.CTRL))
    assert board.host.connection.data[-1] == "\x1b[1;5A"


def test_control_characters():
    """Test control character generation."""
    board = Board()
    board.host.attach(MemoryConnection())

    # Ctrl+A should send \x01
    board.display.input_key(KeyEvent("a", KeyModifiers.CTRL))
    assert board.host.connection.data[-1] == "\x01"

    # Ctrl+C should send \x03
    board.display.input_key(KeyEvent("c", KeyModifiers.CTRL))
    assert board.host.connection.data[-1] == "\x03"


def test_function_keys():
    """Test function key generation."""
    board = Board()
    board.host.attach(MemoryConnection())

    # F1 should send ESC OP
    board.display.input_key(KeyEvent("f1"))
    assert board.host.connection.data[-1] == "\x1bOP"

    # F5 should send ESC [15~
    board.display.input_key(KeyEvent("f5"))
    assert board.host.connection.data[-1] == "\x1b[15~"


def test_raw_input_passthrough():
    """Test that raw input passes through unchanged."""
    board = Board()
    board.host.attach(MemoryConnection())

    # Raw escape sequences should pass through
    board.display.input("\x1b[3~")  # Delete key
    assert board.host.connection.data[-1] == "\x1b[3~"

    # Regular characters should pass through
    board.display.input("hello")
    assert board.host.connection.data[-1] == "hello"


def test_unhandled_keys_fallback():
    """Test that unhandled keys in input_key() fall back to raw input."""
    board = Board()
    board.host.attach(MemoryConnection())

    # Backspace character should pass through as fallback
    board.display.input_key(KeyEvent("\x7f"))  # DEL character
    assert board.host.connection.data[-1] == "\x7f"

    # Any other unrecognized character should pass through
    board.display.input_key(KeyEvent("\x1b"))  # ESC character
    assert board.host.connection.data[-1] == "\x1b"


def test_paste_is_raw_without_bracketed_mode():
    board = Board()
    transport = MemoryConnection()
    board.host.attach(transport)
    board.display.input_paste("hello\nworld")
    assert transport.data == ["hello\nworld"]


def test_paste_is_bracketed_when_2004_is_on():
    board = Board()
    transport = MemoryConnection()
    board.host.attach(transport)
    board.modes.bracketed_paste = True
    board.display.input_paste("hello")
    assert transport.data == ["\x1b[200~hello\x1b[201~"]
