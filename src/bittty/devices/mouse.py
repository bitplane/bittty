"""Mouse input encoder: xterm mouse reports and the DEC locator protocol."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .. import constants
from ..keyboard.keys import KeyEvent, KeyModifiers
from ..mouse import MouseButton, MouseEvent, xterm_button
from ..operations import param
from ..options import DEC_LOCATOR, LINUX_CONTROLS, XTERM_EXTRAS
from ..present import PointerModeChanged
from .modes import MouseEncoding, MouseProtocol, tell_mouse_capture

if TYPE_CHECKING:
    from ..operations import Operation
    from .board import Board
from .base import Device

# DEC locator buttons (VT330/VT340): the Pb bit each sets while held, and its down event (up is one more).
_LOCATOR_BUTTONS = {MouseButton.LEFT: (4, 2), MouseButton.MIDDLE: (2, 4), MouseButton.RIGHT: (1, 6)}

# xterm's Cb modifier bits. Its "meta" is X's Mod1, which is where Alt lives.
_MODIFIER_BITS = ((KeyModifiers.SHIFT, 4), (KeyModifiers.ALT | KeyModifiers.META, 8), (KeyModifiers.CTRL, 16))

# vt.c visual_init: a colour console draws gpm's pointer with each colour's hue inverted.
_LINUX_POINTER_MASK = 0x7700

# With no protocol tracking the mouse, alternate-scroll mode makes the wheel the cursor keys.
_WHEEL_KEYS = {MouseButton.WHEEL_UP: KeyEvent("up"), MouseButton.WHEEL_DOWN: KeyEvent("down")}


class MouseDevice(Device):
    """Owns mouse presentation state and emits mouse input reports."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.x = 0
        self.y = 0
        self.pixel: tuple[int, int] | None = None  # the pointer's 0-based pixel, when the chrome knows it
        self.show = False
        self.locator_pixels = False
        self._linux = LINUX_CONTROLS in board.model.provides
        self.reset()
        self._button_mask = 0
        self._pressed: set[int] = set()  # buttons currently held (drives 1002 drag motion)
        self.handlers = {}
        if self._linux:  # CSI ? Ps ; Ps m, which is xterm's XTQMODKEYS too
            self.handlers["XTQMODKEYS"] = self.set_pointer_mask
        if XTERM_EXTRAS in board.model.provides:
            self.handlers["XTSMPOINTER"] = self.set_pointer_mode
        if DEC_LOCATOR in board.model.provides:
            # A terminal without a locator port does not recognise these at all,
            # which is a different thing from having one with nothing attached:
            # that answers DECRQLP with "locator unavailable" (CSI 0 & w).
            self.handlers.update(
                {
                    "DECELR": self.enable_locator,
                    "DECSLE": self.select_locator_events,
                    "DECRQLP": self.request_locator_position,
                    "DECEFR": self.set_filter_rectangle,
                    # The VT330's locator reports, as xterm answers them: ready, and a mouse.
                    "DSR_LOCATOR_STATUS": lambda op: board.reply(f"{constants.ESC}[?50n"),
                    "DSR_LOCATOR_TYPE": lambda op: board.reply(f"{constants.ESC}[?57;1n"),
                }
            )

    def reset(self) -> None:
        """Power-on (RIS): no tracking protocol, legacy encoding, the locator off, the linux pointer's
        mask the power-on one."""
        self.protocol = MouseProtocol.OFF
        self.encoding = MouseEncoding.LEGACY  # modes 1005/1006/1015/1016 select the others
        self.pointer_mask = _LINUX_POINTER_MASK if self._linux else None

    def set_pointer_mask(self, operation: Operation) -> None:
        """CSI ? Ps ; Ps m, the linux console's (csi_DEC): what gpm's pointer XORs the screen word of the
        cell it is on with (complement_pos, DisplayPort.pointer), the first Ps the attribute byte's and
        the second the glyph's; a first of 0 or none is the power-on mask. Not done: the selection it
        clears, which is the chrome's."""
        params = operation.args[0]
        first = param(params, 0, 0)
        self.pointer_mask = (first << 8 | param(params, 1, 0)) & 0xFFFF if first else _LINUX_POINTER_MASK

    @property
    def protocol(self) -> MouseProtocol:
        """The application mouse protocol: modes 9/1000/1002/1003 select it, DECELR selects the locator."""
        return self._protocol

    @protocol.setter
    def protocol(self, protocol: MouseProtocol) -> None:
        # The locator's registers live only while it owns tracking.
        if protocol is not MouseProtocol.LOCATOR:
            self.locator_enabled = 0  # 0 off, 1 on, 2 one-shot
            self.locator_filter: tuple[int, int, int, int] | None = None  # top, left, bottom, right
            self.locator_report_down = False
            self.locator_report_up = False
        self._protocol = protocol

    def capture(self) -> str:
        """The physical events the chrome must capture for the selected protocol."""
        protocol = self.protocol
        if protocol in (MouseProtocol.ANY, MouseProtocol.LOCATOR):
            return "any"
        if protocol is MouseProtocol.BUTTON:
            return "button"
        if protocol in (MouseProtocol.X10, MouseProtocol.NORMAL):
            return "basic"
        if self.board.modes.alternate_scroll_mode and self.board.blitter.in_alt_screen:
            return "basic"
        return "off"

    def _select(self, protocol: MouseProtocol) -> None:
        self.protocol = protocol
        self.board.modes.reconcile(tell_mouse_capture)

    # --- DEC locator control functions --- #

    def set_pointer_mode(self, operation: Operation) -> None:
        """XTSMPOINTER — when the chrome hides the pointer while typing; no parameter is xterm's 1."""
        params = operation.args[0]
        mode = param(params, 0, 1)
        if 0 <= mode <= 3:
            self.board.present(PointerModeChanged(mode))

    def enable_locator(self, operation: Operation) -> None:
        """DECELR — enable/disable locator reporting; ps2==1 selects pixel coordinates."""
        ps1, ps2 = operation.args
        self.locator_pixels = ps2 == 1
        if ps1 in (1, 2):
            self._select(MouseProtocol.LOCATOR)
            self.locator_enabled = ps1
            self.locator_filter = None  # DECELR always cancels the filter rectangle
        else:
            self._disable_locator()

    def _disable_locator(self) -> None:
        """Turn the locator off, and tracking with it only when the locator owns it."""
        self._select(MouseProtocol.OFF if self.protocol is MouseProtocol.LOCATOR else self.protocol)

    def select_locator_events(self, operation: Operation) -> None:
        """DECSLE — choose whether button presses/releases trigger reports."""
        for event in operation.args[0]:
            if event == 0:
                self.locator_report_down = self.locator_report_up = False
            elif event == 1:
                self.locator_report_down = True
            elif event == 2:
                self.locator_report_down = False
            elif event == 3:
                self.locator_report_up = True
            elif event == 4:
                self.locator_report_up = False

    def set_filter_rectangle(self, operation: Operation) -> None:
        """DECEFR — report once the locator leaves this rectangle; an omitted edge is the locator's position."""
        if not self.locator_enabled:
            return
        row, col = self._locator_position()
        edges = [*operation.args[0][:4], None, None, None]
        self.locator_filter = tuple(
            edge if edge is not None else here for edge, here in zip(edges, (row, col, row, col))
        )
        self._check_filter()

    def _locator_position(self) -> tuple[int, int]:
        """The 1-based (row, column) DECLRP reports: in cells, or in pixels when DECELR asked for them."""
        if not self.locator_pixels:
            return self.y, self.x
        cell_width, cell_height = self.board.caps.cell_px or (1, 1)
        px, py = self.pixel or ((self.x - 1) * cell_width, (self.y - 1) * cell_height)
        return py + 1, px + 1

    def _check_filter(self) -> None:
        """Report (once) that the locator is outside the filter rectangle."""
        top, left, bottom, right = self.locator_filter
        row, col = self._locator_position()
        if not (top <= row <= bottom and left <= col <= right):
            self._emit_locator(10)  # locator left the filter rectangle
            self.locator_filter = None
            self._maybe_one_shot()

    def request_locator_position(self, operation: Operation) -> None:
        """DECRQLP — report the locator position now (or that it is unavailable)."""
        if not self.locator_enabled:
            self.board.reply(f"{constants.ESC}[0&w")
            return
        self._emit_locator(1)  # event 1 == response to an explicit request
        self._maybe_one_shot()

    def _emit_locator(self, event: int) -> None:
        row, col = self._locator_position()
        self.board.reply(f"{constants.ESC}[{event};{self._button_mask};{row};{col};1&w")

    def _maybe_one_shot(self) -> None:
        if self.locator_enabled == 2:
            self._disable_locator()

    def _report_locator_event(self, event: MouseEvent) -> None:
        if event.event_type == "move":
            if self.locator_filter is not None:
                self._check_filter()
        elif event.button in _LOCATOR_BUTTONS:
            bit, down = _LOCATOR_BUTTONS[event.button]
            press = event.event_type == "press"
            self._button_mask = self._button_mask | bit if press else self._button_mask & ~bit
            if self.locator_report_down if press else self.locator_report_up:
                self._emit_locator(down if press else down + 1)
                self._maybe_one_shot()

    # --- input --- #

    def input_mouse(self, event: MouseEvent) -> None:
        """Record where the pointer is, and report what it did to the child as its protocol asks.

        SGR-Pixels reports the event's pixel position; without one, the cell's top-left pixel.
        """
        x, y, event_type = event.x, event.y, event.event_type
        self.x, self.y, self.pixel = x, y, event.pixel

        if self.locator_enabled:
            self._report_locator_event(event)

        protocol = self.protocol
        is_move = event_type == "move"
        code = 3 if is_move else xterm_button(event.button)
        if code < 3:  # only the three buttons are held and dragged; a wheel notch is a press alone
            if event_type == "press":
                self._pressed.add(code)
            else:
                self._pressed.discard(code)

        # Application mouse tracking takes precedence over alternate scroll, which works
        # only while the alternate screen is displayed.
        if (
            protocol is MouseProtocol.OFF
            and self.board.modes.alternate_scroll_mode
            and self.board.blitter.in_alt_screen
            and event_type == "press"
            and event.button in _WHEEL_KEYS
        ):
            self.board.keyboard.input_key(_WHEEL_KEYS[event.button])
            return

        if protocol is MouseProtocol.LOCATOR:
            return
        if protocol is MouseProtocol.OFF:
            return
        if protocol is MouseProtocol.X10 and event_type != "press":
            return
        if is_move and not (protocol is MouseProtocol.ANY or (protocol is MouseProtocol.BUTTON and self._pressed)):
            return

        # X10 reports no modifiers.
        mods = (
            0 if protocol is MouseProtocol.X10 else sum(bit for mask, bit in _MODIFIER_BITS if event.modifiers & mask)
        )

        if is_move:  # motion flag + the dragged button (3 = none)
            bits = 32 | (min(self._pressed) if self._pressed else 3) | mods
        else:
            bits = code | mods

        if self.encoding in (MouseEncoding.SGR, MouseEncoding.SGR_PIXELS):
            final_char = "m" if event_type == "release" else "M"
            if self.encoding is MouseEncoding.SGR_PIXELS:
                cell_width, cell_height = self.board.caps.cell_px or (1, 1)
                px, py = event.pixel or ((x - 1) * cell_width, (y - 1) * cell_height)
                x, y = px + 1, py + 1
            self.board.host.transmit(self.board.c1(f"{constants.ESC}[<{bits};{x};{y}{final_char}"))
            return

        # Legacy X10 byte encoding: CSI M Cb Cx Cy, each value + 32. A release
        # cannot name its button here, so its low bits are 3.
        if event_type == "release":
            bits = (bits & ~3) | 3

        # The encoding selector is mutually exclusive; legacy is the default.
        if self.encoding is MouseEncoding.URXVT:
            self.board.host.transmit(self.board.c1(f"{constants.ESC}[{32 + bits};{x};{y}M"))
            return

        if self.encoding is MouseEncoding.UTF8:
            # Mode 1005 UTF-8-encodes the three X10 values and extends the
            # coordinate ceiling from 223 to 2015.
            self.board.host.transmit(
                self.board.c1(f"{constants.ESC}[M"),
                f"{chr(32 + bits)}{chr(32 + min(max(x, 0), 2015))}{chr(32 + min(max(y, 0), 2015))}",
            )
            return

        position = bytes((min(32 + bits, 255), 32 + min(max(x, 0), 223), 32 + min(max(y, 0), 223)))
        self.board.host.transmit(self.board.c1(f"{constants.ESC}[M"), position)
