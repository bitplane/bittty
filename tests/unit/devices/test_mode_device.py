from bittty import Board
from bittty.devices.modes import MouseEncoding, MouseProtocol
from bittty.operations import Operation


def test_mode_device_applies_implemented_modes_and_ignores_unimplemented_modes():
    board = Board(width=80, height=24)
    modes = board.modes

    modes.set_ansi_modes((4, 12, 20), True)
    assert modes.insert_mode is True
    assert modes.local_echo is False
    assert modes.linefeed_newline_mode is True

    modes.set_private_modes((1, 5, 8, 1000, 1006, 2004), True)
    assert modes.cursor_application_mode is True
    assert modes.reverse_screen is True
    assert modes.auto_repeat is True
    assert board.mouse.protocol is MouseProtocol.NORMAL
    assert board.mouse.encoding is MouseEncoding.SGR
    assert modes.bracketed_paste is True


def test_mode_device_reports_query_status_from_its_state():
    board = Board(width=80, height=24)
    modes = board.modes

    modes.insert_mode = True
    modes.auto_wrap = False
    modes.cursor_visible = False

    assert modes.mode_status(False, 4) == 1
    assert modes.mode_status(False, 30) == 0  # ANSI mode 30 is not a real mode
    assert modes.mode_status(True, 25) == 2


def test_mode_device_keypad_operations_and_side_effects():
    board = Board(width=80, height=24)
    modes = board.modes

    board.handle_operation(Operation("DECKPAM", raw="\x1b="))
    assert modes.application_keypad is True
    assert modes.numeric_keypad is False

    board.handle_operation(Operation("DECKPNM", raw="\x1b>"))
    assert modes.application_keypad is False
    assert modes.numeric_keypad is True

    # ANSI mode 1 is GATM, not a keypad switch: permanently reset, as in xterm.
    modes.set_mode(1, True)
    assert modes.application_keypad is False
    assert modes.mode_status(False, 1) == 4


def test_mode_device_alt_screen_and_save_restore_side_effects():
    board = Board(width=80, height=24)
    board.cursor.set_position(3, 4)

    board.modes.set_private_modes((1049,), True)
    assert board.blitter.in_alt_screen is True

    board.cursor.set_position(9, 9)
    board.modes.set_private_modes((1049,), False)

    assert board.blitter.in_alt_screen is False
    assert (board.cursor.x, board.cursor.y) == (3, 4)
