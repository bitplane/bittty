"""The board: the whole terminal emulator machine.

Hosts the devices and registers, owns the child process and its PTY, and routes
parser operations to device handlers. A terminal (chrome) (bittty.terminals) plugs into
the display port; the child program is wired to the host port via a PTY.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
from functools import partial
from threading import RLock

from .. import constants
from ..caps import TerminalCaps
from ..connections import Connection, DisplayPort, HostPort, StreamConnection
from ..connections.buffers import TransmitBuffer
from ..model import DEFAULT, Model
from ..operations import Operation, StringReceiver
from ..options import CONTROLS, LINUX_CHARSETS, URXVT_CONTROLS
from ..parser import Parser
from ..present import ChildExited, Fault, PresentEvent, ScreenChanged
from ..pty import UnixPTY, WindowsPTY
from ..text.width import WidthPolicy
from .base import Device
from .blitter import Blitter
from .charset import POWER_ON_CHARSETS, CharsetDevice, LinuxCharsetDevice
from .comm import CommDevice
from .console import ConsoleDevice
from .contexts import ContextDevice
from .notifications import NotificationDevice
from .termprops import TermpropDevice
from .graphics import GraphicsDevice
from .iterm2 import Iterm2Device
from .kitty_graphics import KittyGraphicsDevice
from .control import ControlDevice
from .cursor import CursorDevice
from .fonts import FontDevice
from .keyboard import KeyboardDevice
from .macros import MacroDevice
from .modes import ModeDevice, tell_keyboard_lock
from .mouse import MouseDevice
from .palette import PaletteDevice
from .printer import PrinterDevice
from .query import QueryDevice
from .style import StyleDevice
from .tek import TekDevice
from .title import TitleDevice
from .window import WindowDevice

logger = logging.getLogger(__name__)

_ESC_FE = re.compile(rb"\x1b([\x40-\x5f])")  # ESC Fe: the 7-bit spelling of a C1 control
_FLOW_CONTROL = re.compile(rb"([\x11\x13])")  # XON (DC1) and XOFF (DC3)
_ST = "\x1b\\"  # String Terminator, 7-bit


def _as_c1(match: re.Match) -> bytes:
    return bytes((match[1][0] + 0x40,))


class Board:
    """The terminal emulator: devices, registers, and process/PTY lifecycle."""

    @staticmethod
    def get_pty_handler(
        rows: int = constants.DEFAULT_TERMINAL_HEIGHT,
        cols: int = constants.DEFAULT_TERMINAL_WIDTH,
        stdin=None,
        stdout=None,
    ):
        """Create the host cable: the given streams, else a platform-appropriate PTY."""
        if stdin is not None and stdout is not None:
            return StreamConnection(stdin, stdout)
        if sys.platform == "win32":
            return WindowsPTY(rows, cols)
        return UnixPTY(rows, cols)

    def __init__(
        self,
        command: str = "/bin/bash",
        width: int = 80,
        height: int = 24,
        stdin=None,
        stdout=None,
        model: Model | None = None,
        palette_overrides: dict | None = None,
        width_policy: WidthPolicy | None = None,
        margin_bell_columns: int = 10,
    ) -> None:
        self.command = command
        # Host output (feed_host_data, parser.feed) and resizes take turns under this lock, so
        # neither sees the other half done. Nothing else is thread-safe: devices and rendering
        # belong on the owning event loop, and a receive callback runs under the lock, so it
        # must not wait on another thread that feeds or resizes the board.
        self._output_lock = RLock()
        self.stdin = stdin
        self.stdout = stdout
        self.process: subprocess.Popen | None = None

        self.model = model or DEFAULT
        self.palette_overrides = palette_overrides or {}
        self.conformance_level: int = self.model.conformance_level  # DECSCL
        self.c1_eightbit: bool = False  # S7C1T/S8C1T: transmit C1 controls as 8-bit
        # Physical facts about the box the terminal lives in; a terminal (chrome) reports these.
        self.focused: bool = True
        self.host = HostPort(
            on_connected=self._host_connected, buffer=TransmitBuffer(self.model.transmit_buffer)
        )  # duplex jack toward the child
        self.display = DisplayPort(self)  # duplex jack toward the terminal (chrome)
        self.caps = TerminalCaps.unknown()  # what the real terminal can do (terminal pushes)

        self.blitter = Blitter(self, width, height, width_policy)  # first: it holds the page size the others read
        self.charset = (LinuxCharsetDevice if LINUX_CHARSETS in self.model.provides else CharsetDevice)(self)
        self.fonts = FontDevice(self)
        self.cursor = CursorDevice(self)
        self.keyboard = KeyboardDevice(self)
        self.modes = ModeDevice(self)
        self.mouse = MouseDevice(self)
        self.kitty_graphics = KittyGraphicsDevice(self)  # before the palette, which repaints its images
        self.palette = PaletteDevice(self)
        self.printer = PrinterDevice(self)
        self.comm = CommDevice(self)
        self.style = StyleDevice(self)
        self.title = TitleDevice(self)
        self.console = ConsoleDevice(self, margin_bell_columns)
        self.window = WindowDevice(self)
        self.graphics = GraphicsDevice(self)
        self.iterm2 = Iterm2Device(self)
        self.notifications = NotificationDevice(self)
        self.termprops = TermpropDevice(self)
        self.contexts = ContextDevice(self)

        self.control = ControlDevice(self)
        self.query = QueryDevice(self)
        self.macros = MacroDevice(self)
        self.tek = TekDevice(self)

        # Every Device attribute above is a card in its slot; the registry is built from them.
        self.devices = {name: card for name, card in vars(self).items() if isinstance(card, Device)}

        self.registry = self._build_registry()
        self.parser = Parser(
            self,
            feed_lock=self._output_lock,
            strings=self.model.strings,
            c1=self.model.c1_controls,
            ground=self.charset.ground,
        )

    @property
    def width(self) -> int:
        """Columns on the page."""
        return self.blitter.width

    @property
    def height(self) -> int:
        """Lines on the page (the main display's, even while the status line is written)."""
        return self.blitter.height

    def _build_registry(self) -> dict:
        """Merge every device's operation handlers into one name -> handler table."""
        registry = {}
        model = self.model
        # What the model does nothing for: its families' absent controls, and its own holes.
        has = frozenset().union(*(names for family, names in CONTROLS.items() if family in model.provides))
        ignored = model.ignores | (frozenset().union(*CONTROLS.values()) - has)
        if model.levels is not None:  # and what DECSCL's level takes away
            ignored |= {name for name, level in model.levels.controls.items() if level > self.conformance_level}
            ignored |= {name for name, last in model.levels.controls_until.items() if last < self.conformance_level}
        for device in self.devices.values():
            for name, handler in device.handlers.items():
                if name in ignored:
                    continue
                if name in registry:
                    raise ValueError(f"operation {name!r} claimed by more than one device")
                registry[name] = handler
        return registry

    def select_level(self, level: int) -> None:
        """DECSCL's operating level: the model goes without what it has from a higher level."""
        self.conformance_level = level
        if self.model.levels is not None:
            self.modes.select_level(level)
            self.parser.seven_bit = not self.has_feature("EIGHT_BIT_CHARACTERS")
            self.registry.clear()  # the parser holds this dict
            self.registry.update(self._build_registry())
            self.parser.forget_dispatch()

    def has_feature(self, name: str) -> bool:
        """Whether the terminal has this at DECSCL's level, as a model without levels always has."""
        levels = self.model.levels
        return levels is None or levels.features.get(name, 61) <= self.conformance_level

    def print_text(self, text: str) -> None:
        """Write printable text (the parser's fast path — no Operation wrapper)."""
        if self.printer.controller_mode:  # MC printer-controller: text goes to paper, not the screen
            self.printer.emit_text(text)
            return
        self.blitter.write_text(text, self.style.ink)

    def feed_host_data(self, data: bytes) -> None:
        """Canonical host-output entry point: the child's bytes, raw printer-controller data kept raw.
        Under XON/XOFF transmit flow control, XOFF stops the terminal sending and XON starts it as they
        arrive: what waited goes, with the keys the keyboard kept, and the terminal reads on. While it
        isn't reading, the rest waits in the input buffer."""
        if b"\x13" not in data and b"\x11" not in data:
            self._arrive(data)
            return
        for part in _FLOW_CONTROL.split(data):
            if part == b"\x13" and self.comm.obeys_xoff:
                self.host.buffer.stop()
                self.modes.reconcile(tell_keyboard_lock)
            elif part == b"\x11" and self.comm.obeys_xoff:
                self.host.start()
                self.keyboard.send_kept()
                self.read_on()
                self.modes.reconcile(tell_keyboard_lock)
            elif part:
                self._arrive(part)

    @property
    def reading(self) -> bool:
        """Whether the terminal reads the host's data: not while Hold Screen holds the screen, nor while
        a waiting report stops it (TransmitBufferSpec)."""
        return not self.console.holding and not self.parser.stalled

    def _arrive(self, data: bytes) -> None:
        if self.reading:
            self._process(data)
            return
        receive = self.comm.receive
        receive.keep(data)
        self.comm.input_waiting(len(receive) + self.parser.waiting)

    def _process(self, data: bytes) -> None:
        with self._output_lock:
            self.printer.feed_host_data(data, self.parser.feed)
        if self.parser.stalled:  # the rest of the chunk waits unread
            self.comm.input_waiting(self.parser.waiting)
        self.present(ScreenChanged())

    def read_on(self) -> None:
        """Read what waited in the input buffer, if the terminal reads again; XON once it is read."""
        if self.console.holding or self.host.buffer.full:
            return
        if self.parser.stalled:
            with self._output_lock:
                self.parser.resume()
            self.present(ScreenChanged())
        waiting = self.comm.receive.take() if self.reading else b""
        if waiting:
            self._process(waiting)
        if self.reading:
            self.comm.input_read()

    def resize(self, width: int, height: int) -> None:
        """Resize for an internal/host request, without an in-band notification."""
        if width < 1 or height < 1:
            raise ValueError("terminal dimensions must be positive")
        with self._output_lock:
            self.blitter.resize(width, height)
            self.host.resize(height, width)
        self.present(ScreenChanged())

    def resize_from_host(self, width: int, height: int) -> None:
        """A resize the *child* asked for (XTWINOPS, DECSLPP, DECSNLS), within the host-request ceiling:
        its dimensions come straight off the wire, so `CSI 8;99999;99999 t` would otherwise allocate a
        ten-billion-cell grid and take the embedding application down with it. A resize the chrome
        reports is a physical fact and goes through resize unbounded."""
        self.resize(max(1, min(width, constants.MAX_HOST_COLUMNS)), max(1, min(height, constants.MAX_HOST_ROWS)))

    def chrome_resized(self, width: int, height: int) -> None:
        """Apply an observed outer-terminal resize, then notify an opted-in child."""
        with self._output_lock:
            self.resize(width, height)
            if self.modes.inband_resize:
                self.report_resize()

    def c1(self, sequence: str) -> str | bytes:
        """A control sequence the keyboard or mouse generates, as it goes on the line.

        Under S8C1T its ESC Fe introducer is the one-byte C1 control, and the sequence is bytes
        (in UTF-8, U+009B would be two). VT52 mode has no C1 controls.
        """
        if self.c1_eightbit and self.modes.ansi_mode and sequence[:1] == constants.ESC and "@" <= sequence[1:2] <= "_":
            return bytes((ord(sequence[1]) + 0x40,)) + sequence[2:].encode()
        return sequence

    def reply(self, text: str) -> None:
        """Answer the host. Under S8C1T each ESC Fe introducer goes as its one-byte C1 control. While
        the host's XOFF stops the line the reply waits, and on a terminal with room for only so many
        (TransmitBufferSpec), the last to fit stops the terminal reading until XON."""
        if self.c1_eightbit:
            self.host.write_bytes(_ESC_FE.sub(_as_c1, text.encode()), flush=True, report=True)
        else:
            self.host.write(text, flush=True, report=True)
        if self.host.buffer.full:
            self.parser.stall()

    def answer_osc(self, request: Operation, body: str) -> None:
        """Answer an OSC request with OSC body, ended with BEL if the request was and the model
        answers so, else with ST. urxvt ends it with the request's last character, the ESC alone of
        an ESC \\ (get_to_st), and \\234 as a byte whatever the locale."""
        if URXVT_CONTROLS in self.model.provides:
            end = {constants.BEL: constants.BEL, "\x9c": b"\x9c"}.get(request.raw[-1], constants.ESC)
            self.host.transmit(f"\x1b]{body}", end, flush=True)
            return
        bel = self.model.osc_answer_ends_as_asked and request.raw.endswith(constants.BEL)
        self.reply(f"\x1b]{body}" + (constants.BEL if bel else _ST))

    @property
    def cell_px(self) -> tuple[int, int]:
        """The pixels in a cell that images are laid out on: the chrome's, or the model's when it has not said."""
        return self.caps.cell_px or self.model.cell_px

    def report_resize(self) -> None:
        """Send the mode-2048 text-area size report using known cell geometry."""
        if self.caps.cell_px is None:
            width_px = height_px = 0
        else:
            cell_width, cell_height = self.caps.cell_px
            width_px = cell_width * self.width
            height_px = cell_height * self.height
        self.reply(
            f"{constants.ESC}[48;{self.height};{self.width};{height_px};{width_px}t",
        )

    def set_page_columns(self, columns: int) -> None:
        """Apply DECSCPP and report the resulting page size to the PTY."""
        with self._output_lock:
            old_width = self.width
            self.blitter.set_page_columns(columns)
            if self.width != old_width:
                self.host.resize(self.height, self.width)

    def present(self, event: PresentEvent) -> None:
        """Push a discrete side-effect to the attached terminal (no-op if none)."""
        self.display.present(event)

    def _host_connected(self) -> None:
        """Handle a real duplex line establishment."""
        if self.modes.auto_answerback:
            self.console.send_answerback()

    @property
    def child_environment(self) -> dict[str, str]:
        """What the child is told it runs on: the model's word, less what the terminal (chrome) says
        it cannot show. Fixed when the child starts, so a chrome pushes its caps before that."""
        environment = self.model.environment
        if self.caps.color_depth in ("truecolor", "unknown"):
            return environment
        return {name: value for name, value in environment.items() if name != "COLORTERM"}

    def set_caps(self, caps: TerminalCaps) -> None:
        """Record what the real terminal can do (a terminal (chrome) pushes this after probing)."""
        self.caps = caps
        if caps.grapheme_mode is not None:
            self.modes.set_grapheme_capability(caps.grapheme_mode)
        if caps.ambiguous_width is not None:
            self.blitter.detect_ambiguous_width(caps.ambiguous_width)
        if caps.colours and self.model.colours_from_venue:
            self.palette.adopt(dict(caps.colours))

    def set_focus(self, focused: bool) -> None:
        """Record the box's focus state and report it to the child (DECSET 1004)."""
        self.focused = focused
        self.keyboard.report_focus(focused)

    def reset(self, hard: bool = True, *, disconnect: bool = True) -> None:
        """Reset the terminal. hard is RIS (full power-on); soft is DECSTR. Both leave the status line.
        A hard reset but DECSR's disconnects the line, with XOFF and XON around it on a terminal that
        sends them."""
        self.blitter.select_active_display(False)
        if hard:
            self.set_vt52(False)
        self.style.reset()
        self.modes.reset(hard=hard, reconcile=False)
        self.cursor.reset(hard=hard)
        self.blitter.reset(hard=hard)
        self.printer.reset(hard=hard)
        self.keyboard.reset(hard=hard)
        self.macros.reset(hard=hard)
        self.title.reset(hard=hard)
        self.graphics.reset(hard=hard)
        self.kitty_graphics.reset(hard=hard)
        self.iterm2.reset(hard=hard)
        self.console.reset(hard=hard)
        self.window.reset(hard=hard)
        self.comm.reset(hard=hard, disconnect=disconnect)
        self.notifications.reset(hard=hard)
        self.termprops.reset(hard=hard)
        self.query.reset(hard=hard)
        self.charset.reset()
        self.fonts.reset(hard=hard)
        if hard:
            self.mouse.reset()
            if self.model.vga_attributes is None:  # the VGA's palette outlives RIS (ESC ] R resets it)
                self.palette.reset()
        else:
            for mode, value in self.model.soft_reset_modes.items():
                self.modes.set_mode(mode, value, private=True)
        self.modes.reconcile_all()

    def set_vt52(self, on: bool) -> None:
        """Enter or leave VT52 mode (DECANM): its own parser, ASCII charsets and no autowrap.

        The ANSI charsets and DECAWM wait for the return, as in xterm 407.
        """
        if on == self.parser.vt52:
            return
        self.parser.vt52 = on
        self.modes.ansi_mode = not on
        if on:
            self._ansi_state = self.charset.save(), self.modes.auto_wrap
            self.charset.restore(POWER_ON_CHARSETS)
            self.modes.auto_wrap = False
        else:
            charsets, self.modes.auto_wrap = self._ansi_state
            self.charset.restore(charsets)

    def handle_operation(self, operation: Operation) -> StringReceiver | None:
        handler = self.registry.get(operation.name)
        if handler is not None:
            return handler(operation)
        logger.debug("Unhandled operation: %s", operation)
        return None

    # --- screen capture --- #

    def get_content(self):
        """Get current screen content as raw page data."""
        return self.blitter.main_page.get_content()

    def capture_pane(self) -> str:
        """Capture screen content: a pure pull of video memory as ANSI lines.

        No cursor or pointer is composited in — the chrome renders those from
        the board's registers (cursor.x/y, modes.cursor_visible, mouse.x/y).
        """
        page = self.blitter.main_page
        return "\n".join(page.get_line(y, width=self.width) for y in range(page.height))

    def capture_text(self, *, trim: bool = True) -> str:
        """Capture the active screen as plain text.

        By default, trailing spaces are removed from each row and unused rows
        at the bottom are omitted. Set ``trim=False`` to preserve trailing
        blank cells and rows; width-2 continuation cells emit no text.
        """
        page = self.blitter.main_page
        lines = [page.get_line_text(y) for y in range(page.height)]
        if trim:
            lines = [line.rstrip(" ") for line in lines]
            while lines and not lines[-1]:
                lines.pop()
        return "\n".join(lines)

    def capture_status_line(self) -> str:
        """The host-writable status line as plain text, trailing blanks removed."""
        return self.blitter.status_page.get_line_text(0).rstrip(" ")

    def link_at(self, x: int, y: int) -> tuple | None:
        """The hyperlink under a cell: (uri, link_id) or None.

        The chrome pulls this for hover and click arbitration — link data is
        model state; the hover effect and the click-through are chrome.
        """
        style, _ = self.blitter.current_page.get_cell(x, y)
        if style.hyperlink is None:
            return None
        return (style.hyperlink, style.hyperlink_id)

    # --- process / PTY lifecycle --- #

    def _host_idle(self) -> bool:
        """Nothing to read this wakeup: reap the child if it has exited."""
        if self.process and self.process.poll() is not None:
            logger.info("Process has exited, stopping terminal")
            self._hang_up()
            return True
        return False

    def _hang_up(self) -> None:
        """The host side ended on its own: unplug, and tell the terminal how."""
        returncode = self.process.poll() if self.process else None
        self.stop_process()
        self.present(ChildExited(returncode))

    async def start_process(self) -> None:
        """Start the child process with PTY."""
        try:
            logger.info(f"Starting terminal process: {self.command}")

            # A StreamConnection if stdin/stdout were given: its far end is already there, so it spawns nothing
            pty = Board.get_pty_handler(self.height, self.width, self.stdin, self.stdout)
            self.host.attach(pty)  # plugged in before the spawn, so a failed spawn still unplugs it
            self.process = pty.spawn_process(self.command, pty.environment(self.child_environment))
            logger.info("Spawned process: %s", self.process)
            self.connect(pty)

        except BaseException:
            self.stop_process()  # unplug whatever was made before it failed
            raise

    def connect(self, connection: Connection) -> None:
        """Plug in a host cable and pump what it receives into the parser until it ends.

        start_process plugs in a PTY with a child on it; anything else that
        implements Connection (a socket, a replayed recording) plugs in here.
        The cable ending is presented as ChildExited, and a fault in reading it as Fault.
        """
        self.host.connect(connection, self._receive, on_idle=self._host_idle, on_closed=self._hang_up)

    def _receive(self, data: bytes) -> None:
        """What the cable brings in. A fault is the terminal's (chrome's) to judge, not the end of
        the session: the parser has used up the sequence that failed, and reads on from after it."""
        feed = partial(self.feed_host_data, data)
        while True:
            try:
                return feed()
            except Exception as error:
                logger.exception("Fault reading the child's output")
                self.present(Fault(error))
                feed = self._read_on

    def _read_on(self) -> None:
        """Read what the parser holds after a fault."""
        with self._output_lock:
            self.parser.feed("")
        self.present(ScreenChanged())

    def stop_process(self) -> None:
        """Stop the child process and clean up."""
        connection = self.host.connection
        if connection is None and self.process is None:
            return

        self.host.disconnect()
        self.contexts.hang_up()

        # The cable handles its own platform-specific process cleanup
        if connection is not None:
            logger.info("Closing host connection")
            connection.close()

        self.process = None
