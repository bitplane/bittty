"""Test DECNKM (Numeric-Keypad Mode) implementation."""

from bittty import Board, MemoryConnection
from bittty.keyboard import KeyEvent


def test_decnkm_default_numeric_mode():
    """Test that keypad is in numeric mode by default."""
    board = Board(width=20, height=5)

    # Should be in numeric mode by default (numeric_keypad = True)
    assert board.modes.numeric_keypad


def test_decnkm_set_application_mode():
    """Test setting DECNKM to application keypad mode."""
    board = Board(width=20, height=5)
    parser = board.parser

    # Set DECNKM application mode (ESC [ ? 66 h)
    parser.feed("\x1b[?66h")

    # Should enable application keypad mode
    assert not board.modes.numeric_keypad


def test_decnkm_reset_to_numeric():
    """Test resetting DECNKM back to numeric mode."""
    board = Board(width=20, height=5)
    parser = board.parser

    # Set application mode first
    parser.feed("\x1b[?66h")
    assert not board.modes.numeric_keypad

    # Reset DECNKM mode (ESC [ ? 66 l)
    parser.feed("\x1b[?66l")

    # Should return to numeric mode
    assert board.modes.numeric_keypad


def test_decnkm_affects_numpad_keys():
    """Test that DECNKM affects how numpad keys are sent."""
    board = Board(width=20, height=5)
    parser = board.parser

    connection = MemoryConnection()  # records what the board sends the host
    board.host.attach(connection)
    sent_data = connection.data

    # Test numeric mode (default)
    board.display.input_key(KeyEvent("kp_0"))
    assert sent_data == ["0"]

    sent_data.clear()

    # Switch to application mode
    parser.feed("\x1b[?66h")

    # Same key should now send application sequence
    board.display.input_key(KeyEvent("kp_0"))
    assert sent_data == ["\x1bOp"]  # Application mode for 0


def test_decnkm_all_numpad_keys():
    """Test all numpad keys in both modes."""
    board = Board(width=20, height=5)
    parser = board.parser

    connection = MemoryConnection()  # records what the board sends the host
    board.host.attach(connection)
    sent_data = connection.data

    # Test in numeric mode
    numeric_keys = {
        "kp_0": "0",
        "kp_1": "1",
        "kp_2": "2",
        "kp_3": "3",
        "kp_4": "4",
        "kp_5": "5",
        "kp_6": "6",
        "kp_7": "7",
        "kp_8": "8",
        "kp_9": "9",
        "kp_decimal": ".",
        "kp_add": "+",
        "kp_subtract": "-",
        "kp_multiply": "*",
        "kp_divide": "/",
        "kp_enter": "\r",
    }

    for key, expected in numeric_keys.items():
        sent_data.clear()
        board.display.input_key(KeyEvent(key))
        assert sent_data == [expected], f"Numeric mode: {key} should send {expected!r}"

    # Switch to application mode
    parser.feed("\x1b[?66h")

    # Test in application mode
    app_keys = {
        "kp_0": "\x1bOp",
        "kp_1": "\x1bOq",
        "kp_2": "\x1bOr",
        "kp_3": "\x1bOs",
        "kp_4": "\x1bOt",
        "kp_5": "\x1bOu",
        "kp_6": "\x1bOv",
        "kp_7": "\x1bOw",
        "kp_8": "\x1bOx",
        "kp_9": "\x1bOy",
        "kp_decimal": "\x1bOn",
        "kp_add": "\x1bOk",
        "kp_subtract": "\x1bOm",
        "kp_multiply": "\x1bOj",
        "kp_divide": "\x1bOo",
        "kp_enter": "\x1bOM",
    }

    for key, expected in app_keys.items():
        sent_data.clear()
        board.display.input_key(KeyEvent(key))
        assert sent_data == [expected], f"Application mode: {key} should send {expected!r}"


def test_decnkm_escape_sequences():
    """Test that DECNKM responds to both ESC = and ESC > sequences."""
    board = Board(width=20, height=5)
    parser = board.parser

    # ESC = should set application mode (same as CSI ? 66 h)
    parser.feed("\x1b=")
    assert not board.modes.numeric_keypad

    # ESC > should set numeric mode (same as CSI ? 66 l)
    parser.feed("\x1b>")
    assert board.modes.numeric_keypad
