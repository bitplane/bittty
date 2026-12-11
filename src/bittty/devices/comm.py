"""The comm ports' line settings: the host line, and the printer's serial line; and the host line's
input buffer, with its flow control.

DECSCS, DECSFC, DECSPP and DECSCP name the line they set; a printer selector configures the
printer port, and a comm selector the host line, which a model has with its serial host option.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..connections.buffers import XOFF, XON, ReceiveBuffer
from ..connections.printer_config import PrinterPortSelection
from ..connections.serial_line import (
    BAUD_BY_SELECTOR,
    RATE_BY_SELECTOR,
    SELECTOR_BY_BAUD,
    SELECTOR_BY_RATE,
    FlowControl,
    FlowThreshold,
    HostPortSelection,
    Parity,
)
from ..operations import param, param_count
from ..options import DEC_COMM_REPORTS, DEC_HOST_LINE, URXVT_CONTROLS, VT100_LINE_REPORT
from .base import Device

if TYPE_CHECKING:
    from ..operations import Operation
    from .board import Board

_PRINTER_BAUD = 4800  # the printer line's factory speed
# The VT100's speeds, as DECREPTPARM codes them (VT100 User Guide, table 3-12).
_VT100_SPEED = {
    baud: 8 * index
    for index, baud in enumerate(
        (50, 75, 110, 134, 150, 200, 300, 600, 1200, 1800, 2000, 2400, 3600, 4800, 9600, 19200)
    )
}
_PRINTER_PARITIES = frozenset({Parity.NONE, Parity.EVEN, Parity.ODD, Parity.MARK, Parity.SPACE})


class CommDevice(Device):
    """Holds the host line's settings and its input buffer, and routes line settings to the port they name."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.line = board.model.serial_line
        self.receive = ReceiveBuffer()
        self.has_host_line = DEC_HOST_LINE in board.model.provides
        self.handlers = {
            "DECSCS": self.select_speed,
            "DECSFC": self.select_flow_control,
            "DECSPP": self.set_port_parameters,
            "DECSCP": self.select_ports,
        }
        if self.has_host_line:
            self.handlers["DECSTRL"] = self.set_rate_limit
            board.host.configure(self.line)
        if DEC_COMM_REPORTS in board.model.provides:
            # A cable in memory or a pty makes no errors, and bittty runs one session (VT420).
            self.handlers["DSR_DATA_INTEGRITY"] = lambda op: board.reply("\x1b[?70n")
            self.handlers["DSR_SESSIONS"] = lambda op: board.reply("\x1b[?83n")
        if VT100_LINE_REPORT in board.model.provides:
            self.handlers["DECREQTPARM"] = self.report_parameters
        if URXVT_CONTROLS in board.model.provides:  # its line fixed past 19200 (command.C, CSI_78)
            self.handlers["DECREQTPARM"] = lambda op: op.args[0] in (0, 1) and board.reply(
                f"\x1b[{op.args[0] + 2};1;1;128;128;1;0x"
            )

    def report_parameters(self, operation: Operation) -> None:
        """DECREQTPARM — the VT100's report of its line: CSI sol ; par ; nbits ; xspeed ; rspeed ;
        clkmul ; flags x. Asked with 0, it says the terminal may also report unprompted (sol 2); with
        1, only when asked (3). Parity is 1 none, 4 odd, 5 even; bits 1 for eight, 2 for seven; a speed
        the code of its row in the VT100's table, 0 for 50 baud to 120 for 19200 (xterm's 128 past
        that); the clock multiplier is 1 and no STP switches are set."""
        asked = operation.args[0]
        if asked not in (0, 1):
            return
        line = self.line
        parity = {Parity.ODD: 4, Parity.ODD_UNCHECKED: 4, Parity.EVEN: 5, Parity.EVEN_UNCHECKED: 5}.get(line.parity, 1)
        bits = 1 if line.data_bits == 8 else 2
        speeds = (_VT100_SPEED.get(baud, 128) for baud in (line.transmit_baud, line.receive_baud or line.transmit_baud))
        self.board.reply(f"\x1b[{asked + 2};{parity};{bits};{';'.join(map(str, speeds))};1;0x")

    def input_waiting(self, count: int) -> None:
        """count characters wait unread: XOFF, at the XOFF point."""
        if self.receive.xoff(self.line, count):
            self.board.host.flow_control(XOFF)

    def input_read(self) -> None:
        """What waited is read: XON, if an XOFF went."""
        if self.receive.xon():
            self.board.host.flow_control(XON)

    def reset(self, hard: bool = True, *, disconnect: bool = True) -> None:
        """RIS clears the input and transmit buffers, as Clear Comm does, with XON if an XOFF went
        (VT420 RM appendix B). The VT420 and VT510, "When performing a RIS, the terminal sends XOFF to
        the host to stop communication. When the RIS is complete, the terminal sends XON", in the same
        breath as its disconnect: DECSR's has none."""
        if not hard:
            return
        board = self.board
        board.host.buffer.clear()
        if board.parser.stalled:
            board.parser.discard()
        flow = self.receive.clear(self.line, stop=disconnect and board.model.ris_flow_control)
        if flow:
            board.host.flow_control(flow)

    def update(self, **changes) -> None:
        """Change the host line's settings and offer the new line to the connection."""
        if not self.has_host_line:
            return
        line = replace(self.line, **changes)
        if line != self.line:
            self.line = line
            self.board.host.configure(line)

    def select_speed(self, operation: Operation) -> None:
        """DECSCS — host transmit (1) or receive (2), or printer (3); modem speeds are not kept."""
        params = operation.args[0]
        line = param_count(params)
        selector = param(params, 1, 0)
        if selector and selector not in BAUD_BY_SELECTOR:
            return
        baud = BAUD_BY_SELECTOR.get(selector)  # None: the line's default
        if line == 1:
            self.update(transmit_baud=baud or 9600)
        elif line == 2:
            self.update(receive_baud=baud)  # by default the receive speed follows the transmit speed
        elif line == 3:
            self.board.printer.configure(baud_rate=baud or _PRINTER_BAUD)

    def select_flow_control(self, operation: Operation) -> None:
        """DECSFC — a port's transmit and/or receive flow control, and its threshold."""
        params = operation.args[0]
        port, direction = param_count(params), param_count(params, 1)
        try:
            flow = FlowControl(param_count(params, 2))
            threshold = FlowThreshold(param_count(params, 3))
        except ValueError:
            return
        if port not in (1, 2) or direction not in (1, 2, 3):
            return
        changes = {}
        if direction in (1, 3):
            changes["transmit_flow_control"] = flow
        if direction in (2, 3):
            changes["receive_flow_control"] = flow
        if port == 1:
            self.update(flow_threshold=threshold, **changes)
        else:  # a printer port always uses the low threshold
            self.board.printer.configure(**changes)

    @property
    def obeys_xoff(self) -> bool:
        """Whether the host's XOFF stops the terminal sending: XON/XOFF transmit flow control."""
        return self.line.transmit_flow_control in (FlowControl.XON_XOFF, FlowControl.BOTH)

    def set_port_parameters(self, operation: Operation) -> None:
        """DECSPP — a port's word size, parity and stop bits."""
        params = operation.args[0]
        port, bits, stop = param_count(params), param_count(params, 1), param_count(params, 3)
        try:
            parity = Parity(param_count(params, 2))
        except ValueError:
            return
        if port not in (1, 2) or bits not in (1, 2) or stop not in (1, 2):
            return
        changes = {"data_bits": 8 if bits == 1 else 7, "parity": parity, "stop_bits": stop}
        if port == 1:
            self.update(**changes)
        elif parity in _PRINTER_PARITIES:
            self.board.printer.configure(**changes)

    def select_ports(self, operation: Operation) -> None:
        """DECSCP — the printer's port and the host session's."""
        params = operation.args[0]
        try:
            printer = PrinterPortSelection(param_count(params))
            host = HostPortSelection(param_count(params, 1))
        except ValueError:
            return
        self.update(port=host)
        self.board.printer.configure(port=printer)

    def set_rate_limit(self, operation: Operation) -> None:
        """DECSTRL — the transmit rate limit for graphic keys (2), function keys (3) or all (1)."""
        params = operation.args[0]
        keys, rate = param_count(params), RATE_BY_SELECTOR.get(param_count(params, 1))
        if rate is None or keys not in (1, 2, 3):
            return
        changes = {}
        if keys in (1, 2):
            changes["transmit_rate_limit"] = rate
        if keys in (1, 3):
            changes["function_key_rate_limit"] = rate
        self.update(**changes)

    def status_strings(self, request: str) -> tuple[str, ...] | None:
        """DECRQSS: restorable settings for each line the request covers, host first."""
        line, printer = self.line, self.board.printer
        host = self.has_host_line
        has_printer = printer.capabilities.configuration
        config = printer.configuration
        strings: list[str] = []
        if request == "*r":
            if host:
                receive = line.receive_baud or line.transmit_baud
                strings += [f"1;{SELECTOR_BY_BAUD[line.transmit_baud]}*r", f"2;{SELECTOR_BY_BAUD[receive]}*r"]
            if has_printer:
                strings.append(f"3;{SELECTOR_BY_BAUD[config.baud_rate]}*r")
        elif request == "*s":
            if host:
                threshold = int(line.flow_threshold)
                strings += [
                    f"1;1;{int(line.transmit_flow_control)};{threshold}*s",
                    f"1;2;{int(line.receive_flow_control)};{threshold}*s",
                ]
            if has_printer:
                strings += [
                    f"2;1;{int(config.transmit_flow_control)};1*s",
                    f"2;2;{int(config.receive_flow_control)};1*s",
                ]
        elif request == "+w":
            for port, settings, on in ((1, line, host), (2, config, has_printer)):
                if on:
                    bits = 1 if settings.data_bits == 8 else 2
                    strings.append(f"{port};{bits};{int(settings.parity)};{settings.stop_bits}+w")
        elif request == "*u" and (host or has_printer):
            strings.append(f"{int(config.port)};{int(line.port)}*u")
        elif request == '"u' and host:
            strings += [
                f'2;{SELECTOR_BY_RATE[line.transmit_rate_limit]}"u',
                f'3;{SELECTOR_BY_RATE[line.function_key_rate_limit]}"u',
            ]
        return tuple(strings) or None
