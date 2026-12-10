"""The host port, and the protocol a cable to the child program implements."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from .serial_line import SerialLine

logger = logging.getLogger(__name__)


@runtime_checkable
class Connection(Protocol):
    """A host cable (PTY, pipe, socket): text and protocol bytes out to the host, bytes back."""

    closed: bool

    def write(self, data: str) -> int:
        """Send text to the host."""

    def write_bytes(self, data: bytes) -> int:
        """Send protocol bytes to the host, unencoded."""

    def flush(self) -> None:
        """Push anything buffered toward the host."""

    async def read_bytes_async(self, size: int) -> bytes:
        """The host's next output; empty when there is none yet."""

    def configure_line(self, line: SerialLine) -> None:
        """Apply the host line's settings; a cable with no modem (a PTY) has nothing to apply."""

    def resize(self, rows: int, cols: int) -> None:
        """Tell the far end the screen's new size."""

    def close(self) -> None:
        """Unplug the cable."""


class LineTap(Protocol):
    """A passive tap on the host line: sees every byte that crosses it, both ways, and each resize."""

    def received(self, data: bytes) -> None:
        """The child's output, as it arrives."""

    def sent(self, data: str | bytes) -> None:
        """What the board transmitted to the child: replies and encoded input."""

    def resized(self, rows: int, cols: int) -> None:
        """The far end was told the screen's new size."""


class _NoTap:
    """The tap on an untapped line."""

    def received(self, data: bytes) -> None: ...
    def sent(self, data: str | bytes) -> None: ...
    def resized(self, rows: int, cols: int) -> None: ...


class HostPort:
    """The board's jack toward the child program; a Connection (PTY, pipe) plugs in.

    Full duplex: write() is the transmit pin (replies and encoded input toward
    the child); connect() plugs a cable in and starts the receive pump, feeding
    the child's output into a sink — the board wires it to its parser — and
    establishes the line (on_connected: the board's answerback). attach() plugs
    one in to transmit only, for a driver that feeds the board itself and has no
    event loop to pump with: a test, or an embedder with its own read loop.
    A LineTap clipped onto the port (`tap`) sees everything that crosses it.
    """

    def __init__(self, on_connected: Callable[[], None] | None = None) -> None:
        self.connection: Connection | None = None
        self.on_connected = on_connected
        self.on_data: Callable[[bytes], None] | None = None
        self.on_idle: Callable[[], bool] | None = None
        self.on_closed: Callable[[], None] | None = None
        self._reader_task: asyncio.Task | None = None  # pumping self.connection, when there is one
        # The current pump's token, made before its task: an eager task factory (Textual's) runs the
        # pump inside create_task, before _reader_task is set, so the pump can't know itself by that.
        self._pump_token: object | None = None
        self.line: SerialLine | None = None  # the host line's settings, on a terminal that has them
        self.tap: LineTap = _NoTap()
        self._string_end: str | bytes | None = None  # the end of a string left open on the line
        self._stopped: list[str | bytes] | None = None  # what waits while the host's XOFF stops the line

    @property
    def stopped(self) -> bool:
        """Whether the host's XOFF has stopped the terminal sending."""
        return self._stopped is not None

    def stop(self) -> None:
        """XOFF from the host: what the terminal sends waits, except XON and XOFF (flow_control)."""
        if self._stopped is None:
            self._stopped = []

    def start(self) -> None:
        """XON from the host: send what waited, in order."""
        waiting, self._stopped = self._stopped, None
        for data in waiting or ():
            self._put(data, flush=True)

    def clear(self) -> None:
        """Clear Comm: what waited is thrown away, and the line runs."""
        self._stopped = None

    def flow_control(self, char: str) -> None:
        """Send XON or XOFF, which go even while the host's XOFF stops the line."""
        self._put(char, flush=True, always=True)

    @property
    def string_open(self) -> bool:
        return self._string_end is not None

    def transmit_open(self, *parts: str | bytes, end: str | bytes) -> None:
        """Send the parts and leave the string they are in open: anything else sent ends it first
        with end. The VT510's key position reports stay open between keystrokes (DECEKBD)."""
        self._send(parts)
        self._string_end = end

    def close_string(self) -> None:
        """End the string left open, if there is one."""
        end, self._string_end = self._string_end, None
        if end is not None:
            self._send((end,))

    def attach(self, connection: Connection) -> None:
        """Plug a cable in to transmit on, retiring the last one, and offer it the line's settings."""
        self.disconnect()
        self.connection = connection
        self._string_end = None
        self._offer_line()

    def configure(self, line: SerialLine) -> None:
        """Hold the host line's settings and offer them to the connection."""
        self.line = line
        self._offer_line()

    def _offer_line(self) -> None:
        if self.line is not None and self.connection is not None:
            self.connection.configure_line(self.line)

    def connect(
        self,
        connection: Connection,
        on_data: Callable[[bytes], None],
        on_idle: Callable[[], bool] | None = None,
        on_closed: Callable[[], None] | None = None,
    ) -> None:
        """Plug in a duplex connection and start pumping its receive side.

        on_data receives each chunk of bytes. on_idle fires when a read returns
        nothing — return True to stop the pump (the board reaps its dead child
        there). on_closed fires when the connection closes or errors out.
        Connecting the cable already plugged in keeps its pump, and the read it
        has pending, and only rebinds the callbacks.
        """
        if connection is not self.connection:
            self.attach(connection)
        self.on_data = on_data
        self.on_idle = on_idle
        self.on_closed = on_closed
        if self.on_connected is not None:
            self.on_connected()
        if self._reader_task is None or self._reader_task.done():
            self._pump_token = token = object()
            self._reader_task = asyncio.create_task(self._pump(connection, token))

    def disconnect(self) -> None:
        """Stop the receive pump and unplug the connection."""
        if self._reader_task is not None:
            self._reader_task.cancel()
        self._reader_task = self._pump_token = None
        self.connection = None

    async def _pump(self, connection: Connection, token: object) -> None:
        """Receive loop: drain the connection into on_data until it closes."""
        while self._pump_token is token and self.connection is connection and not connection.closed:
            try:
                # A big buffer so a flooding child drains in few wakeups
                # instead of blocking on the PTY.
                data = await connection.read_bytes_async(65536)
                # A cable may finish its pending read even after cancellation.
                if self._pump_token is not token or self.connection is not connection:
                    break

                if not data:
                    if self.on_idle is not None and self.on_idle():
                        break
                    await asyncio.sleep(0.01)
                    continue

                self.tap.received(data)
                self.on_data(data)

                # Yield control to other async operations (like resize)
                await asyncio.sleep(0)

            except asyncio.CancelledError:
                break
            except OSError as e:
                logger.info(f"Host connection read error: {e}")
                if self._pump_token is token and self.connection is connection and self.on_closed is not None:
                    self.on_closed()
                break
            except Exception:
                logger.exception("Error reading from host connection")
                if self._pump_token is token and self.connection is connection and self.on_closed is not None:
                    self.on_closed()
                break
        else:
            # The cable reported itself closed (end of a stream, a dropped socket).
            if self._pump_token is token and self.connection is connection and self.on_closed is not None:
                self.on_closed()

    @property
    def connected(self) -> bool:
        """Whether a connection is attached."""
        return self.connection is not None

    def resize(self, rows: int, cols: int) -> None:
        """Tell the far end the screen's new size."""
        if self.connection is not None:
            self.connection.resize(rows, cols)
            self.tap.resized(rows, cols)

    def write(self, data: str, flush: bool = False):
        """Write data to the attached connection."""
        if self.connection is None:
            return None
        self.close_string()
        return self._put(data, flush)

    def _send(self, parts: tuple[str | bytes, ...]) -> None:
        """The parts as they are, with no string to end first."""
        if self.connection is None:
            return
        self._put("".join(parts) if all(isinstance(part, str) for part in parts) else _as_bytes(parts))

    def _put(self, data: str | bytes, flush: bool = False, always: bool = False):
        """Onto the wire, unless the host's XOFF has stopped the line: then it waits."""
        if self.connection is None:
            return None
        if self._stopped is not None and not always:
            self._stopped.append(data)
            return None
        self.tap.sent(data)
        result = self.connection.write(data) if isinstance(data, str) else self.connection.write_bytes(data)
        if flush:
            self.connection.flush()
        return result

    def transmit(self, *parts: str | bytes, flush: bool = False):
        """Send the parts as one write: text, unless a part is already bytes on the wire's terms."""
        if all(isinstance(part, str) for part in parts):
            return self.write("".join(parts), flush=flush)
        return self.write_bytes(_as_bytes(parts), flush)

    def write_bytes(self, data: bytes, flush: bool = False):
        """Write protocol bytes without passing them through UTF-8 encoding."""
        if self.connection is None:
            return None
        self.close_string()
        return self._put(data, flush)


def _as_bytes(parts: tuple[str | bytes, ...]) -> bytes:
    return b"".join(part if isinstance(part, bytes) else part.encode() for part in parts)
