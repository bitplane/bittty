"""The virtual printer: a simulation of the box on the far end of the cable.

Tier 3 of the peripheral model (see docs/peripherals.md). Nothing here is part of
the terminal — the board runs identically with nothing plugged into its printer
port. Physical identity and report repertoire come from a PrinterModel, the
printer's equivalent of the terminal's Model.

The printer is the cable end, its status reports and its mechanical events. The
languages decode the stream and drive the mechanism; the carriage moves the head
and puts marks on the pages.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum

from ...connections import InboundLine, PrinterStatus
from ...connections.printer_config import PrinterConfiguration, PrinterType
from .carriage import Carriage, PrinterMechanicalEvent
from .languages import _PrinterLanguageEngine
from .mechanism import PrinterMechanism
from .models import DEFAULT_MODELS, PrinterModel
from .pages import PrinterDownloadedGlyph, PrinterPage, PrinterPageGeometry, _PrinterPageStore
from .state import PrinterLanguage, VirtualPrinterState, _PrinterReportCommand


class PrinterUnsolicitedReports(Enum):
    """Status reports emitted when the virtual printer's condition changes."""

    DISABLED = "disabled"
    BRIEF = "brief"
    EXTENDED = "extended"


class VirtualPrinter:
    """A duplex virtual printer with streaming printer-language state.

    It keeps pages, not bytes: pass trace=True to also keep every byte received in
    `trace`, which otherwise would grow for as long as the child prints.
    """

    def __init__(
        self,
        device_type: PrinterType | None = None,
        *,
        profile: PrinterModel | None = None,
        page_geometry: PrinterPageGeometry | None = None,
        status: PrinterStatus = PrinterStatus.READY,
        on_actuate: Callable[[PrinterMechanicalEvent], None] | None = None,
        trace: bool = False,
    ) -> None:
        if profile is None:
            resolved_type = PrinterType.DEC_ANSI if device_type is None else PrinterType(device_type)
            profile = DEFAULT_MODELS[resolved_type]
        elif device_type is not None and PrinterType(device_type) is not profile.device_type:
            raise ValueError("device_type must match profile.device_type")
        page_geometry = profile.page_geometry if page_geometry is None else page_geometry
        self._profile = profile
        self._unsolicited_reports = PrinterUnsolicitedReports.DISABLED
        self._status = PrinterStatus(status)
        self.closed = False
        self.configuration: PrinterConfiguration | None = None
        self.trace: bytearray | None = bytearray() if trace else None
        self._inbound = InboundLine()
        self._device_type = profile.device_type
        self._page_store = _PrinterPageStore(page_geometry)
        self.on_actuate = on_actuate
        self._mechanical_events: list[PrinterMechanicalEvent] = []
        initial_language = (
            PrinterLanguage.IBM_PROPRINTER if self._device_type is PrinterType.PROPRINTER else PrinterLanguage.DEC_PPL
        )
        self._carriage = Carriage(
            self._page_store, initial_language, state=lambda: self._language_engine.state, actuate=self._actuate
        )
        self._mechanism = PrinterMechanism(self._carriage)
        self._language_engine = _PrinterLanguageEngine(
            self._mechanism,
            initial_language,
            supports_proprinter_switching=self._device_type is PrinterType.DEC_AND_IBM,
            on_report=self._report,
        )

    @property
    def device_type(self) -> PrinterType:
        """Return this virtual printer's immutable physical language capability."""
        return self._device_type

    @property
    def profile(self) -> PrinterModel:
        """Return this printer's immutable model identity and capabilities."""
        return self._profile

    @property
    def unsolicited_reports(self) -> PrinterUnsolicitedReports:
        """Return the currently selected asynchronous status-report mode."""
        return self._unsolicited_reports

    @property
    def state(self) -> VirtualPrinterState:
        """Return an immutable snapshot of the interpreted printer state."""
        return self._language_engine.state

    @property
    def page_geometry(self) -> PrinterPageGeometry:
        """Return this printer's immutable physical sheet geometry."""
        return self._page_store.geometry

    @property
    def current_page(self) -> PrinterPage:
        """Return an immutable snapshot of the current page."""
        self._carriage.flush()
        return self._page_store.current_page

    @property
    def completed_pages(self) -> tuple[PrinterPage, ...]:
        """Return completed pages without releasing them."""
        return self._page_store.completed_pages

    def take_completed_pages(self) -> tuple[PrinterPage, ...]:
        """Return completed pages and release the printer's references to them."""
        return self._page_store.take_completed_pages()

    @property
    def downloaded_glyphs(self) -> tuple[PrinterDownloadedGlyph, ...]:
        """Return the current IBM downloadable-character definitions by code point."""
        glyphs = self._mechanism.glyphs
        return tuple(glyphs[code] for code in sorted(glyphs))

    @property
    def mechanical_events(self) -> tuple[PrinterMechanicalEvent, ...]:
        """Return queued physical actions without consuming them.

        Nothing queues while an on_actuate listener is attached: you either poll
        or you subscribe, and queueing for a subscriber nobody drains is a leak.
        Events from before a late attach stay here until taken.
        """
        return tuple(self._mechanical_events)

    def take_mechanical_events(self) -> tuple[PrinterMechanicalEvent, ...]:
        """Return and clear queued physical actions."""
        events = tuple(self._mechanical_events)
        self._mechanical_events.clear()
        return events

    def _actuate(self, event: PrinterMechanicalEvent) -> None:
        """Announce a physical action to a listener, or queue it for a poller."""
        if self.on_actuate is None:
            self._mechanical_events.append(event)
        else:
            self.on_actuate(event)

    # --- the cable's far end --- #

    @property
    def status(self) -> PrinterStatus:
        return self._status

    @status.setter
    def status(self, status: PrinterStatus) -> None:
        status = PrinterStatus(status)
        previous = self._status
        self._status = status
        if status is not previous:
            self._status_changed()

    async def read_bytes_async(self, size: int) -> bytes:
        return await self._inbound.read(size)

    def send_bytes(self, data: bytes) -> None:
        """Send bytes from the printer toward the host."""
        self._inbound.send(data)

    def take_inbound(self) -> bytes:
        """Everything the printer has sent that nobody has read yet, removed from the line."""
        return self._inbound.take()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def configure(self, configuration: PrinterConfiguration) -> None:
        """Apply adapter configuration without changing the fixed printer identity."""
        self.configuration = configuration
        self._language_engine.set_ibm_code_page(configuration.code_page)

    def write_bytes(self, data: bytes) -> int:
        if self.closed:
            raise ValueError("printer is closed")
        if self.trace is not None:
            self.trace += data
        self._language_engine.feed(data)
        return len(data)

    def reset(self) -> None:
        """Restore the physical printer's power-on language state."""
        self._language_engine.reset()
        self._unsolicited_reports = PrinterUnsolicitedReports.DISABLED

    # --- reports up the cable --- #

    def _report(self, command: _PrinterReportCommand) -> None:
        if command is _PrinterReportCommand.PRIMARY_ATTRIBUTES:
            self._send_parameter_report(b"\x1b[?", self.profile.primary_device_attributes, b"c")
        elif command is _PrinterReportCommand.SECONDARY_ATTRIBUTES:
            self._send_parameter_report(b"\x1b[>", self.profile.secondary_device_attributes, b"c")
        elif command is _PrinterReportCommand.EXTENDED_STATUS:
            self._send_status_report(extended=True)
        elif command is _PrinterReportCommand.DISABLE_UNSOLICITED_STATUS:
            self._unsolicited_reports = PrinterUnsolicitedReports.DISABLED
        elif command is _PrinterReportCommand.ENABLE_BRIEF_STATUS:
            self._unsolicited_reports = PrinterUnsolicitedReports.BRIEF
            self._send_status_report(extended=True)
        elif command is _PrinterReportCommand.ENABLE_EXTENDED_STATUS:
            self._unsolicited_reports = PrinterUnsolicitedReports.EXTENDED
            self._send_status_report(extended=True)
        elif command is _PrinterReportCommand.CURSOR_POSITION and self.profile.supports_cursor_position_report:
            row, column = self._carriage.position()
            self.send_bytes(f"\x1b[{row};{column}R".encode("ascii"))

    def _send_parameter_report(self, prefix: bytes, parameters: tuple[int, ...] | None, final: bytes) -> None:
        if parameters is None:
            return
        body = b";".join(str(parameter).encode("ascii") for parameter in parameters)
        self.send_bytes(prefix + body + final)

    def _status_parameters(self) -> tuple[int, ...]:
        if self.status in (PrinterStatus.READY, PrinterStatus.ASSIGNED):
            return self.profile.ready_status_parameters
        if self.status is PrinterStatus.OFFLINE:
            return self.profile.offline_status_parameters
        return self.profile.unavailable_status_parameters

    def _send_status_report(self, *, extended: bool) -> None:
        parameters = self._status_parameters()
        error = self.status not in (PrinterStatus.READY, PrinterStatus.ASSIGNED)
        self.send_bytes(b"\x1b[3n" if error else b"\x1b[0n")
        if extended:
            self._send_parameter_report(b"\x1b[?", parameters, b"n")

    def _status_changed(self) -> None:
        if self._unsolicited_reports is not PrinterUnsolicitedReports.DISABLED:
            self._send_status_report(extended=self._unsolicited_reports is PrinterUnsolicitedReports.EXTENDED)
