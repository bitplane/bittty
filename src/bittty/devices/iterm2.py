"""iTerm2's inline images: OSC 1337 ; File = arguments : base64 file contents.

A file comes whole in one command, or, since iTerm2 3.5, in parts (MultipartFile = arguments,
FilePart = base64 ..., FileEnd), each within what tmux passes on. The parser hands the command's
text over as it arrives (see `StringReceiver`), so a file has no size limit but the model's.
With inline=1 an image is shown; without, the file goes to the chrome to download (FileReceived).

iTerm2 writes an image into the grid as cells (VT100InlineImageHelper.m), so it is in the text's
plane: its rows are reached by linefeeds, which scroll at the bottom margin, it keeps the column it
started in, and the cursor ends after it on its last row. Not yet done: images other than PNG
(iTerm2 shows whatever macOS can read), and a file of text, which iTerm2 writes as text.
"""

from __future__ import annotations

import base64
import binascii
import math
from typing import TYPE_CHECKING

from ..image import Image, Placement
from ..operations import Operation, StringReceiver
from ..png import decode_png
from ..present import FileReceived
from .base import Device

if TYPE_CHECKING:
    from .board import Board

_HEAD = 4096  # the most of a command read before its file starts: its name and arguments
_TALLEST = 255  # rows: iTerm2 keeps an image's row in a cell in 8 bits


class _File:
    """A file arriving: its arguments, and its contents as base64 is decoded, up to a limit."""

    def __init__(self, arguments: str, limit: int) -> None:
        self.arguments = dict(pair.partition("=")[::2] for pair in arguments.split(";") if pair)
        self.limit = limit
        self.data = bytearray()
        self.pending = ""  # base64 short of a whole group of four
        self.broken = False

    def put(self, text: str) -> None:
        if self.broken:
            return
        text = self.pending + "".join(text.split())
        whole = len(text) - len(text) % 4
        self.pending = text[whole:]
        try:
            self.data += binascii.a2b_base64(text[:whole])
        except binascii.Error:
            self.broken = True
        if len(self.data) > self.limit:
            self.broken, self.data = True, bytearray()

    def contents(self) -> bytes | None:
        """The file, or None if it was not base64 or was too big."""
        if self.pending:
            self.put("=" * (-len(self.pending) % 4))
        return None if self.broken else bytes(self.data)


class Iterm2Device(Device):
    """OSC 1337 on a model with iTerm2's inline images (`Model.iterm2_images`)."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.spec = board.model.iterm2_images
        self.handlers = {"ITERM2": self.hook} if self.spec else {}
        self.multipart: _File | None = None  # a file arriving in parts

    def reset(self, hard: bool = True) -> None:
        if hard:
            self.multipart = None

    def cell(self) -> tuple[int, int]:
        """The pixels a cell holds: the chrome's, or the model's when it has not said."""
        return self.board.caps.cell_px or self.spec.cell

    def hook(self, operation: Operation) -> StringReceiver:
        """Read the command's name, then hand the rest to what that command does with it."""
        head: list[str] = []
        target: StringReceiver | None = None

        def put(text: str) -> None:
            nonlocal target
            if target is not None:
                target.put(text)
                return
            head.append(text)
            command, colon, rest = "".join(head).partition(":")
            if command.startswith("File=") and colon:
                target = self._file(command[5:])
                target.put(rest)
            elif command.startswith("FilePart=") and self.multipart is not None:
                target = StringReceiver(self.multipart.put, lambda cancelled: None)
                target.put("".join(head)[9:])
            elif sum(map(len, head)) > _HEAD:
                target = StringReceiver(lambda text: None, lambda cancelled: None)  # nothing of ours

        def unhook(cancelled: bool) -> None:
            if target is not None:
                target.unhook(cancelled)
                return
            command = "".join(head)
            if cancelled:
                return
            if command.startswith("MultipartFile="):
                self.multipart = _File(command[14:], self.spec.max_file)
            elif command.startswith("FilePart=") and self.multipart is not None:
                self.multipart.put(command[9:])
            elif command == "FileEnd" and self.multipart is not None:
                received, self.multipart = self.multipart, None
                self._receive(received)

        return StringReceiver(put, unhook)

    def _file(self, arguments: str) -> StringReceiver:
        received = _File(arguments, self.spec.max_file)
        return StringReceiver(received.put, lambda cancelled: cancelled or self._receive(received))

    def _receive(self, received: _File) -> None:
        """A whole file: shown inline, or handed to the chrome."""
        data = received.contents()
        if data is None:
            return
        arguments = received.arguments
        if arguments.get("inline") != "1":
            try:
                name = base64.b64decode(arguments.get("name", ""), validate=True).decode("utf-8", "replace")
            except binascii.Error:
                name = ""
            self.board.present(FileReceived(name or "Unnamed file", data))
            return
        try:
            image = Image(*decode_png(data))
        except ValueError:
            return
        self._show(image, arguments)

    def _show(self, image: Image, arguments: dict[str, str]) -> None:
        """Lay the image out as iTerm2 does, and write it at the cursor."""
        board, blitter, cursor = self.board, self.board.blitter, self.board.cursor
        cell_width, cell_height = self.cell()
        aspect = image.width / image.height
        width_units, width = _dimension(arguments.get("width", "auto"))
        height_units, height = _dimension(arguments.get("height", "auto"))

        def cells(units: str, value: float, own: int, cell: int, screen: int) -> tuple[int, float]:
            """Cells and pixels for a width or height given in units."""
            if units == "px":
                return math.ceil(value / cell), value
            if units == "%":
                fraction = max(min(100.0, value), 0.0) / 100
                return math.ceil(screen * fraction), screen * cell * fraction
            if units == "cells":
                return int(value), value * cell
            return math.ceil(own / cell), own

        columns, width_px = cells(width_units, width, image.width, cell_width, board.width)
        if height_units == "auto" and width_units != "auto":
            height_px = width_px / aspect
            rows = math.ceil(height_px / cell_height)
        else:
            rows, height_px = cells(height_units, height, image.height, cell_height, board.height)
        if width_units == "auto" and height_units != "auto":
            width_px = height_px * aspect
            columns = round(width_px / cell_width)
        columns, rows = max(1, columns), max(1, rows)
        room = board.width - cursor.x
        if columns > room:  # shrunk to the columns left on the line
            rows = max(1, int(rows * room / columns))
            columns = max(1, room)
            width_px, height_px = columns * cell_width, rows * cell_height
        if rows > _TALLEST:
            columns = max(1, int(columns * _TALLEST / rows))
            rows = _TALLEST
            width_px, height_px = columns * cell_width, rows * cell_height
        if arguments.get("preserveAspectRatio", "1") != "0":  # fitted to the box, from its top left
            width_px, height_px = (
                (width_px, width_px / aspect) if aspect > width_px / height_px else (height_px * aspect, height_px)
            )

        column, top, row = cursor.x, cursor.y, cursor.y
        for _ in range(rows - 1):  # each row after the first is a linefeed's, in the image's column
            if row == blitter.scroll_bottom:
                blitter.scroll(1)
                top -= 1
            elif row < blitter.rows - 1:
                row += 1
        size = (max(1, round(width_px)), max(1, round(height_px)))
        blitter.current_page.place(top, Placement(image, column, (cell_width, cell_height), size=size))
        if column + columns >= board.width:  # at the right edge, waiting to wrap
            cursor.set_position(board.width - 1, row)
            cursor.arm_pending_wrap()
        else:
            cursor.set_position(column + columns, row)


def _dimension(text: str) -> tuple[str, float]:
    """A width or height: N cells, Npx, N%, or auto (anything else)."""
    for suffix, units in (("px", "px"), ("%", "%"), ("", "cells")):
        number = text[: len(text) - len(suffix)] if text.endswith(suffix) else None
        if number:
            try:
                return units, float(number)
            except ValueError:
                return "auto", 0.0
    return "auto", 0.0
