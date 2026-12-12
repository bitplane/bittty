"""Sixel graphics: DEC's bitmap protocol, as xterm 407 decodes it (graphics_sixel.c).

A sixel is a column of six pixels in one character: 0x3f plus a bit for each pixel lit, the
top one in bit 0. Characters draw left to right along a band six pixels high; `-` starts
the next band and `$` goes back to the start of this one. `!` repeats the next sixel, `#`
picks a colour register (and with more parameters sets it, in HLS or RGB percentages), and
`"` declares the raster attributes: the pixel aspect ratio and the image's size.

Pixels hold register numbers, not colours, so a register set after it was used changes what
was drawn in it: the image becomes colours only when it is shown.

There are two decoders, as the terminals disagree. `XtermSixelDecoder` is xterm 407's, which
draws every pixel square, whatever the aspect ratio says. `Vt340SixelDecoder` is the VT340's
own, with tall pixels, a colour map, and a background that fills to the margins.
"""

from __future__ import annotations

import re
from array import array
from collections.abc import Callable, Sequence

from .image import Image
from ..colour.palette import RGB

# xterm's power-on colour registers, in percent (graphics.c init_color_registers): the VT340's
# default colour map as DEC's manual lists it (EK-VT3XX-GP table 2-3).
XTERM_REGISTERS = (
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

# A real VT340's, as a factory-reset VT340+ reports them (hackerb9's vt340test, colormap.md): each
# a point or so below the manual's, and the text's grey 46%, not 53%. A later firmware's, perhaps.
VT340_REGISTERS = (
    (0, 0, 0),
    (20, 20, 79),  # blue
    (79, 13, 13),  # red
    (20, 79, 20),  # green
    (79, 20, 79),  # magenta
    (20, 79, 79),  # cyan
    (79, 79, 20),  # yellow
    (46, 46, 46),  # grey 50%: the text
    (26, 26, 26),  # grey 25%
    (33, 33, 59),
    (59, 26, 26),
    (33, 59, 33),
    (59, 33, 59),
    (33, 59, 59),
    (59, 59, 33),
    (79, 79, 79),  # grey 75%: bold text
)

_HOLE = 0xFFFF  # no register: the pixel shows what is behind the image
NO_ENTRY = 255  # a VT340 pixel nothing drew: clear
_DRAWN = bytes(255 if entry != NO_ENTRY else 0 for entry in range(256))  # an entry's alpha
_RUN = re.compile(r"[?-~]+")  # sixels, the bulk of any image
_BITS = [tuple(bit for bit in range(6) if sixel >> bit & 1) for sixel in range(64)]
# For each of a sixel's six bits, a run of sixels that all have it set: one slice of pixels.
_BIT_RUNS = [
    re.compile("[" + "".join(re.escape(chr(0x3F + sixel)) for sixel in range(64) if sixel >> bit & 1) + "]+")
    for bit in range(6)
]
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


def rgb_to_hls(red: int, green: int, blue: int) -> tuple[int, int, int]:
    """RGB percentages as DEC HLS, the hue's 0 blue, each part cut to a whole number: what a VT340
    reports of its default map (hackerb9's vt340test, colormap/getcolortable.*.txt)."""
    high, low = max(red, green, blue), min(red, green, blue)
    lightness = (high + low) / 2
    if high == low:
        return 0, int(lightness), 0
    spread = high - low
    saturation = spread / (high + low) if lightness <= 50 else spread / (200 - high - low)
    if high == red:
        hue = 60 * ((green - blue) / spread % 6)
    elif high == green:
        hue = 60 * ((blue - red) / spread + 2)
    else:
        hue = 60 * ((red - green) / spread + 4)
    return int((hue + 120) % 360), int(lightness), int(saturation * 100)


def _byte(percent: int) -> int:
    """A register's percentage as eight bits: xterm scales it to an X colour's sixteen."""
    return percent * 65535 // 100 >> 8


def eight_bit(table: Sequence[tuple[int, int, int]]) -> list[RGB]:
    """Colours in percent, as eight bits a channel."""
    return [(_byte(r), _byte(g), _byte(b)) for r, g, b in table]


class XtermSixelDecoder:
    """One sixel image as xterm 407 draws it, fed the DCS's data a piece at a time, then taken as an Image.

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
        self._painted: list[bytes] = []  # the rows above the band being drawn, which nothing changes, painted
        self._painted_in: tuple = ()  # the registers and width they were painted in
        self._lookup: list[bytes] = []  # each register's pixel, by register; clear past them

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
        """The pixels as they look now, holes clear. Rows above the band being drawn are kept
        painted, while the registers and width stay as they were, so an image taken band by band
        as it arrives costs no more than its new rows."""
        registers = self.registers[: self.count]
        if self._painted_in != (registers, self.width):
            self._painted, self._painted_in = [], (list(registers), self.width)
            colours = [bytes((_byte(r), _byte(g), _byte(b), 255)) for r, g, b in registers]
            self._lookup = [*colours, *[bytes(4)] * (_HOLE + 1 - len(colours))]
        lookup = self._lookup
        blank = array("H", [_HOLE]) * self.width

        def paint(y: int) -> bytes:
            return b"".join(map(lookup.__getitem__, (self.rows[y] if y < len(self.rows) else blank)[: self.width]))

        painted = self._painted
        painted += [paint(y) for y in range(len(painted), min(self.row, self.height))]
        rest = b"".join(paint(y) for y in range(len(painted), self.height))
        return Image(self.width, self.height, b"".join(painted) + rest)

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
        if state in (_PAN, _PAD, _PH, _PV):
            self.raster[state] = max(self.raster[state], 1)
        # xterm checks Ph against the maximum height and Pv against the width.
        if state in (_PH, _PV) and self.raster[state] > (self.max_height if state == _PH else self.max_width):
            self.raster_state = 0
            return False
        if state > _RASTER_DONE:  # a fifth parameter is let be; a sixth is an error
            self.raster_state = 0
            return False
        self.accumulator = -1
        self.raster_state += 1
        if char == ";":
            return False
        self.raster_state = 0
        self.width, self.height = max(self.width, self.raster[_PH]), max(self.height, self.raster[_PV])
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


# P1, the macro parameter: the pixel aspect ratio it picks, the rest 1:1 (DEC's table, 14.2.1).
_MACRO_ASPECT = {0: 2, 1: 2, 2: 5, 3: 3, 4: 3, 5: 2, 6: 2}
_MAX_PARAMETER = 32767


class Vt340SixelDecoder:
    """One sixel image as the VT340 itself draws it, which is not as xterm does.

    These rules are j4james's, from tests on a real VT340, as Windows Terminal implements them
    (SixelParser.cpp), with DEC's VT330/VT340 Programmer Reference:

    - Pixels are as tall as the aspect ratio says: 2:1 unless P1 or the raster attributes
      say otherwise, a ratio rounded up and no taller than the margins hold.
    - Colour numbers are not table entries. Each number defined takes the next of the 16
      entries, from 1, for the rest of the image; one never defined is its number modulo
      16. An image starts in entry 15.
    - An opaque image fills its background at its first sixel, and at its end if it has
      none: the declared size, or else all of the screen from the cursor to the margins.
      As it grows past what was filled, the fill grows by whole cell rows.
    - A command takes effect at the next command or sixel. Raster attributes also go back
      to the band's start; anything left over at the end but a colour is ignored.

    `table` is the colour map's entries (in percent), which the image changes for everyone.
    Its pixels are entries too, so an image drawn earlier changes with them.
    `area` is the pixels it may use: to the right margin, and down to the bottom margin.
    While `scrolling`, each band that does not fit asks for `scrolls` more lines of the
    margins' `margin_height`, and `y` ends as the top of the last band.
    """

    def __init__(
        self,
        table: list[tuple[int, int, int]],
        area: tuple[int, int],
        cell_height: int,
        margin_height: int,
        scrolling: bool = True,
        macro: int = 0,
        transparent: bool = False,
    ) -> None:
        self.table = table
        self.count = len(table)
        self.max_width, self.available = area
        self.cell_height, self.margin_height = cell_height, margin_height
        self.scrolling = scrolling
        self.scrolls = 0
        self.max_aspect = max(margin_height // 6, 1)
        self.aspect = _MACRO_ASPECT.get(macro, 1)
        self.sixel_height = self.segment_height = 6 * self.aspect
        self.unfilled = not transparent
        self.background = [_MAX_PARAMETER, _MAX_PARAMETER]
        self.filled: int | None = None  # how far down the background is filled
        self.map = [number % self.count for number in range(256)]
        self.mapped = [False] * 256
        self.used = 0
        self.entry = min(self.count - 1, 15)
        self.rows: list[array] = []  # of entries
        self.x = self.y = self.width = 0
        self.command: str | None = None
        self.params: list[int | None] = []
        self._grow(self.sixel_height)

    def feed(self, data: str) -> None:
        i, end = 0, len(data)
        while i < end:
            if self.command is None:
                run = _RUN.match(data, i)
                if run:
                    self._run(run.group())
                    i = run.end()
                    continue
            char = data[i]
            i += 1
            if "?" <= char <= "~":
                self._sixel(ord(char) - 0x3F, self._apply())
            elif "0" <= char <= "9" or char == ";":
                self._parameter(char)
            elif char in '#!"':
                self._apply()
                self.command, self.params = char, []
            elif char == "$":
                self._apply()
                self._return()
            elif char == "-":
                self._apply()
                self._next_line()

    def finish(self) -> None:
        """The end of the string: a pending colour, the background, and the last band's room."""
        if self.command == "#":
            self._apply()
        self._fill()
        self._return()
        self._make_room()

    def image(self) -> Image:
        """The pixels as the colour map's entries, painted in its colours as they are now."""
        rows = self.rows if self.width else []
        entries = b"".join(row[: self.width].tobytes() for row in rows)
        return Image.painted(self.width, len(rows), entries, eight_bit(self.table), entries.translate(_DRAWN))

    def _parameter(self, char: str) -> None:
        params = self.params
        if len(params) > 5:
            return  # the most any command takes is five
        if not params:
            params.append(None)
        if char == ";":
            params.append(None)
        else:
            params[-1] = min((params[-1] or 0) * 10 + ord(char) - 48, _MAX_PARAMETER)

    def _param(self, index: int) -> int:
        return (self.params[index] if index < len(self.params) else None) or 0

    def _apply(self) -> int:
        """Carry out the pending command; a repeat's count, or 1."""
        command, self.command = self.command, None
        if command == "#":
            self._colour()
        elif command == "!":
            return self._param(0) or 1
        elif command == '"':
            self._raster()
        return 1

    def _sixel(self, sixel: int, repeat: int) -> None:
        self._fill()
        repeat = min(repeat, self.max_width - self.x)
        if repeat <= 0:
            return
        if sixel:
            run = array("B", [self.entry]) * repeat
            for bit in range(6):
                if sixel >> bit & 1:
                    top = self.y + bit * self.aspect
                    for row in self.rows[top : top + self.aspect]:
                        row[self.x : self.x + repeat] = run
        self.x += repeat

    def _run(self, sixels: str) -> None:
        """Sixels with no command before them, each once: what _sixel does, a bit's runs at a time."""
        self._fill()
        x, entry, aspect, y = self.x, self.entry, self.aspect, self.y
        sixels = sixels[: max(self.max_width - x, 0)]  # past the right margin they go nowhere
        for bit, pattern in enumerate(_BIT_RUNS):
            rows = self.rows[y + bit * aspect : y + (bit + 1) * aspect]
            for run in pattern.finditer(sixels):
                start, stop = x + run.start(), x + run.end()
                pixels = array("B", [entry]) * (stop - start)
                for row in rows:
                    row[start:stop] = pixels
        self.x = x + len(sixels)

    def _return(self) -> None:
        self.width = max(self.width, self.x)
        self.x = 0

    def _next_line(self) -> None:
        self._return()
        self._make_room()
        if self.available > 0:  # past the bottom of a display that does not scroll, it stops
            self.y += self.sixel_height
            self.available -= self.sixel_height
            self._grow(self.sixel_height)
            self._fill_scrolled()

    def _make_room(self) -> None:
        """Scroll until the band fits with a pixel to spare: an exact fit scrolls a line more."""
        if self.scrolling and self.segment_height > self.available:
            while self.available < self.margin_height and self.segment_height >= self.available:
                self.scrolls += 1
                self.available += self.cell_height
        self.segment_height = self.sixel_height

    def _raster(self) -> None:
        """Pan;Pad;Ph;Pv. Omitted is 0, and a Pad of 0 leaves the aspect ratio be."""
        pan, pad, width, height = (self._param(index) for index in range(4))
        if pad > 0:
            self.aspect = min(max(-(-pan // pad), 1), self.max_aspect)
            self.sixel_height = 6 * self.aspect
            self.segment_height = max(self.segment_height, self.sixel_height)
            self._grow(self.sixel_height)
        # The background's size is in the screen's pixels, whatever the aspect ratio.
        self.background = [width or self.background[0], height or self.background[1]]
        self._fill_scrolled()
        self._return()

    def _colour(self) -> None:
        number = self._param(0) % len(self.map)
        if len(self.params) > 1:
            space, a, b, c = (self._param(index) for index in range(1, 5))
            if space == 1:
                self._define(number, hls_to_rgb(a % 360, min(b, 100), min(c, 100)))
            elif space == 2:
                self._define(number, (min(a, 100), min(b, 100), min(c, 100)))
        self.entry = self.map[number]

    def _define(self, number: int, colour: tuple[int, int, int]) -> None:
        if self.mapped[number]:
            self.table[self.map[number]] = colour
            return
        if self.used < self.count:  # entry 0, the background, is the last taken
            self.used += 1
            self.map[number] = self.used % self.count
            self.table[self.map[number]] = colour
        self.mapped[number] = True

    def _grow(self, height: int) -> None:
        while len(self.rows) < self.y + height:
            self.rows.append(array("B", [NO_ENTRY]) * self.max_width)

    def _fill(self) -> None:
        """An opaque image's background, at its first sixel: as far as the size declared."""
        if not self.unfilled:
            return
        self.unfilled = False
        height = min(self.background[1], self.available)
        self._grow(height)
        self._fill_rows(height)
        self.filled = self.y + self.available
        self._fill_scrolled()

    def _fill_scrolled(self) -> None:
        if self.filled is not None and self.y + self.sixel_height > self.filled:
            cell = self.cell_height
            self.filled = (self.y + self.sixel_height + cell - 1) // cell * cell
            self._grow(self.filled - self.y)
            self._fill_rows(self.filled - self.y)

    def _fill_rows(self, height: int) -> None:
        width = min(self.background[0], self.max_width)
        for row in self.rows[self.y : self.y + height]:
            row[:width] = array("B", [0]) * width
        self.width = max(self.width, width)
