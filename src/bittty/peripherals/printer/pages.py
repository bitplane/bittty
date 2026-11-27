"""Physical page geometry and immutable virtual-printer page snapshots."""

from __future__ import annotations

from dataclasses import dataclass

from .languages.state import VirtualPrinterState

PRINT_UNITS_PER_INCH = 21_600


def _require_int(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")


@dataclass(frozen=True)
class PrinterRect:
    """A half-open rectangle in physical printer units.

    Whoever plugs a printer in describes its paper with these, so they check what they are given.
    """

    left: int
    top: int
    right: int
    bottom: int

    def __post_init__(self) -> None:
        for name in ("left", "top", "right", "bottom"):
            _require_int(name, getattr(self, name))
        if self.right < self.left:
            raise ValueError("right must not be less than left")
        if self.bottom < self.top:
            raise ValueError("bottom must not be less than top")

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


@dataclass(frozen=True)
class PrinterPageGeometry:
    """Physical sheet dimensions and the device's printable area, as given by whoever loads the paper."""

    width: int
    height: int
    printable_area: PrinterRect

    def __post_init__(self) -> None:
        _require_int("width", self.width)
        _require_int("height", self.height)
        if self.width <= 0:
            raise ValueError("width must be positive")
        if self.height <= 0:
            raise ValueError("height must be positive")
        if not isinstance(self.printable_area, PrinterRect):
            raise TypeError("printable_area must be a PrinterRect")
        if (
            self.printable_area.left < 0
            or self.printable_area.top < 0
            or self.printable_area.right > self.width
            or self.printable_area.bottom > self.height
        ):
            raise ValueError("printable_area must be contained within the sheet")


LETTER_PAGE_GEOMETRY = PrinterPageGeometry(
    width=PRINT_UNITS_PER_INCH * 17 // 2,
    height=PRINT_UNITS_PER_INCH * 11,
    printable_area=PrinterRect(
        0,
        0,
        PRINT_UNITS_PER_INCH * 17 // 2,
        PRINT_UNITS_PER_INCH * 11,
    ),
)


@dataclass(frozen=True)
class PrinterPageItem:
    """Base record for one mark in a printer page's display list."""

    bounds: PrinterRect


@dataclass(frozen=True)
class PrinterTextRun(PrinterPageItem):
    """One positioned run of printable source bytes; `text` is their ASCII decoding, or None."""

    data: bytes
    text: str | None
    advance: int
    state: VirtualPrinterState


@dataclass(frozen=True)
class PrinterControlToken(PrinterPageItem):
    """One positioned CRM graphic token."""

    source: bytes
    text: str
    advance: int
    state: VirtualPrinterState


@dataclass(frozen=True)
class PrinterRenditionSpan(PrinterPageItem):
    """A lined horizontal movement produced by HPA or HPR."""

    state: VirtualPrinterState


@dataclass(frozen=True)
class PrinterBitImage(PrinterPageItem):
    """Packed vertical slices emitted by an IBM PPDS bit-image command."""

    data: bytes
    horizontal_dpi: int
    vertical_dpi: int
    pins: int
    adjacent_dots: bool
    state: VirtualPrinterState


@dataclass(frozen=True)
class PrinterDownloadedGlyph:
    """One retained 9-pin IBM downloadable character definition."""

    code_point: int
    attributes: bytes
    columns: bytes


@dataclass(frozen=True)
class PrinterPage:
    """An immutable physical-page display-list snapshot."""

    number: int
    geometry: PrinterPageGeometry
    items: tuple[PrinterPageItem, ...] = ()


class _PrinterPageStore:
    """Single-writer mutable storage behind immutable public page snapshots."""

    def __init__(self, geometry: PrinterPageGeometry) -> None:
        self.geometry = geometry
        self.number = 1
        self._items: list[PrinterPageItem] = []
        self._completed: list[PrinterPage] = []

    @property
    def current_page(self) -> PrinterPage:
        return PrinterPage(self.number, self.geometry, tuple(self._items))

    @property
    def completed_pages(self) -> tuple[PrinterPage, ...]:
        return tuple(self._completed)

    def append(self, item: PrinterPageItem) -> None:
        self._items.append(item)

    def checkpoint(self) -> int:
        """Return a token that can roll back subsequently appended page items."""
        return len(self._items)

    def truncate(self, checkpoint: int) -> None:
        """Discard items appended after a checkpoint on the current page."""
        del self._items[checkpoint:]

    def complete(self) -> PrinterPage:
        """Eject the current page, blank or not, and start the next."""
        page = self.current_page
        self._completed.append(page)
        self.number += 1
        self._items = []
        return page

    def take_completed_pages(self) -> tuple[PrinterPage, ...]:
        pages = tuple(self._completed)
        self._completed.clear()
        return pages
