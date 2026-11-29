"""Graphics: sixel images, and the colour registers they are drawn in."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..image import Placement
from ..operations import Operation, param
from ..sixel import SixelDecoder
from .base import Device

if TYPE_CHECKING:
    from .board import Board


def _rows(pixels: int, cell: int) -> int:
    """How many cells the pixels reach, rounding up as C does: toward zero, so -5 of 13 is 0."""
    return int((pixels + cell - 1) / cell)


class GraphicsDevice(Device):
    """Draws sixel images onto the page, as xterm 407 does (graphics_sixel.c), on a model with sixel.

    With sixel scrolling (DECSDM reset, the VT340's default) an image starts at the cursor,
    each band that reaches the bottom margin scrolls the region up, and the cursor ends on
    the image's last row: on its column, or past the image's right under mode 8452. Under
    DECSDM it starts at the top left, nothing scrolls and the cursor stays. Each image starts
    from the power-on colour registers (mode 1070, set at power-on) or from the shared ones,
    which it leaves as it changed them.
    """

    def __init__(self, board: Board) -> None:
        self.board = board
        self.spec = board.model.sixel
        self.handlers = {}
        if self.spec:
            self.registers = list(self.spec.palette)  # shared by every image while mode 1070 is reset
            self.handlers["SIXEL"] = self.draw_sixel

    def reset(self, hard: bool = True) -> None:
        """RIS puts the colour registers back; the images went with the page."""
        if hard and self.spec:
            self.registers = list(self.spec.palette)

    def cell(self) -> tuple[int, int]:
        """The pixels a cell holds: the chrome's, or the model's when it has not said."""
        return self.board.caps.cell_px or self.spec.cell

    def draw_sixel(self, operation: Operation) -> None:
        params, data = operation.args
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
        decoder = SixelDecoder(
            list(self.spec.palette) if private else self.registers,
            self.spec.registers,
            self.spec.max_size,
            transparent=param(params, 1, 0) == 1,
            newline=newline,
        )
        decoder.feed(data)
        if not private:
            self.registers = decoder.registers
        image = decoder.image()
        if image.width and image.height:
            blitter.current_page.place(top, Placement(image, left, (cell_width, cell_height)))
        if scrolling:
            self._place_cursor(top, left, image.width, image.height, cell_width, cell_height)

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
