"""Sixel graphics: DEC's bitmap protocol, as xterm 407 decodes it (graphics_sixel.c).

A sixel is a column of six pixels in one character: 0x3f plus a bit for each pixel lit, the
top one in bit 0. Characters draw left to right along a band six pixels high; `-` starts
the next band and `$` goes back to the start of this one. `!` repeats the next sixel, `#`
picks a colour register (and with more parameters sets it, in HLS or RGB percentages), and
`"` declares the raster attributes: the pixel aspect ratio and the image's size.

Pixels hold register numbers, not colours, so a register set after it was used changes what
was drawn in it: the image becomes colours only when it is shown. xterm draws every pixel
square, whatever the aspect ratio says.
"""

from __future__ import annotations

import re
from array import array
from collections.abc import Callable

from .image import Image

# The VT340's power-on colour registers, in percent (xterm graphics.c init_color_registers).
VT340_REGISTERS = (
    (0, 0, 0),
    (20, 20, 80),  # blue
    (80, 13, 13),  # red
    (20, 80, 20),  # green
    (80, 20, 80),  # magenta
    (20, 80, 80),  # cyan
    (80, 80, 20),  # yellow
    (53, 53, 53),  # grey 50%
    (26, 26, 26),  # grey 25%
    (33, 33, 60),
    (60, 26, 26),
    (33, 60, 33),
    (60, 33, 60),
    (33, 60, 60),
    (60, 60, 33),
    (80, 80, 80),  # grey 75%
)

_HOLE = 0xFFFF  # no register: the pixel shows what is behind the image
_RUN = re.compile(r"[?-~]+")  # sixels, the bulk of any image
_BITS = [tuple(bit for bit in range(6) if sixel >> bit & 1) for sixel in range(64)]
_SPACE = " \t\n\v\f\r"
# The states of a colour introducer's parameters, in order, and the raster attributes'.
_REGISTER, _COLOUR_SPACE, _PC1, _PC2, _PC3, _COLOUR_DONE = range(1, 7)
_PAN, _PAD, _PH, _PV, _RASTER_DONE = range(1, 6)


def hls_to_rgb(hue: int, lightness: int, saturation: int) -> tuple[int, int, int]:
    """DEC HLS to RGB percentages, as xterm's hls2rgb: blue is at 0 degrees, red at 120."""
    if saturation == 0:
        return (lightness, lightness, lightness)
    hue = (hue - 120) % 360
    hs = abs(hue % 120 - 60)
    lv, sv = lightness / 100, saturation / 100
    c = (1 - abs(2 * lv - 1)) * sv
    x = (60 - hs) / 60 * c
    m = lv - 0.5 * c
    r, g, b = [(c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x)][hue // 60]
    return tuple(min(100, max(0, int((v + m) * 100 + 0.5))) for v in (r, g, b))


def _byte(percent: int) -> int:
    """A register's percentage as eight bits: xterm scales it to an X colour's sixteen."""
    return percent * 65535 // 100 >> 8


class SixelDecoder:
    """One sixel image, fed the DCS's data a piece at a time, then taken as an Image.

    `registers` are the colour registers it starts with (and changes), `count` how many the
    terminal has, `max_size` the largest image it draws, and `transparent` is Ps2 1: no
    background. `newline` hears each `-` with how far down the band just finished reaches,
    in pixels, for whoever has to scroll the screen to make room.
    """

    def __init__(
        self,
        registers: list[tuple[int, int, int]],
        count: int,
        max_size: tuple[int, int],
        transparent: bool = False,
        newline: Callable[[int], None] | None = None,
    ) -> None:
        self.registers = registers + [(0, 0, 0)] * (count - len(registers))
        self.count = count
        self.max_width, self.max_height = max_size
        self.background = _HOLE if transparent else 0
        self.newline = newline
        self.width = self.height = 0  # the pixels drawn, or declared
        self.declared = (0, 0)
        self.rows: list[array] = []
        self.valid = False  # the background is filled at the first sixel
        self.register = 3  # xterm: "using green, but not sure what it should be"
        self.row = self.col = 0
        self.accumulator = -1  # the digits gathered, or -1 for none
        self.repeating = False
        self.colour_state = 0
        self.colour = [0] * (_COLOUR_DONE + 1)
        self.raster_state = 0
        self.raster = [0] * (_RASTER_DONE + 1)

    def feed(self, data: str) -> None:
        i, end = 0, len(data)
        while i < end:
            if not (self.repeating or self.raster_state or self.colour_state):
                run = _RUN.match(data, i)
                if run and self.row + 6 <= self.max_height:
                    self._run(run.group())
                    i = run.end()
                    continue
            self._char(data[i])
            i += 1

    def image(self) -> Image:
        """The pixels as they look now, holes clear."""
        colours = [bytes((_byte(r), _byte(g), _byte(b), 255)) for r, g, b in self.registers[: self.count]]
        lookup = [*colours, *[bytes(4)] * (_HOLE + 1 - len(colours))]
        blank = array("H", [_HOLE]) * self.width
        rows = (self.rows[y] if y < len(self.rows) else blank for y in range(self.height))
        rgba = b"".join(b"".join(map(lookup.__getitem__, row[: self.width])) for row in rows)
        return Image(self.width, self.height, rgba)

    def _run(self, sixels: str) -> None:
        """A run of sixels on a band wholly inside the maximum height: what _char does, unrolled."""
        self._background()
        rows = [self._row(self.row + bit) for bit in range(6)]
        register, col, limit = self.register, self.col, self.max_width
        width, lowest = self.width, -1
        for char in sixels:
            bits = _BITS[ord(char) - 0x3F]
            if bits:
                if col >= limit:
                    continue  # past the maximum width only blank sixels move on
                for bit in bits:
                    rows[bit][col] = register
                lowest = max(lowest, bits[-1])
                width = max(width, col + 1)
            col += 1
        self.col, self.width = col, width
        if lowest >= 0:
            self.height = max(self.height, self.row + lowest + 1)

    # The state machine, character by character as parse_sixel_char takes them.

    def _char(self, char: str) -> None:
        if char in _SPACE:
            return
        if "0" <= char <= "9":
            self.accumulator = max(self.accumulator, 0) * 10 + ord(char) - 48
            return
        if self.repeating:
            self._repeat(char)
            return
        if self.raster_state and not self._raster(char):
            return
        if self.colour_state and not self._colour(char):
            return
        if "?" <= char <= "~":
            self._background()
            sixel = ord(char) - 0x3F
            if sixel and not (self.col < self.max_width and self._set(sixel)):
                return
            self.col += 1
        elif char == "$":
            self.col = 0
        elif char == "-":
            if self.newline:
                self.newline(self.row + min(6, self.height - self.row))
            self.col = 0
            self.row += 6
        elif char == "!":
            self.repeating, self.accumulator = True, -1
        elif char == "#":
            self.colour_state, self.accumulator = _REGISTER, -1
        elif char == '"':
            self.raster_state, self.accumulator = _PAN, -1
            self.raster[_PAN] = self.raster[_PAD] = 1
            self.raster[_PH] = self.raster[_PV] = 0

    def _repeat(self, char: str) -> None:
        """The sixel after `!` and its count; anything else cancels the repeat, and goes with it."""
        if "?" <= char <= "~":
            count = max(self.accumulator, 1)
            self._background()
            sixel = ord(char) - 0x3F
            if sixel:
                for _ in range(count):
                    if not (self.col < self.max_width and self._set(sixel)):
                        break
                    self.col += 1
            else:
                self.col += count
        self.accumulator, self.repeating = -1, False

    def _raster(self, char: str) -> bool:
        """One parameter of `"`; True when they are done and the character is still to take."""
        state = self.raster_state
        if self.accumulator != -1 and state <= _RASTER_DONE:
            self.raster[state] = self.accumulator
        if state in (_PAN, _PAD):
            self.raster[state] = max(self.raster[state], 1)
        elif state in (_PH, _PV):
            self.raster[state] = max(self.raster[state], 1)
            # xterm checks Ph against the maximum height and Pv against the width.
            if self.raster[state] > (self.max_height if state == _PH else self.max_width):
                self.raster_state = 0
                return False
        elif state != _RASTER_DONE:  # a fifth parameter is let be; a sixth is an error
            self.raster_state = 0
            return False
        self.declared = (self.raster[_PH], self.raster[_PV])
        self.accumulator = -1
        self.raster_state += 1
        if char == ";":
            return False
        self.raster_state = 0
        self.width, self.height = max(self.width, self.declared[0]), max(self.height, self.declared[1])
        return True

    def _colour(self, char: str) -> bool:
        """One parameter of `#`; True when they are done and the character is still to take."""
        state = self.colour_state
        if self.accumulator != -1 and state <= _COLOUR_DONE:
            self.colour[state] = self.accumulator
        if state == _REGISTER:
            if self.accumulator == -1:
                return False  # the state stays, so every character after it fails too
            self.register = self.colour[_REGISTER] % self.count
        elif state in (_COLOUR_SPACE, _PC1, _PC2, _PC3):
            if self.accumulator == -1:
                self.colour_state = 0
                return False
        elif state != _COLOUR_DONE:
            self.colour_state = 0
            return False
        self.accumulator = -1
        self.colour_state += 1
        if char == ";":
            return False
        if self.colour_state not in (_COLOUR_DONE, _COLOUR_SPACE):
            self.colour_state = 0
            return False
        if self.colour_state == _COLOUR_DONE:
            self.colour_state = 0
            space, a, b, c = self.colour[_COLOUR_SPACE : _PC3 + 1]
            if space == 1 and a <= 360 and b <= 100 and c <= 100:
                self.registers[self.register] = hls_to_rgb(a, b, c)
            elif space == 2 and a <= 100 and b <= 100 and c <= 100:
                self.registers[self.register] = (a, b, c)
            else:
                return False
        self.colour_state = 0
        return True

    def _background(self) -> None:
        """At the first sixel, an opaque image fills the size declared so far with register 0."""
        if self.valid:
            return
        self.valid = True
        if self.background != _HOLE:
            for y in range(self.height):
                self._row(y)[: self.width] = array("H", [self.background]) * self.width

    def _row(self, y: int) -> array:
        while len(self.rows) <= y:
            self.rows.append(array("H", [_HOLE]) * self.max_width)
        return self.rows[y]

    def _set(self, sixel: int) -> bool:
        """Light the sixel's pixels at the cursor; False if the band runs past the maximum height."""
        for bit in range(6):
            y = self.row + bit
            if y >= self.max_height:
                return False
            if sixel & (1 << bit):
                self.width = max(self.width, self.col + 1)
                self.height = max(self.height, y + 1)
                self._row(y)[self.col] = self.register
        return True
