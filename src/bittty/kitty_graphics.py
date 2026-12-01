"""The kitty graphics protocol's commands and pixel data (kitty's docs/graphics-protocol.rst).

A command is APC G, control data and a payload: ``a=T,f=24,s=10,v=20;<base64 pixels>``. The
control data is comma-separated ``key=value`` pairs, each key one letter, each value a number
or, for a few keys, one character. What the board does with a command, the images it keeps and
where it places them, is `devices.kitty_graphics`; this module reads the commands and turns
their payloads into `Image`s.
"""

from __future__ import annotations

import base64
import binascii
import zlib
from collections.abc import Sequence
from typing import NamedTuple

from .image import Image
from .palette import RGB
from .png import decode_png

CHARACTER_KEYS = frozenset("atode")  # the keys whose values are one character, not a number
SIGNED_KEYS = frozenset("zHV")  # the keys whose numbers may be negative
_BITS = {8: 8, 16: 16, 24: 24, 32: 32}  # a pixel's bits in each format: an index, with alpha, RGB, RGBA
LARGEST = 10000  # pixels a side: kitty's MAX_IMAGE_DIMENSION
FILE_ERROR = ("EBADF", "Failed to read image file")  # one answer for every file, so none tells of another


class GraphicsError(Exception):
    """A command that failed: kitty's error code (an errno name) and a message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}:{message}")
        self.code, self.message = code, message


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


def load(controls: dict[str, int | str], payload: str, table: Sequence[RGB]) -> Image:
    """The image a transmission's control data and base64 payload describe, or a GraphicsError.
    Indexed colour (f=8, f=16) is painted from `table`, the palette's (`PaletteDevice.table`)."""
    medium = controls.get("t", "d")
    if medium in ("f", "t", "s"):
        raise GraphicsError(*FILE_ERROR)  # a file or shared memory: the board has no filesystem
    if medium != "d":
        raise GraphicsError("EINVAL", f"Unknown transmission type: {medium}")
    try:
        data = base64.b64decode(payload + "=" * (-len(payload) % 4))
    except binascii.Error as error:
        raise GraphicsError("EINVAL", f"Invalid base64 payload: {error}") from None
    compression = controls.get("o")
    if compression == "z":
        try:
            data = zlib.decompress(data)
        except zlib.error as error:
            raise GraphicsError("EINVAL", f"Failed to inflate image data with error: {error}") from None
    elif compression is not None:
        raise GraphicsError("EINVAL", f"Unknown image compression: {compression}")
    form = controls.get("f", 32)
    if form == 100:
        try:
            return Image(*decode_png(data))
        except ValueError as error:
            raise GraphicsError("EBADPNG", str(error)) from None
    if form not in _BITS:
        raise GraphicsError("EINVAL", f"Unknown image format: {form}")
    width, height = controls.get("s", 0), controls.get("v", 0)
    if not width or not height:
        raise GraphicsError("EINVAL", "Zero width/height not allowed")
    if width > LARGEST or height > LARGEST:
        raise GraphicsError("EINVAL", f"Image too large, width or height greater than {LARGEST}")
    size = width * height * _BITS[form] // 8
    if len(data) < size:
        raise GraphicsError("ENODATA", f"Insufficient image data: {len(data)} < {size}")
    data = data[:size]
    if form == 8:
        return Image.painted(width, height, data, table)
    if form == 16:
        return Image.painted(width, height, data[0::2], table, data[1::2])
    return Image(width, height, data if form == 32 else _opaque(data, width * height))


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
_DISPLAY = dict.fromkeys(("p", "x", "y", "w", "h", "X", "Y", "c", "r", "z"), _ANY) | {"C": {1}}
_DELETION = {"d": set("aAiInNcCpPqQrRxXyYzZ"), "x": _ANY, "y": _ANY, "z": _ANY, "p": _ANY}
SUPPORTED = {"t": _TRANSMISSION, "q": _TRANSMISSION, "T": _TRANSMISSION | _DISPLAY, "p": _DISPLAY, "d": _DELETION}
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
