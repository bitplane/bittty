"""iTerm2's inline images: OSC 1337 ; File = arguments : base64 file contents. And some of its
other OSC 1337 commands (VT100Terminal.m's executeXtermSetKvp): SetMark, a bookmark
(`bittty.marks`); CurrentDir=, the working directory; SetUserVar=name=base64, a variable for the
chrome; ClearScrollback; RequestAttention= and StealFocus, asked of the window; ReportCellSize; and
CursorShape=, a block (0), bar (1) or underline (2).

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

from ..base64_stream import Base64Stream
from ..image import Image, Placement
from ..marks import Mark
from ..operations import Operation, StringReceiver
from ..parser.osc import path_uri
from ..png import decode_png
from ..present import FileReceived, UserVarChanged, WindowRequest
from .base import Device

if TYPE_CHECKING:
    from .board import Board

_HEAD = 4096  # the most of a command read before its file starts: its name and arguments
_ATTENTION = {"once": "urgent-once", "flash": "flash", "fireworks": "fireworks"}


def _true(value: str) -> bool:
    """Cocoa's boolValue: after spaces, a sign and zeros, Y, T or a digit 1-9 is true."""
    rest = value.lstrip(" \t\n").lstrip("+-").lstrip("0")
    return rest[:1] in tuple("YyTt123456789") and rest != ""


_TALLEST = 255  # rows: iTerm2 keeps an image's row in a cell in 8 bits


class _File:
    """A file arriving: its arguments, and its contents as the base64 is decoded, up to a limit."""

    def __init__(self, arguments: str, limit: int) -> None:
        self.arguments = dict(pair.partition("=")[::2] for pair in arguments.split(";") if pair)
        self.stream = Base64Stream(limit)
        self.put = self.stream.put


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
            else:
                self._command(*command.partition("=")[::2])

        return StringReceiver(put, unhook)

    def _command(self, key: str, value: str) -> None:
        """One of the commands that are a key, and a value after the first =."""
        board = self.board
        if key == "SetMark":
            board.handle_operation(Operation("MARK", (Mark("bookmark"), False)))
        elif key == "CurrentDir" and (uri := path_uri(value)) is not None:
            board.handle_operation(Operation("OSC_CWD", (uri,)))
        elif key == "SetUserVar":
            name, _, encoded = value.partition("=")
            try:
                board.present(UserVarChanged(name, base64.b64decode(encoded, validate=True).decode("utf-8", "replace")))
            except binascii.Error:
                pass
        elif key == "ClearScrollback":
            board.blitter.clear_keeping_prompt()
        elif key == "RequestAttention":
            kind = _ATTENTION.get(value, "urgent" if _true(value) else "not-urgent")
            board.present(WindowRequest(kind))
        elif key == "StealFocus":
            board.present(WindowRequest("focus"))
        elif key == "ReportCellSize":
            width, height = self.cell()
            board.reply(f"\x1b]1337;ReportCellSize={height};{width};1\x1b\\")  # in points, at a scale of 1
        elif key == "CursorShape":
            shape = int(value) if value.isascii() and value.isdigit() else 0  # iTerm2: anything else is 0
            if shape < 3:
                board.cursor.shape = ("block", "bar", "underline")[shape]

    def _file(self, arguments: str) -> StringReceiver:
        received = _File(arguments, self.spec.max_file)
        return StringReceiver(received.put, lambda cancelled: cancelled or self._receive(received))

    def _receive(self, received: _File) -> None:
        """A whole file: shown inline, or handed to the chrome."""
        data = received.stream.contents()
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
