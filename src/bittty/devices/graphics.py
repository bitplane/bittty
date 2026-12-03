"""Graphics: sixel images, and the colour registers they are drawn in."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..image import Image, Placement
from ..operations import Operation, StringReceiver, param
from ..options import XTERM_EXTRAS
from ..sixel import Vt340SixelDecoder, XtermSixelDecoder, eight_bit, hls_to_rgb, rgb_to_hls
from .base import Device

if TYPE_CHECKING:
    from .board import Board


def _rows(pixels: int, cell: int) -> int:
    """How many cells the pixels reach, rounding up as C does: toward zero, so -5 of 13 is 0."""
    return int((pixels + cell - 1) / cell)


class GraphicsDevice(Device):
    """Draws sixel images onto the page on a model with sixel, by xterm 407's rules or the VT340's.

    xterm (graphics_sixel.c): with sixel scrolling (DECSDM reset, the VT340's default) an image
    starts at the cursor, each band that reaches the bottom margin scrolls the region up, and
    the cursor ends on the image's last row: on its column, or past the image's right under
    mode 8452. Under DECSDM it starts at the top left, nothing scrolls and the cursor stays.
    Each image starts from the power-on colour registers (mode 1070, set at power-on) or from
    the shared ones, which it leaves as it changed them. The VT340's rules are at
    `draw_vt340_sixel`.

    Both draw an image as its data arrives, scrolling as they go (the parser hooks the DCS
    and puts its data here as it comes), so an image has no size limit but its own. The page
    shows it band by band, placed again as each band is finished.

    xterm's XTSMGRAPHICS reports how many registers an image has and how big it can be, and
    sets the number of registers; an xterm without sixel answers that it cannot.
    """

    def __init__(self, board: Board) -> None:
        self.board = board
        self.spec = board.model.sixel
        self.handlers = {}
        if self.spec:
            self.registers = list(self.spec.palette)  # shared by every image while mode 1070 is reset
            self.register_count = self.spec.registers  # XTSMGRAPHICS sets it, and RIS leaves it
            vt340 = self.spec.rules == "vt340"
            self.handlers["SIXEL"] = self.draw_vt340_sixel if vt340 else self.draw_sixel
        self.colour_map = bool(self.spec) and self.spec.rules == "vt340"  # the registers are the text's colours
        if self.colour_map:
            self.handlers["DECRSTS_CTR"] = lambda op: self.restore_colour_table(op.args[0])
        if XTERM_EXTRAS in board.model.provides:
            self.handlers["XTSMGRAPHICS"] = self.graphics_attributes

    def reset(self, hard: bool = True) -> None:
        """RIS puts the colour registers back; the images went with the page."""
        if hard and self.spec:
            self.registers = list(self.spec.palette)

    def cell(self) -> tuple[int, int]:
        """The pixels a cell holds: the chrome's, or the model's when it has not said."""
        return self.board.caps.cell_px or self.spec.cell

    def draw_sixel(self, operation: Operation) -> StringReceiver:
        """xterm's image. One cancelled (CAN, or an ESC that is not ST) is never finished: it is
        dropped, the cursor stays, and what it scrolled and the registers it set stay so."""
        (params,) = operation.args
        board, blitter, modes = self.board, self.board.blitter, self.board.modes
        scrolling = not modes.sixel_display
        cell_width, cell_height = self.cell()
        top, left = (board.cursor.y, board.cursor.display_x) if scrolling else (0, 0)

        def newline(reach: int) -> None:
            """DECGNL: scroll while the band just finished reaches the bottom margin."""
            nonlocal top
            lines = 0
            while scrolling and top - lines + _rows(reach, cell_height) > blitter.scroll_bottom:
                lines += 1
            if lines:
                blitter.scroll(lines)
                top -= lines

        private = modes.private_color_registers
        decoder = XtermSixelDecoder(
            list(self.spec.palette) if private else self.registers,
            self.register_count,
            self.spec.max_size,
            transparent=param(params, 1, 0) == 1,
            newline=newline,
        )
        page, shown, band = blitter.current_page, None, 0

        def show() -> Image:
            """Put the image as it is now in place of the one shown."""
            nonlocal shown
            image = decoder.image()
            if shown is not None:
                page.remove([shown])
            shown = Placement(image, left, (cell_width, cell_height)) if image.width and image.height else None
            if shown is not None:
                page.place(top, shown)
            return image

        def put(data: str) -> None:
            nonlocal band
            decoder.feed(data)
            if decoder.row > band:
                band = decoder.row
                show()

        def unhook(cancelled: bool) -> None:
            if not private:
                self.registers = decoder.registers
            if cancelled:
                if shown is not None:
                    page.remove([shown])
                return
            image = show()
            if scrolling:
                self._place_cursor(top, left, image.width, image.height, cell_width, cell_height)

        return StringReceiver(put, unhook)

    def draw_vt340_sixel(self, operation: Operation) -> StringReceiver | None:
        """A VT340's image (see `Vt340SixelDecoder`), on its own 10 x 20 pixel cells.

        With sixel scrolling it starts at the cursor, which must be above the bottom margin,
        and goes no further right than the right margin. Each band that does not fit scrolls
        the margins up, cutting what goes past the top margin from the image, and the cursor
        ends in its column on the row the top of the last band is in. That is a row above the
        image's last when the last band crosses into a row: hackerb9 found these heights on a
        real VT340. Under DECSDM the image starts at the top left, nothing scrolls, and the
        cursor stays. The colour map is the screen's: an entry the image changes changes the
        images already drawn in it, and the text (see `palette.vt340_palette`). CAN, SUB or an ESC
        end the image as ST does (j4james, in Windows Terminal's state machine).
        """
        (params,) = operation.args
        board, blitter = self.board, self.board.blitter
        cell_width, cell_height = self.spec.cell
        scrolling = not board.modes.sixel_display
        if scrolling:
            top, left, first, last = board.cursor.y, board.cursor.display_x, blitter.scroll_top, blitter.scroll_bottom
            if top > last:
                return None
        else:
            top, left, first, last = 0, 0, 0, board.height - 1
        colours, page, shown = list(self.registers), blitter.current_page, None
        decoder = Vt340SixelDecoder(
            self.registers,
            ((blitter.right_margin + 1 - left) * cell_width, (last + 1 - top) * cell_height),
            cell_height,
            (last + 1 - first) * cell_height,
            scrolling=scrolling,
            macro=param(params, 0, 0),
            transparent=param(params, 1, 0) == 1,
        )

        scrolled, band = 0, 0

        def show() -> None:
            """Scroll as far as the image has, and put it as it is now in place of the one shown."""
            nonlocal top, scrolled, shown, colours
            if decoder.scrolls > scrolled:
                blitter.scroll(decoder.scrolls - scrolled)
                top -= decoder.scrolls - scrolled
                scrolled = decoder.scrolls
            image, at = decoder.image(), top
            if first > 0 and top < first:
                image, at = image.below((first - top) * cell_height), first
            if self.registers != colours:
                colours = list(self.registers)
                self._repaint()
            if shown is not None:
                page.remove([shown])
            shown = Placement(image, left, (cell_width, cell_height)) if image.width and image.height else None
            if shown is not None:
                page.place(at, shown)

        def put(data: str) -> None:
            nonlocal band
            decoder.feed(data)
            if decoder.y > band:
                band = decoder.y
                show()

        def unhook(cancelled: bool) -> None:
            decoder.finish()
            show()
            if scrolling:
                board.cursor.set_position(left, top + decoder.y // cell_height)

        return StringReceiver(put, unhook)

    def report_colour_table(self, space: int) -> None:
        """DECCTR: each register as Pc ; Pu ; Px ; Py ; Pz, split by /, in HLS (Pu 1: hue 0-360, blue at
        0, lightness and saturation in percent; asked with 0 or 1) or RGB (Pu 2: percents)."""
        if space not in (0, 1, 2):
            return
        system = 2 if space == 2 else 1
        groups = (
            ";".join(map(str, (number, system, *(colour if system == 2 else rgb_to_hls(*colour)))))
            for number, colour in enumerate(self.registers[: self.spec.registers])
        )
        self.board.reply(f"\x1bP2$s{'/'.join(groups)}\x1b\\")

    def restore_colour_table(self, data: str) -> None:
        """DECRSTS 2: set registers from a DECCTR. At the first group that is not one, the rest is
        ignored, and what came before it stays (VT340)."""
        registers = list(self.registers)
        for group in data.split("/"):
            values = [int(value) if value.isascii() and value.isdigit() else -1 for value in group.split(";")]
            if len(values) != 5:
                break
            number, system, x, y, z = values
            limits = {1: (360, 100, 100), 2: (100, 100, 100)}.get(system)
            if not 0 <= number < self.spec.registers or limits is None or min(x, y, z) < 0:
                break
            if x > limits[0] or y > limits[1] or z > limits[2]:
                break
            registers[number] = hls_to_rgb(x, y, z) if system == 1 else (x, y, z)
        if registers != self.registers:
            self.registers = registers
            self._repaint()

    def _repaint(self) -> None:
        """The VT340's colour map is the palette's first 16 entries, so the images on the pages
        and the text are drawn in it as it now is. An image scrolled into history has left the
        bitmap, and keeps the colours it had."""
        self.board.palette.set_entries(eight_bit(self.registers))

    def graphics_attributes(self, operation: Operation) -> None:
        """XTSMGRAPHICS: CSI ? item ; action ; value S, answered CSI ? item ; status ; values S.

        xterm answers only three parameters, and echoes a missing item as 16 bits of -1.
        """
        (params,) = operation.args
        if len(params) != 3:
            return
        item, action, value = params
        status, values = self._graphics_attribute(item, action, value)
        answer = (65535 if item is None else item, status, *values)
        self.board.reply(f"\x1b[?{';'.join(map(str, answer))}S")

    def _graphics_attribute(self, item: int | None, action: int | None, value: int | None) -> tuple[int, tuple]:
        """The status (0 done, 1 no such item, 2 no such action, 3 failed) and what it reports."""
        if item == 1:  # the colour registers: read, reset, set, read the most
            actions = {
                1: self._register_count,
                2: self._reset_registers,
                3: lambda: self._set_registers(value),
                4: lambda: (self.spec.registers,),
            }
        elif item == 2:  # the geometry: read, the largest; neither can be reset or set
            actions = {1: self._geometry, 2: None, 3: None, 4: lambda: self.spec.max_size}
        else:
            return 1, ()  # xterm 407 as built here has no ReGIS, item 3
        if action not in actions:
            return 2, ()
        values = actions[action]() if actions[action] and self.spec else None
        return (0, values) if values else (3, ())

    def _register_count(self) -> tuple[int]:
        return (self.register_count,)

    def _reset_registers(self) -> tuple[int]:
        self.register_count = self.spec.registers
        return self._register_count()

    def _set_registers(self, count: int | None) -> tuple[int] | None:
        if count is None or not 1 < count <= self.spec.registers:
            return None
        self.register_count = count
        return self._register_count()

    def _geometry(self) -> tuple[int, int]:
        """The screen in pixels, as far as the largest image."""
        (cell_width, cell_height), (most_wide, most_high) = self.cell(), self.spec.max_size
        return min(self.board.width * cell_width, most_wide), min(self.board.height * cell_height, most_high)

    def _place_cursor(self, top: int, left: int, width: int, height: int, cell_width: int, cell_height: int) -> None:
        """finished_parsing: the cursor to the image's last row, scrolling to keep it in the region."""
        board, blitter = self.board, self.board.blitter
        row = top - 1 + _rows(height, cell_height)
        column = left + _rows(width, cell_width) if board.modes.sixel_scrolls_right else left
        if column > blitter.right_margin:
            column, row = blitter.left_margin, row + 1
        while row > blitter.scroll_bottom:
            blitter.scroll(1)
            row -= 1
        if row >= 0:
            board.cursor.set_position(min(column, blitter.right_margin), row)
