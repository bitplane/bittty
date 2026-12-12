"""The kitty graphics protocol's commands and pixel data (kitty's docs/graphics-protocol.rst).

A command is APC G, control data and a payload: ``a=T,f=24,s=10,v=20;<base64 pixels>``. The
control data is comma-separated ``key=value`` pairs, each key one letter, each value a number
or, for a few keys, one character. What the board does with a command, the images it keeps and
where it places them, is `devices.kitty_graphics`; this module reads the commands, turns their
payloads into `Image`s, lays animation frames over each other, and reads the Unicode
placeholders that show images as text.

A placeholder is U+10EEEE in a cell, its foreground colour the image's id (an index of the 256
colours, or 24 bits of RGB), its underline colour a placement's id, and up to three combining
marks after it the row and column of the image's cells it shows and the id's top eight bits,
each mark a number by its place in kitty's rowcolumn-diacritics.txt. Marks left out follow
from the cell to the left, so a row can be the placeholder and a row mark, then placeholders.
"""

from __future__ import annotations

import base64
import binascii
import zlib
from collections.abc import Sequence
from typing import NamedTuple

from .image import Image
from ..colour.palette import RGB
from .png import MAX_SIDE, decode_png
from ..style import Color, Style

CHARACTER_KEYS = frozenset("atode")  # the keys whose values are one character, not a number
SIGNED_KEYS = frozenset("zHV")  # the keys whose numbers may be negative
_FORMATS = frozenset((8, 16, 24, 32))  # a pixel's bits: an index, with alpha, RGB, RGBA
FILE_ERROR = ("EBADF", "Failed to read image file")  # one answer for every file, so none tells of another
MAX_DATA = 400_000_000  # kitty's MAX_DATA_SZ: the most a PNG's data may come to
PNG_INFLATED = 102_400  # what kitty inflates a PNG to when S does not say


class GraphicsError(Exception):
    """A command that failed: kitty's error code (an errno name) and a message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}:{message}")


PLACEHOLDER = "\U0010eeee"

# kitty's rowcolumn-diacritics.txt, as ranges of code points: the nth is the number n.
_DIACRITIC_RANGES = (
    (0x305, 0x305), (0x30D, 0x30E), (0x310, 0x310), (0x312, 0x312), (0x33D, 0x33F), (0x346, 0x346),
    (0x34A, 0x34C), (0x350, 0x352), (0x357, 0x357), (0x35B, 0x35B), (0x363, 0x36F), (0x483, 0x487),
    (0x592, 0x595), (0x597, 0x599), (0x59C, 0x5A1), (0x5A8, 0x5A9), (0x5AB, 0x5AC), (0x5AF, 0x5AF),
    (0x5C4, 0x5C4), (0x610, 0x617), (0x657, 0x65B), (0x65D, 0x65E), (0x6D6, 0x6DC), (0x6DF, 0x6E2),
    (0x6E4, 0x6E4), (0x6E7, 0x6E8), (0x6EB, 0x6EC), (0x730, 0x730), (0x732, 0x733), (0x735, 0x736),
    (0x73A, 0x73A), (0x73D, 0x73D), (0x73F, 0x741), (0x743, 0x743), (0x745, 0x745), (0x747, 0x747),
    (0x749, 0x74A), (0x7EB, 0x7F1), (0x7F3, 0x7F3), (0x816, 0x819), (0x81B, 0x823), (0x825, 0x827),
    (0x829, 0x82D), (0x951, 0x951), (0x953, 0x954), (0xF82, 0xF83), (0xF86, 0xF87), (0x135D, 0x135F),
    (0x17DD, 0x17DD), (0x193A, 0x193A), (0x1A17, 0x1A17), (0x1A75, 0x1A7C), (0x1B6B, 0x1B6B),
    (0x1B6D, 0x1B73), (0x1CD0, 0x1CD2), (0x1CDA, 0x1CDB), (0x1CE0, 0x1CE0), (0x1DC0, 0x1DC1),
    (0x1DC3, 0x1DC9), (0x1DCB, 0x1DCC), (0x1DD1, 0x1DE6), (0x1DFE, 0x1DFE), (0x20D0, 0x20D1),
    (0x20D4, 0x20D7), (0x20DB, 0x20DC), (0x20E1, 0x20E1), (0x20E7, 0x20E7), (0x20E9, 0x20E9),
    (0x20F0, 0x20F0), (0x2CEF, 0x2CF1), (0x2DE0, 0x2DFF), (0xA66F, 0xA66F), (0xA67C, 0xA67D),
    (0xA6F0, 0xA6F1), (0xA8E0, 0xA8F1), (0xAAB0, 0xAAB0), (0xAAB2, 0xAAB3), (0xAAB7, 0xAAB8),
    (0xAABE, 0xAABF), (0xAAC1, 0xAAC1), (0xFE20, 0xFE26), (0x10A0F, 0x10A0F), (0x10A38, 0x10A38),
    (0x1D185, 0x1D189), (0x1D1AA, 0x1D1AD), (0x1D242, 0x1D244),
)  # fmt: skip
DIACRITICS = "".join(chr(code) for first, last in _DIACRITIC_RANGES for code in range(first, last + 1))
_NUMBERS = {mark: number for number, mark in enumerate(DIACRITICS, 1)}  # 1-based, as kitty's: 0 is none


class Run(NamedTuple):
    """Placeholders side by side in a row: `length` cells from column `x`, showing the cells of
    image `image`'s box from row `row` and column `column` on, by its virtual placement
    `placement` (0 for any of them)."""

    x: int
    length: int
    image: int
    placement: int
    row: int
    column: int


def _colour_id(colour: Color | None) -> int:
    """A colour as kitty reads an id from it: an index, or 24 bits of RGB; the default is 0."""
    if colour is None or colour.mode == "default":
        return 0
    if colour.mode == "indexed":
        return colour.value
    red, green, blue = colour.value
    return red << 16 | green << 8 | blue


def placeholder_runs(cells: Sequence[tuple[Style, str]]) -> list[Run]:
    """The runs of placeholders in a row of cells (kitty's render_line_graphics): a cell carries on
    its left neighbour's run when the ids are the same and the marks it has agree, and takes
    those it lacks from it."""
    runs: list[Run] = []
    length = low = placement = high = row = column = 0
    for x, (style, char) in enumerate([*cells, (None, "")]):  # a blank at the end ends the last run
        if char[:1] != PLACEHOLDER:
            if length:
                runs.append(Run(x - length, length, low | (high - 1) << 24, placement, row - 1, column - length))
            length = 0
            continue
        ids = _colour_id(style.fg), _colour_id(style.underline_color)
        marks = [_NUMBERS.get(mark, 0) for mark in char[1:4]] + [0, 0, 0]
        new_row, new_column, new_high = marks[:3]
        if (
            length
            and ids == (low, placement)
            and new_row in (0, row)
            and new_column in (0, column + 1)
            and new_high in (0, high)
        ):
            length, column = length + 1, column + 1
            continue
        if length:
            runs.append(Run(x - length, length, low | (high - 1) << 24, placement, row - 1, column - length))
        length, (low, placement) = 1, ids
        row, column, high = new_row or 1, new_column or 1, new_high or 1
    return runs


def fit(image_size: tuple[int, int], box: tuple[int, int]) -> tuple[float, float, float]:
    """How kitty fits an image into a box of pixels, keeping its shape: the scale, and the left
    and top of the image in the box, centred across whichever way it does not fill."""
    (width, height), (box_width, box_height) = image_size, box
    if width * box_height > height * box_width:
        scale = box_width / width
        return scale, 0.0, (box_height - height * scale) / 2
    scale = box_height / height
    return scale, (box_width - width * scale) / 2, 0.0


def compose(
    under: bytearray, width: int, over: bytes, over_width: int, at: tuple[int, int], size: tuple[int, int], blend: bool
) -> None:
    """Lay `size` pixels of RGBA `over` (rows `over_width` wide, from its top left) onto RGBA `under`
    (rows `width` wide) at `at`, replacing them, or alpha blended as kitty's blend_over_straight
    does. The rectangle is cut to `under`."""
    (x, y), (columns, rows) = at, size
    columns = min(columns, width - x)
    if columns <= 0:
        return
    height = len(under) // (4 * width)
    for row in range(min(rows, height - y)):
        source = over[row * over_width * 4 : (row * over_width + columns) * 4]
        start = ((y + row) * width + x) * 4
        alphas = source[3::4]
        if not blend or alphas == b"\xff" * columns:
            under[start : start + columns * 4] = source
            continue
        if not any(alphas):
            continue
        for i in range(columns):
            alpha = alphas[i]
            if not alpha:
                continue
            j = start + i * 4
            if alpha == 255:
                under[j : j + 4] = source[i * 4 : i * 4 + 4]
                continue
            below, rest = under[j + 3], 255 - alpha
            denominator = alpha * 255 + below * rest
            for channel in range(3):
                numerator = source[i * 4 + channel] * alpha * 255 + under[j + channel] * below * rest
                under[j + channel] = round(numerator / denominator)
            under[j + 3] = (denominator + 128 + ((denominator + 128) >> 8)) >> 8


class KittyRef(NamedTuple):
    """What kitty calls a placement: its image's id, and its own id among that image's (0 for none)."""

    image: int
    placement: int


def parse_controls(text: str) -> dict[str, int | str] | None:
    """The control data's keys and values, or None if it is malformed."""
    controls: dict[str, int | str] = {}
    for pair in text.split(","):
        if not pair:
            continue  # leading and trailing commas are left undefined; kitty ignores them
        key, equals, value = pair.partition("=")
        if len(key) != 1 or not equals or not value:
            return None
        if key in CHARACTER_KEYS:
            if len(value) != 1:
                return None
            controls[key] = value
            continue
        digits = value[1:] if value[0] == "-" and key in SIGNED_KEYS else value
        if not digits.isdigit() or not digits.isascii():
            return None
        controls[key] = int(value)
    return controls


def room(controls: dict[str, int | str]) -> int:
    """How much data a transmission may carry (kitty's load_image_data): a PNG's grows to
    MAX_DATA; pixels have room for their size and 10 bytes more, or 1024 compressed. A header
    kitty refuses before any data arrives (handle_add_command, initialize_load_data) is a
    GraphicsError."""
    width, height, form = controls.get("s", 0), controls.get("v", 0), controls.get("f", 32)
    if width > MAX_SIDE or height > MAX_SIDE:
        raise GraphicsError("EINVAL", f"Image too large, width or height greater than {MAX_SIDE}")
    if form == 100:
        if controls.get("S", 0) > MAX_DATA:
            raise GraphicsError("EINVAL", "PNG data size too large")
        return MAX_DATA
    if form not in _FORMATS:
        raise GraphicsError("EINVAL", f"Unknown image format: {form}")
    if not width or not height:
        raise GraphicsError("EINVAL", "Zero width/height not allowed")
    return width * height * form // 8 + (1024 if "o" in controls else 10)


def decoded_size(payload: str) -> int:
    """How many bytes a base64 payload holds."""
    return len(payload.rstrip("=")) * 3 // 4


def load(controls: dict[str, int | str], payload: str, table: Sequence[RGB]) -> Image:
    """The image a transmission's control data and base64 payload describe, or a GraphicsError.
    Indexed colour (f=8, f=16) is painted from `table`, the palette's (`PaletteDevice.table`)."""
    medium = controls.get("t", "d")
    if medium in ("f", "t", "s"):
        raise GraphicsError(*FILE_ERROR)  # a file or shared memory: the board has no filesystem
    if medium != "d":
        raise GraphicsError("EINVAL", f"Unknown transmission type: {medium}")
    most = room(controls)
    try:
        data = base64.b64decode(payload + "=" * (-len(payload) % 4))
    except binascii.Error as error:
        raise GraphicsError("EINVAL", f"Invalid base64 payload: {error}") from None
    if len(data) > most:
        raise GraphicsError("EFBIG", "Too much data")
    form = controls.get("f", 32)
    width, height = controls.get("s", 0), controls.get("v", 0)
    size = (controls.get("S") or PNG_INFLATED) if form == 100 else width * height * form // 8
    compression = controls.get("o")
    if compression == "z":
        data = _inflate(data, size)
    elif compression is not None:
        raise GraphicsError("EINVAL", f"Unknown image compression: {compression}")
    if form == 100:
        try:
            return Image(*decode_png(data))
        except ValueError as error:
            raise GraphicsError("EBADPNG", str(error)) from None
    if len(data) < size:
        raise GraphicsError("ENODATA", f"Insufficient image data: {len(data)} < {size}")
    data = data[:size]
    if form == 8:
        return Image.painted(width, height, data, table)
    if form == 16:
        return Image.painted(width, height, data[0::2], table, data[1::2])
    return Image(width, height, data if form == 32 else _opaque(data, width * height))


def _inflate(data: bytes, size: int) -> bytes:
    """Inflate into exactly `size` bytes, as kitty's inflate_zlib does: no more is read out."""
    inflater = zlib.decompressobj()
    try:
        data = inflater.decompress(data, size)
    except zlib.error as error:
        raise GraphicsError("EINVAL", f"Failed to inflate image data with error: {error}") from None
    if not inflater.eof:  # more than fits, or cut short
        raise GraphicsError("EINVAL", "Failed to inflate image data with error: Z_BUF_ERROR")
    if len(data) != size:
        raise GraphicsError("EINVAL", "Image data size post inflation does not match expected size")
    return data


def _opaque(rgb: bytes, pixels: int) -> bytes:
    """RGB with an opaque alpha after each pixel."""
    rgba = bytearray(b"\xff") * (pixels * 4)
    for channel in range(3):
        rgba[channel::4] = rgb[channel::3]
    return bytes(rgba)


# What a feature query reports: for each action, the keys it acts on and the values it takes
# (None for any). Keys with default values, and a, i, I, m and q, are never reported.
_ANY = None
_TRANSMISSION = {"f": {8, 16, 24, 32, 100}, "t": {"d"}, "o": {"z"}, "s": _ANY, "v": _ANY}
_DISPLAY = dict.fromkeys(("p", "x", "y", "w", "h", "X", "Y", "c", "r", "z", "P", "Q", "H", "V"), _ANY) | {
    "C": {1},
    "U": {1},
}
_DELETION = {"d": set("aAiInNcCpPqQrRxXyYzZfF"), "x": _ANY, "y": _ANY, "z": _ANY, "p": _ANY}
_FRAME = (
    _TRANSMISSION
    | {"f": {24, 32, 100}}
    | dict.fromkeys(("x", "y", "c", "r", "z", "Y"), _ANY)
    | {"X": {1}}
)  # fmt: skip
_CONTROL = {"s": {1, 2, 3}} | dict.fromkeys(("v", "r", "c", "z"), _ANY)
_COMPOSITION = dict.fromkeys(("r", "c", "x", "y", "w", "h", "X", "Y"), _ANY) | {"C": {1}}
SUPPORTED = {
    "t": _TRANSMISSION,
    "q": _TRANSMISSION,
    "T": _TRANSMISSION | _DISPLAY,
    "p": _DISPLAY,
    "d": _DELETION,
    "f": _FRAME,
    "a": _CONTROL,
    "c": _COMPOSITION,
}
_DEFAULTS = {"f": 32, "t": "d"}
_UNREPORTED = frozenset("aiImqe")


def supported(query: dict[str, int | str]) -> list[str]:
    """A feature query's answer: e and every key it asked of that action that is supported, as key=value."""
    keys = SUPPORTED.get(query["e"])
    if keys is None:
        return []
    answer = [f"e={query['e']}"]
    for key, value in query.items():
        if key in _UNREPORTED or value == _DEFAULTS.get(key, 0) or key not in keys:
            continue
        if keys[key] is _ANY or value in keys[key]:
            answer.append(f"{key}={value}")
    return answer
