"""The host line's two buffers: what the terminal has received and not read, and what it has to
send and may not. The VT510 RM calls them the receive silo and the transmit silo, and Clear Comm
clears both.

Each direction has its own flow control. The terminal sends XOFF when its input buffer fills to
the XOFF point and XON when it is read (receive flow control, ReceiveBuffer); the host's XOFF stops
the terminal sending until its XON (transmit flow control, TransmitBuffer). XON and XOFF act as
they arrive, read or not, and go out ahead of whatever waits.
"""

from __future__ import annotations

from dataclasses import dataclass

from .serial_line import FlowControl, FlowThreshold, SerialLine

XOFF, XON = "\x13", "\x11"  # DC3 and DC1
_SOFTWARE = (FlowControl.XON_XOFF, FlowControl.BOTH)  # flow control by XON and XOFF


def xoff_point(line: SerialLine) -> int:
    """Where the input buffer sends XOFF: 64 characters, or DECSFC's high threshold, 768."""
    return 64 if line.flow_threshold == FlowThreshold.LOW else 768


class ReceiveBuffer:
    """The input buffer: the host's data waiting unread while Hold Screen holds the screen, or a
    waiting report stops the VT420 reading. With XON/XOFF receive flow control it asks for XOFF
    once, at the XOFF point, and for XON once it is read."""

    def __init__(self) -> None:
        self._data = bytearray()
        self._xoff_sent = False

    def __len__(self) -> int:
        return len(self._data)

    def keep(self, data: bytes) -> None:
        self._data += data

    def take(self) -> bytes:
        """What waited, emptying the buffer."""
        data, self._data = bytes(self._data), bytearray()
        return data

    def xoff(self, line: SerialLine, unread: int) -> bool:
        """Whether XOFF goes, with unread characters waiting: once, at the XOFF point."""
        if self._xoff_sent or line.receive_flow_control not in _SOFTWARE or unread < xoff_point(line):
            return False
        self._xoff_sent = True
        return True

    def xon(self) -> bool:
        """Whether XON goes, now that what waited is read: if an XOFF went."""
        sent, self._xoff_sent = self._xoff_sent, False
        return sent

    def clear(self, line: SerialLine, *, stop: bool = False) -> str:
        """Clear Comm: what waited is gone. The flow controls it sends: XON if an XOFF went, and with
        stop, an XOFF before it (the VT420's and VT510's RIS, around its disconnect)."""
        self._data = bytearray()
        xoff = stop and not self._xoff_sent and line.receive_flow_control in _SOFTWARE
        return (XOFF if xoff else "") + (XON if xoff or self.xon() else "")


@dataclass(frozen=True)
class TransmitBufferSpec:
    """A model's transmit buffer. reports: how many replies it holds while the host's XOFF stops the
    line before the terminal reads no further; None, no limit. The VT420 moves a report into its
    256-byte transmit buffer only when that is empty and has room for one more in its report buffer;
    with that one waiting its firmware takes none of the host's data (23-068E9-00, 0x489F)."""

    reports: int | None = None


VT420_TRANSMIT_BUFFER = TransmitBufferSpec(reports=2)


class TransmitBuffer:
    """What the terminal sends while the host's XOFF stops the line, in order, to go at XON."""

    def __init__(self, spec: TransmitBufferSpec = TransmitBufferSpec()) -> None:
        self.spec = spec
        self._waiting: list[str | bytes] | None = None  # None: the line runs
        self._reports = 0

    @property
    def stopped(self) -> bool:
        """Whether the host's XOFF has stopped the terminal sending."""
        return self._waiting is not None

    @property
    def full(self) -> bool:
        """Whether it holds all the reports it can: the terminal reads no further until XON."""
        return self.spec.reports is not None and self._reports >= self.spec.reports

    def stop(self) -> None:
        """XOFF from the host."""
        if self._waiting is None:
            self._waiting = []

    def keep(self, data: str | bytes, *, report: bool = False) -> None:
        self._waiting.append(data)
        self._reports += report

    def start(self) -> list[str | bytes]:
        """XON from the host: what waited, to go in order."""
        waiting, self._waiting, self._reports = self._waiting or [], None, 0
        return waiting

    def clear(self) -> None:
        """Clear Comm: what waited is gone, and the line runs."""
        self.start()
