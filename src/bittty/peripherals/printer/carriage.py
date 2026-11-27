"""The carriage: the print head, the paper under it, and the layout a language programs around them.

A language parser decides what a byte means; the carriage does it. It knows where the head is,
the margins, pitch, form length and tab stops it moves within, and it images text, control
tokens and bit images onto the page in physical units. The mechanical actions it performs
that nobody can see on paper (the bell, a page ejecting) it announces through `actuate`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum

from .pages import (
    PRINT_UNITS_PER_INCH,
    PrinterBitImage,
    PrinterControlToken,
    PrinterRect,
    PrinterRenditionSpan,
    PrinterTextRun,
    _PrinterPageStore,
)
from .state import PrintDirection, PrinterLanguage, VirtualPrinterState

_DECIPOINT = PRINT_UNITS_PER_INCH // 720
_IBM_LINE_UNIT = PRINT_UNITS_PER_INCH // 216
_CENTIMETRE = PRINT_UNITS_PER_INCH / 2.54

# DECSHORP: the character advance each parameter selects, from DEC's table in centipoints.
_HORIZONTAL_PITCHES = {
    0: 720 * 3,
    1: 720 * 3,
    2: 600 * 3,
    3: 545 * 3,
    4: 436 * 3,
    5: 1440 * 3,
    6: 1200 * 3,
    7: 1090 * 3,
    8: 872 * 3,
    9: 480 * 3,
    11: 420 * 3,
    12: 840 * 3,
    13: 400 * 3,
    14: 800 * 3,
    15: 720 * 3,
}

# DECVERP: the line advance each parameter selects; 21-23 and 31-33 are metric.
_VERTICAL_PITCHES = {
    0: 1200 * 3,
    1: 1200 * 3,
    2: 900 * 3,
    3: 600 * 3,
    4: 3600 * 3,
    5: 2400 * 3,
    6: 1800 * 3,
    10: 1200 * 3,
    11: 1200 * 3,
    12: 900 * 3,
    13: 600 * 3,
    14: 3600 * 3,
    15: 2400 * 3,
    16: 1800 * 3,
    21: round(_CENTIMETRE / 4),
    22: round(_CENTIMETRE / 2),
    23: round(_CENTIMETRE),
    31: round(_CENTIMETRE / 4),
    32: round(_CENTIMETRE / 2),
    33: round(_CENTIMETRE),
}

# A proportional face sets each letter in its own width. No DEC or IBM width table was to hand
# (see docs/peripherals.md, Unverified), so this models the shape of one: the thin letters and
# the space take half a cell, everything else a whole one.
_THIN = frozenset(b" !'(),.:;I[]`fijlrt|")


class PrinterMechanicalAction(Enum):
    """Observable physical actions produced by the virtual mechanism."""

    BELL = "bell"
    PAGE_EJECT = "page-eject"
    PRINT_LEFT_TO_RIGHT = "print-left-to-right"
    PRINT_RIGHT_TO_LEFT = "print-right-to-left"


@dataclass(frozen=True)
class PrinterMechanicalEvent:
    """One untimed mechanical action for a chrome or hardware bridge.

    These never reach the board. A real printer's bell rings at the printer, and
    a serial cable carries no signal for it — so they go to whoever plugged the
    printer in, never up the port. See docs/peripherals.md.
    """

    action: PrinterMechanicalAction
    page_number: int
    x: int
    y: int


@dataclass
class _Layout:
    """The page layout a printer language programs: margins, pitch, form length and tab stops.

    Power-on and a language reset build a fresh one. Entering the IBM language sets the
    DEC layout aside whole, rather than field by field.
    """

    left_margin: int
    right_margin: int
    top_margin: int
    bottom_margin: int
    logical_page_bottom: int
    horizontal_advance: int = PRINT_UNITS_PER_INCH // 10
    vertical_advance: int = PRINT_UNITS_PER_INCH // 6
    base_horizontal_advance: int = PRINT_UNITS_PER_INCH // 10  # the IBM pitch, before double width
    double_width: bool = False
    perforation_skip: int = 0
    no_forms: bool = False
    vertical_grid_pending: bool = False
    horizontal_tabs: set[int] = field(default_factory=set)
    vertical_tabs: set[int] = field(default_factory=set)

    @classmethod
    def power_on(cls, area: PrinterRect, language: PrinterLanguage) -> _Layout:
        """10 pitch, 6 lines per inch, the whole printable area, and the power-on tab stops.

        Horizontal stops every eight columns; vertical stops on every line, except under
        the IBM language, which powers on with none.
        """
        layout = cls(area.left, area.right, area.top, area.bottom, area.bottom)
        columns = area.width // (420 * 3) + 2
        layout.horizontal_tabs = {
            area.left + (column - 1) * layout.horizontal_advance for column in range(9, columns + 1, 8)
        }
        if language is not PrinterLanguage.IBM_PROPRINTER:
            lines = area.height // (600 * 3) + 2
            layout.vertical_tabs = {area.top + (line - 1) * layout.vertical_advance for line in range(1, lines + 1)}
        return layout


class Carriage:
    """The print head over the paper, and the layout it moves within.

    Text is buffered into one pending run while it stays contiguous: same line, same
    pitch, same state, and the head where the run ends. Anything else that reaches the
    page flushes it first, so the display list stays in the order things were printed.

    A dot-matrix head prints a line as it strokes across the paper, when the line ends:
    a line that leaves no mark costs no stroke. A bidirectional head prints on its way
    back as well, so it strokes right to left after it has ended up at the right; a
    unidirectional head (DECUPM, IBM ESC U 1) always returns first and prints left to
    right, trading speed for dots that line up from one line to the next.
    """

    def __init__(
        self,
        pages: _PrinterPageStore,
        language: PrinterLanguage,
        *,
        state: Callable[[], VirtualPrinterState],
        actuate: Callable[[PrinterMechanicalEvent], None],
    ) -> None:
        self._pages = pages
        self._area = pages.geometry.printable_area
        self._state = state
        self._actuate = actuate
        self._pending = bytearray()
        self._pending_key: tuple = ()
        self._pending_x = 0
        self._pending_end = 0
        self._line_start = 0
        self._line_marked = False
        self._head_at_right = False
        self.reset(language)

    def reset(self, language: PrinterLanguage) -> None:
        """Power-on: the head at the top left of the printable area, and the language's power-on layout."""
        self._new_line()
        self._x = self._area.left
        self._y = self._area.top
        self._right_margin_flag = False
        self._layout = _Layout.power_on(self._area, language)
        self._dec_layout = self._layout  # the DEC layout, set aside while the IBM language runs

    def position(self) -> tuple[int, int]:
        """The head's line and column on the current pitch grid, counted from 1."""
        return (
            (self._y - self._area.top) // self._layout.vertical_advance + 1,
            (self._x - self._area.left) // self._layout.horizontal_advance + 1,
        )

    # --- imaging --------------------------------------------------------- #

    def print_text(self, data: bytes) -> None:
        """Image printable bytes at the head, wrapping or truncating at the right margin."""
        state = self._state()
        if data.isascii():
            self._image_text(data, state, ascii_run=True)
            return
        start = 0
        size = len(data)
        while start < size:
            ascii_run = data[start] < 0x80
            end = start + 1
            while end < size and (data[end] < 0x80) == ascii_run:
                end += 1
            self._image_text(data[start:end], state, ascii_run=ascii_run)
            start = end

    def _image_text(self, data: bytes, state: VirtualPrinterState, *, ascii_run: bool) -> None:
        blank = 0x20 if ascii_run else 0xA0
        offset = 0
        size = len(data)
        while offset < size:
            if not self._prepare_to_image(state):
                return
            cell = self._layout.horizontal_advance
            room = self._layout.right_margin - self._x
            if state.settings.proportional_spacing:
                end, width = _fit_proportionally(data, offset, room, cell)
            else:
                end = min(size, offset + room // cell)
                width = (end - offset) * cell
            self._set_text(data[offset:end], width, state, ascii_run=ascii_run)
            self._line_marked = self._line_marked or data.count(blank, offset, end) != end - offset
            offset = end

    def _set_text(self, data: bytes, width: int, state: VirtualPrinterState, *, ascii_run: bool) -> None:
        key = (ascii_run, state, self._y, self._layout.horizontal_advance, self._layout.vertical_advance)
        if self._pending and (key != self._pending_key or self._x != self._pending_end):
            self.flush()
        if not self._pending:
            self._pending_key = key
            self._pending_x = self._x
        self._pending += data
        self._x += width
        self._pending_end = self._x

    def flush(self) -> None:
        """Put the pending text run on the page."""
        if not self._pending:
            return
        data = bytes(self._pending)
        self._pending.clear()
        ascii_run, state, y, _, height = self._pending_key
        self._pages.append(
            PrinterTextRun(
                PrinterRect(self._pending_x, y, self._pending_end, y + height),
                data,
                data.decode("ascii") if ascii_run else None,
                self._pending_end - self._pending_x,
                state,
            )
        )

    def _append(self, item, *, marks: bool = True) -> None:
        self.flush()
        self._pages.append(item)
        self._line_marked = self._line_marked or marks

    def print_control_token(self, source: bytes, text: str) -> None:
        """CRM: image a control's name as graphic text, wrapping as text would."""
        state = self._state()
        offset = 0
        while offset < len(text):
            if not self._prepare_to_image(state):
                return
            cell = self._layout.horizontal_advance
            end = min(len(text), offset + (self._layout.right_margin - self._x) // cell)
            advance = (end - offset) * cell
            self._append(
                PrinterControlToken(
                    PrinterRect(self._x, self._y, self._x + advance, self._y + self._layout.vertical_advance),
                    source,
                    text[offset:end],
                    advance,
                    state,
                )
            )
            self._x += advance
            offset = end

    def print_bit_image(self, horizontal_dpi: int, pins: int, adjacent_dots: bool, data: bytes) -> None:
        """Image whole vertical slices of dots, clipped to the columns left before the right margin."""
        bytes_per_column = pins // 8
        if len(data) < bytes_per_column:
            return  # a partial slice fires no pins
        height = pins * PRINT_UNITS_PER_INCH // 72
        if not self._layout.no_forms and self._y + height > self._layout.bottom_margin:
            self._form_feed()
        column_advance = PRINT_UNITS_PER_INCH // horizontal_dpi
        available_columns = max(0, (self._layout.right_margin - self._x) // column_advance)
        columns = min(len(data) // bytes_per_column, available_columns)
        if columns == 0:
            self._right_margin_flag = True
            return
        width = columns * column_advance
        image = data[: columns * bytes_per_column]
        self._append(
            PrinterBitImage(
                PrinterRect(self._x, self._y, self._x + width, self._y + height),
                image,
                horizontal_dpi,
                72,
                pins,
                adjacent_dots,
                self._state(),
            ),
            marks=any(image),
        )
        self._x += width
        self._right_margin_flag = self._x >= self._layout.right_margin

    def _prepare_to_image(self, state: VirtualPrinterState) -> bool:
        layout = self._layout
        if layout.right_margin - layout.left_margin < layout.horizontal_advance:
            self._right_margin_flag = True
            return False
        if not self._vertical_cell_fits(self._y):
            self._form_feed()
        if not self._right_margin_flag and self._x + layout.horizontal_advance <= layout.right_margin:
            return True
        if state.settings.control_representation or state.settings.autowrap:
            self._right_margin_flag = False
            self._advance_line(home=True)
            return self._x + layout.horizontal_advance <= layout.right_margin
        self._right_margin_flag = True
        return False

    # --- format effectors ------------------------------------------------- #

    def control(self, byte: int) -> None:
        """Obey a format effector: BS, HT, LF, VT, FF, CR or NEL."""
        {
            0x08: self._backspace,
            0x09: self._horizontal_tab,
            0x0A: self._line_feed,
            0x0B: self._vertical_tab,
            0x0C: self.form_feed,
            0x0D: self._carriage_return,
            0x85: self.next_line,
        }[byte]()

    def _backspace(self) -> None:
        if not self._right_margin_flag:
            self._x = max(self._layout.left_margin, self._x - self._layout.horizontal_advance)

    def _horizontal_tab(self) -> None:
        layout = self._layout
        stops = (
            stop
            for stop in layout.horizontal_tabs
            if self._x < stop < layout.right_margin and stop >= layout.left_margin
        )
        # Past the last stop the DEC head goes to the right margin; the IBM one stays put.
        ibm = self._state().language is PrinterLanguage.IBM_PROPRINTER
        target = min(stops, default=self._x if ibm else layout.right_margin)
        if target == self._x:
            return
        if target >= layout.right_margin:
            self._x = layout.right_margin
            self._right_margin_flag = True
        else:
            self._x = target

    def _line_feed(self) -> None:
        settings = self._state().settings
        self._advance_line(home=settings.control_representation or settings.line_feed_new_line)

    def _vertical_tab(self) -> None:
        layout = self._layout
        if layout.no_forms:
            self._advance_line(home=False)
            return
        self._align_vertical_grid()
        last = self._last_vertical_position()
        target = min(
            (stop for stop in layout.vertical_tabs if self._y < stop <= last and stop >= layout.top_margin),
            default=None,
        )
        state = self._state()
        if target is None and state.language is PrinterLanguage.IBM_PROPRINTER:
            self._advance_line(home=state.settings.carriage_return_new_line)
            return
        self._new_line()
        self._y = last if target is None else target

    def form_feed(self) -> None:
        """FF: eject the page; the IBM language also returns the head to the left margin."""
        self._form_feed()
        if self._state().language is PrinterLanguage.IBM_PROPRINTER:
            self._x = self._layout.left_margin
            self._right_margin_flag = False

    def _carriage_return(self) -> None:
        if self._state().settings.carriage_return_new_line:
            self._advance_line(home=True)
            return
        self._new_line()
        self._x = self._layout.left_margin
        self._right_margin_flag = False

    def next_line(self) -> None:
        """NEL: the left margin of the next line."""
        self._advance_line(home=True)

    def bell(self) -> None:
        self._actuate_here(PrinterMechanicalAction.BELL, self._pages.number)

    def _actuate_here(self, action: PrinterMechanicalAction, page_number: int) -> None:
        self._actuate(PrinterMechanicalEvent(action, page_number, self._x, self._y))

    # --- paper motion ----------------------------------------------------- #

    def _new_line(self) -> None:
        """End the line buffer: the head strokes across if it marks the paper, and what CAN cancels starts here."""
        self.flush()
        if self._line_marked:
            leftward = self._head_at_right and self._state().settings.direction is PrintDirection.BIDIRECTIONAL
            self._head_at_right = not leftward
            action = (
                PrinterMechanicalAction.PRINT_RIGHT_TO_LEFT if leftward else PrinterMechanicalAction.PRINT_LEFT_TO_RIGHT
            )
            self._actuate_here(action, self._pages.number)
        self._line_marked = False
        self._line_start = self._pages.checkpoint()

    def cancel_line(self) -> None:
        """IBM CAN: discard what was printed since the line buffer began; the head stays put."""
        self.flush()
        self._pages.truncate(self._line_start)
        self._line_marked = False

    def _vertical_cell_fits(self, top: int) -> bool:
        layout = self._layout
        if layout.no_forms:
            return True
        if layout.bottom_margin - layout.top_margin < layout.vertical_advance:
            return top == layout.top_margin
        return top + layout.vertical_advance <= layout.bottom_margin

    def _advance_line(self, *, home: bool) -> None:
        self._new_line()
        self._align_vertical_grid()
        if home:
            self._x = self._layout.left_margin
            self._right_margin_flag = False
        next_y = self._y + self._layout.vertical_advance
        if self._vertical_cell_fits(next_y):
            self._y = next_y
        else:
            self._form_feed()

    def _form_feed(self) -> None:
        if self._layout.no_forms:
            self._advance_line(home=False)
            return
        self._new_line()
        completed = self._pages.complete()
        self._actuate_here(PrinterMechanicalAction.PAGE_EJECT, completed.number)
        self._y = self._layout.top_margin
        self._line_start = self._pages.checkpoint()

    def feed(self, units_216: int) -> None:
        """IBM ESC J: feed the paper n/216 inch, and begin a new line for CAN to cancel."""
        self._new_line()
        if units_216 > 0:
            target = self._y + units_216 * _IBM_LINE_UNIT
            if self._layout.no_forms or target < self._layout.bottom_margin:
                self._y = target
            else:
                self._form_feed()

    # --- DEC PPL layout ---------------------------------------------------- #

    def set_horizontal_pitch(self, parameter: int) -> None:
        """DECSHORP: select a pitch from DEC's table; the horizontal margins return to the printable area.

        Under pitch select mode (DECPSM) the font decides the pitch, so DECSHORP's pitch is
        refused; the one face modelled is 10 pitch.
        """
        layout = self._layout
        old_advance = layout.horizontal_advance
        new_advance = None if self._state().settings.pitch_from_font else _HORIZONTAL_PITCHES.get(parameter)
        layout.left_margin = self._area.left
        layout.right_margin = self._area.right
        self._right_margin_flag = False
        if new_advance is None:
            return
        layout.horizontal_advance = new_advance
        origin = self._area.left
        layout.horizontal_tabs = {
            origin + (stop - origin) * new_advance // old_advance for stop in layout.horizontal_tabs
        }
        self._x = _grid_ceiling(self._x, origin, new_advance)

    def set_vertical_pitch(self, parameter: int) -> None:
        """DECVERP: select a line spacing; the head finds the new grid at its next vertical motion."""
        new_advance = _VERTICAL_PITCHES.get(parameter)
        if new_advance is None:
            return
        layout = self._layout
        old_advance = layout.vertical_advance
        origin = self._area.top
        layout.vertical_advance = new_advance
        layout.vertical_tabs = {origin + (stop - origin) * new_advance // old_advance for stop in layout.vertical_tabs}
        if not layout.no_forms:
            layout.top_margin = min(_grid_ceiling(layout.top_margin, origin, new_advance), layout.logical_page_bottom)
            layout.bottom_margin = min(
                _grid_ceiling(layout.bottom_margin, origin, new_advance), layout.logical_page_bottom
            )
            layout.vertical_grid_pending = True

    def set_page_length(self, parameter: int) -> None:
        """DECSLPP: the form length in lines; 0 selects no forms, where paper is one endless sheet."""
        if parameter == 0:
            self._layout.no_forms = True
            self._layout.vertical_grid_pending = False
            return
        self._set_form_length(self._distance(parameter, horizontal=False))

    def _set_form_length(self, length: int) -> None:
        layout = self._layout
        layout.no_forms = False
        layout.logical_page_bottom = self._area.top + min(length, self._area.height)
        layout.top_margin = self._area.top
        layout.bottom_margin = layout.logical_page_bottom

    def set_horizontal_margins(self, left: int, right: int) -> None:
        """DECSLRM (and IBM ESC X): 0 keeps a margin; margins that would cross are refused."""
        layout = self._layout
        new_left = layout.left_margin if left == 0 else self._position(left, horizontal=True)
        new_right = layout.right_margin if right == 0 else self._area.left + self._distance(right, horizontal=True)
        new_right = min(new_right, self._area.right)
        if new_left > new_right or new_left > self._area.right:
            return
        layout.left_margin = new_left
        layout.right_margin = new_right
        if self._x < new_left:
            self._x = new_left
        elif self._x > new_right:
            self._x = new_right
            self._right_margin_flag = True

    def set_vertical_margins(self, top: int, bottom: int) -> None:
        """DECSTBM: 0 keeps a margin; there are none without forms."""
        layout = self._layout
        if layout.no_forms:
            return
        new_top = layout.top_margin if top == 0 else self._position(top, horizontal=False)
        new_bottom = layout.bottom_margin if bottom == 0 else self._area.top + self._distance(bottom, horizontal=False)
        new_bottom = min(new_bottom, layout.logical_page_bottom)
        if new_top > new_bottom or new_top > layout.logical_page_bottom:
            return
        layout.top_margin = new_top
        layout.bottom_margin = new_bottom
        layout.vertical_grid_pending = False
        if self._y < new_top:
            self._y = new_top
        elif self._y > self._last_vertical_position():
            self._form_feed()

    def horizontal_absolute(self, parameter: int) -> None:
        """HPA: to a column, held within the margins; a lining rendition rules the motion."""
        target = max(self._position(max(1, parameter), horizontal=True), self._layout.left_margin)
        if target > self._layout.right_margin:
            target = self._layout.right_margin
            self._right_margin_flag = True
        self._rule(self._x, target)
        self._x = target
        if target < self._layout.right_margin:
            self._right_margin_flag = False

    def horizontal_relative(self, parameter: int) -> None:
        """HPR: forward some columns, stopping at the right margin; a lining rendition rules the motion."""
        if self._right_margin_flag:
            return
        target = self._x + self._distance(max(1, parameter), horizontal=True)
        if target > self._layout.right_margin:
            target = self._layout.right_margin
            self._right_margin_flag = True
        self._rule(self._x, target)
        self._x = target

    def _rule(self, start: int, end: int) -> None:
        state = self._state()
        if start == end or not state.settings.rendition.has_lining:
            return
        bounds = PrinterRect(min(start, end), self._y, max(start, end), self._y + self._layout.vertical_advance)
        self._append(PrinterRenditionSpan(bounds, state))

    def vertical_absolute(self, parameter: int) -> None:
        """VPA: down to a line, never back up the page; a line feed without forms."""
        if self._layout.no_forms:
            self._advance_line(home=False)
            return
        self._align_vertical_grid()
        target = self._position(max(1, parameter), horizontal=False)
        if target < self._y:
            return
        self._new_line()
        self._y = min(max(target, self._layout.top_margin), self._last_vertical_position())

    def vertical_relative(self, parameter: int) -> None:
        """VPR: down some lines, held above the bottom margin; at most 255 lines without forms."""
        self._align_vertical_grid()
        count = max(1, parameter)
        if self._layout.no_forms:
            count = min(count, 255)
        target = self._y + self._distance(count, horizontal=False)
        self._new_line()
        self._y = target if self._layout.no_forms else min(target, self._last_vertical_position())

    def set_horizontal_tabs(self, *columns: int) -> None:
        """DECHTS-style CSI u: add stops at these columns."""
        self._layout.horizontal_tabs.update(self._position(column, horizontal=True) for column in columns if column > 0)

    def set_vertical_tabs(self, *lines: int) -> None:
        """CSI v: add stops at these lines."""
        self._layout.vertical_tabs.update(self._position(line, horizontal=False) for line in lines if line > 0)

    def set_horizontal_tab_here(self) -> None:
        """HTS: a stop at the head's column."""
        self._layout.horizontal_tabs.add(self._x)

    def set_vertical_tab_here(self) -> None:
        """VTS: a stop at the head's line."""
        self._layout.vertical_tabs.add(self._y)

    def clear_horizontal_tabs(self) -> None:
        self._layout.horizontal_tabs.clear()

    def clear_vertical_tabs(self) -> None:
        self._layout.vertical_tabs.clear()

    def clear_tabs(self, *parameters: int) -> None:
        """TBC: 0 the stop at this column, 1 at this line, 2 or 3 every horizontal stop, 4 every vertical one."""
        for parameter in parameters:
            if parameter == 0:
                self._layout.horizontal_tabs.discard(self._x)
            elif parameter == 1:
                self._align_vertical_grid()
                self._layout.vertical_tabs.discard(self._y)
            elif parameter in (2, 3):
                self._layout.horizontal_tabs.clear()
            elif parameter == 4:
                self._layout.vertical_tabs.clear()

    # --- IBM ProPrinter layout --------------------------------------------- #

    def enter_ibm_layout(self) -> None:
        """Entering the IBM language: set the DEC layout aside whole and start from power-on."""
        self.flush()
        self._dec_layout = self._layout
        self._layout = _Layout.power_on(self._area, PrinterLanguage.IBM_PROPRINTER)
        self.reset_tabs()
        self._clamp_head()

    def leave_ibm_layout(self) -> None:
        """Leaving it: the DEC layout comes back; the IBM pitch does not, and the perforation skip stays."""
        self.flush()
        self._layout = replace(
            self._dec_layout,
            base_horizontal_advance=PRINT_UNITS_PER_INCH // 10,
            double_width=False,
            perforation_skip=self._layout.perforation_skip,
        )
        self._clamp_head()

    def _clamp_head(self) -> None:
        """Bring the print head inside the margins of a layout it was not set in."""
        layout = self._layout
        self._x = min(max(self._x, layout.left_margin), layout.right_margin)
        self._y = max(self._y, layout.top_margin)
        self._right_margin_flag = self._x >= layout.right_margin

    def set_character_pitch(self, tenths_cpi: int) -> None:
        """The IBM pitch in tenths of a character per inch: 100 pica, 120 elite, 171 condensed."""
        self._layout.base_horizontal_advance = round(PRINT_UNITS_PER_INCH * 10 / tenths_cpi)
        self._apply_horizontal_advance()

    def set_double_width(self, enabled: bool) -> None:
        if self._layout.double_width == enabled:
            return
        self._layout.double_width = enabled
        self._apply_horizontal_advance()

    def _apply_horizontal_advance(self) -> None:
        layout = self._layout
        layout.horizontal_advance = layout.base_horizontal_advance * (2 if layout.double_width else 1)
        if self._x > layout.right_margin:
            self._x = layout.right_margin
            self._right_margin_flag = True

    def set_line_spacing(self, units_216: int) -> None:
        """IBM line spacing in 216ths of an inch; the perforation skip is counted in lines, so it follows."""
        if units_216 > 0:
            self._layout.vertical_advance = units_216 * _IBM_LINE_UNIT
            self._layout.vertical_grid_pending = False
        self._apply_perforation_skip()

    def replace_horizontal_tabs(self, *columns: int) -> None:
        """IBM ESC D: these stops, and no others."""
        self._layout.horizontal_tabs.clear()
        self.set_horizontal_tabs(*columns)

    def replace_vertical_tabs(self, *lines: int) -> None:
        """IBM ESC B: these stops, and no others."""
        self._layout.vertical_tabs.clear()
        self.set_vertical_tabs(*lines)

    def reset_tabs(self) -> None:
        """IBM ESC R: a stop every eight columns at the current pitch, and no vertical stops."""
        layout = self._layout
        capacity = self._area.width // layout.horizontal_advance + 1
        layout.horizontal_tabs = {
            self._area.left + (column - 1) * layout.horizontal_advance for column in range(9, capacity + 1, 8)
        }
        layout.vertical_tabs.clear()

    def set_form_length_lines(self, lines: int) -> None:
        """IBM ESC C n: the form length in lines."""
        self._set_form_length(lines * self._layout.vertical_advance)
        self._apply_perforation_skip()

    def set_form_length_inches(self, inches: int) -> None:
        """IBM ESC C NUL n: the form length in inches; 0 leaves it alone."""
        if inches > 0:
            self._set_form_length(inches * PRINT_UNITS_PER_INCH)
        self._apply_perforation_skip()

    def set_top_of_form(self) -> None:
        """IBM ESC 4: the head's line becomes the top of the form, keeping the form length."""
        layout = self._layout
        form_length = max(layout.vertical_advance, layout.logical_page_bottom - layout.top_margin)
        layout.top_margin = min(max(self._y, self._area.top), self._area.bottom)
        layout.logical_page_bottom = min(layout.top_margin + form_length, self._area.bottom)
        self._apply_perforation_skip()

    def set_perforation_skip(self, lines: int) -> None:
        """IBM ESC N n skips n lines over the perforation; ESC O stops skipping."""
        self._layout.perforation_skip = lines
        self._apply_perforation_skip()

    def _apply_perforation_skip(self) -> None:
        layout = self._layout
        if layout.no_forms:
            return
        skipped = layout.perforation_skip * layout.vertical_advance
        layout.bottom_margin = max(layout.top_margin, layout.logical_page_bottom - skipped)

    # --- grid arithmetic -------------------------------------------------- #

    def _distance(self, parameter: int, *, horizontal: bool) -> int:
        """A parameter as a distance: decipoints in position unit mode, otherwise character cells or lines."""
        if self._state().settings.position_unit_mode:
            return parameter * _DECIPOINT
        return parameter * (self._layout.horizontal_advance if horizontal else self._layout.vertical_advance)

    def _position(self, parameter: int, *, horizontal: bool) -> int:
        origin = self._area.left if horizontal else self._area.top
        return origin + self._distance(max(1, parameter) - 1, horizontal=horizontal)

    def _align_vertical_grid(self) -> None:
        if not self._layout.vertical_grid_pending:
            return
        self._y = _grid_ceiling(self._y, self._area.top, self._layout.vertical_advance)
        self._layout.vertical_grid_pending = False

    def _last_vertical_position(self) -> int:
        layout = self._layout
        if layout.bottom_margin - layout.top_margin < layout.vertical_advance:
            return layout.top_margin
        return layout.bottom_margin - layout.vertical_advance


def _fit_proportionally(data: bytes, start: int, room: int, cell: int) -> tuple[int, int]:
    """Where the letters from start that fit in room end, and how wide they are, each in its own width."""
    width = 0
    for end in range(start, len(data)):
        letter = cell // 2 if data[end] in _THIN else cell
        if width + letter > room:
            return end, width
        width += letter
    return len(data), width


def _grid_ceiling(value: int, origin: int, increment: int) -> int:
    if value <= origin:
        return origin
    return origin + (value - origin + increment - 1) // increment * increment
