"""The display seam: DisplayPort forwarding, the Terminal ABC, caps push."""

import pytest

from bittty import Board, TerminalCaps
from bittty.connections import HostPort, MemoryConnection
from bittty.mouse import MouseButton, MouseEvent
from bittty.present import (
    Bell,
    GraphemeClusteringChanged,
    KeyboardIndicatorChanged,
    KeyboardLockChanged,
    MouseCaptureChanged,
    Notification,
    TitleChanged,
)
from bittty.terminals import Terminal


class RecordingTerminal(Terminal):
    """A Terminal that records the hooks it chose to override."""

    def __init__(self, board):
        super().__init__(board)
        self.events = []

    def on_bell(self):
        self.events.append(("bell",))

    def on_title(self, title, icon_title):
        self.events.append(("title", title, icon_title))

    def on_mouse_capture(self, mode):
        self.events.append(("mouse", mode))

    def on_grapheme_clustering(self, enabled):
        self.events.append(("grapheme", enabled))

    def on_keyboard_lock(self, locked):
        self.events.append(("keyboard-lock", locked))

    def on_keyboard_indicator(self, num_lock, caps_lock, scroll_lock):
        self.events.append(("keyboard-indicator", num_lock, caps_lock, scroll_lock))

    # on_notify deliberately NOT overridden -> should be a safe no-op


def _term():
    return Board(width=20, height=3)


def test_display_port_forwards_and_is_null_safe():
    port = Board(width=20, height=3).display
    seen = []
    port.present(Bell())  # unattached -> no-op, no error
    assert seen == []

    class Sink:
        keeps_scrollback = False

        def present(self, event):
            seen.append(event)

    port.attach(Sink())
    port.present(Bell())
    assert seen == [Bell()]
    port.detach()
    port.present(Bell())  # detached -> no-op
    assert seen == [Bell()]


def test_board_present_reaches_attached_frontend():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    board.present(TitleChanged("hi", "hi"))
    board.present(Bell())
    assert display.events == [("title", "hi", "hi"), ("bell",)]


def test_unoverridden_hook_is_a_safe_noop():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    board.present(Notification("hello"))  # on_notify defaults to no-op
    assert display.events == []


def test_detach_stops_delivery():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    display.detach()
    board.present(Bell())
    assert display.events == []


def test_present_with_no_frontend_is_noop():
    board = _term()  # nothing attached
    board.present(Bell())  # must not raise
    assert board.display.connected is False


def test_caps_default_and_push():
    board = _term()
    assert board.caps == TerminalCaps.unknown()
    display = RecordingTerminal(board)
    caps = TerminalCaps(color_depth="256", cell_px=(8, 16))
    display.set_caps(caps)
    assert board.caps is caps


def test_mouse_capture_event_dispatch():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    board.present(MouseCaptureChanged("any"))
    assert display.events == [("mouse", "any")]


def test_grapheme_mode_event_dispatch():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    board.present(GraphemeClusteringChanged(True))
    assert display.events == [("grapheme", True)]


def test_keyboard_lock_event_dispatch():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    board.present(KeyboardLockChanged(True))
    assert display.events == [("keyboard-lock", True)]


def test_keyboard_indicator_event_dispatch():
    board = _term()
    display = RecordingTerminal(board)
    display.attach()
    board.present(KeyboardIndicatorChanged(True, False, True))
    assert display.events == [("keyboard-indicator", True, False, True)]


@pytest.mark.asyncio
async def test_host_port_receive_side_pumps_into_the_sink():
    port = HostPort()
    seen = []
    port.connect(MemoryConnection([b"ab", b"cd"]), seen.append, on_idle=lambda: True)
    await port._reader_task
    assert seen == [b"ab", b"cd"]


@pytest.mark.asyncio
async def test_host_port_pumps_child_output_through_the_parser_into_video():
    board = Board(width=20, height=3)
    board.host.connect(MemoryConnection([b"hello"]), board.feed_host_data, on_idle=lambda: True)
    await board.host._reader_task
    assert "hello" in board.capture_pane()


def test_display_port_receive_side_reaches_the_devices():
    """The upward pins: input, mouse, and focus flow from the chrome to the board."""
    board = Board(width=20, height=3)
    connection = MemoryConnection()
    board.host.attach(connection)

    board.parser.feed("\x1b[?1000h\x1b[?1006h")  # child asks for SGR mouse reports
    board.display.input_mouse(MouseEvent(3, 4, "press", MouseButton.LEFT))
    assert connection.data[-1] == "\x1b[<0;3;4M"

    board.display.input("x")
    assert connection.data[-1] == "x"

    board.display.set_focus(False)
    assert board.focused is False
    board.display.set_focus(True)
    assert board.focused is True


def test_display_port_carries_the_pointer_pixel_to_sgr_pixel_reports():
    """A chrome talks only through its port, so the port must carry the pixel position too."""
    board = Board(width=20, height=3)
    connection = MemoryConnection()
    board.host.attach(connection)

    board.parser.feed("\x1b[?1000h\x1b[?1016h")  # SGR-Pixels mouse reports
    board.display.input_mouse(MouseEvent(3, 2, "press", MouseButton.LEFT, pixel=(37, 21)))
    assert connection.data[-1] == "\x1b[<0;38;22M"
