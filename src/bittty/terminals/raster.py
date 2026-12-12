"""Images drawn in text, for a terminal (chrome) that shows them on a venue with no graphics.

A set of glyphs splits each cell into a grid of pixels, each drawn in one of two colours: the
glyph's ink (the foreground) or the cell's background. The rasterizer samples the image at
those pixels, picks the two colours for each cell, and finds the glyph inking the right ones.
Coloured spaces need nothing of the venue but colour; half blocks need UTF-8, and are the
only glyphs whose two pixels always get their own colours. Soft characters (DECDLD) are drawn
the same way, in the text's own colours, and so is a Tektronix 4014's storage tube (`Tube`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from operator import mul

from ..graphics.image import Band, Placement
from ..graphics.kitty import PLACEHOLDER
from ..graphics.soft_fonts import ERROR, FIRST, Glyph, is_soft
from ..style import Color, Style
from ..graphics.tek import DASHES, HEIGHT, WIDTH, Lettering, Vector
from ..video import CONTINUATION, Cell, WideHead

# A cell drawn: (ink, background, glyph); no background shows the text's behind it. None leaves the text.
Ink = tuple[Color | None, Color | None, str] | None


@dataclass(frozen=True)
class Glyphs:
    """Glyphs splitting a cell into `columns` x `rows` pixels: `chars[mask]` inks the pixels whose
    bits are set in mask, counting row by row from the top left."""

    columns: int
    rows: int
    chars: str


SPACES = Glyphs(1, 1, "  ")
HALF_BLOCKS = Glyphs(1, 2, " ▀▄█")


@lru_cache(maxsize=32)
def rasterize(placement: Placement, glyphs: Glyphs) -> tuple[tuple[Ink, ...], ...]:
    """The cells of each of a placement's rows, drawn in glyphs."""
    image = placement.image
    cell_width, cell_height = placement.cell
    across, down = glyphs.columns, glyphs.rows
    pixels = memoryview(image.rgba)

    def sample(left: int, top: int, right: int, bottom: int) -> tuple[int, int, int] | None:
        """The colour over a box of the placement, alpha-weighted; None if mostly clear or off the image."""
        box = placement.pixels(left, top, right, bottom)
        if box is None:
            return None
        left, top, right, bottom = box
        right, bottom = min(right, image.width), min(bottom, image.height)
        area = (right - left) * (bottom - top)
        if area <= 0:
            return None
        r = g = b = a = 0
        for y in range(top, bottom):
            span = pixels[(y * image.width + left) * 4 : (y * image.width + right) * 4]
            alpha = span[3::4]
            a += sum(alpha)
            r += sum(map(mul, span[0::4], alpha))
            g += sum(map(mul, span[1::4], alpha))
            b += sum(map(mul, span[2::4], alpha))
        if 2 * a < 255 * area:
            return None
        return r // a, g // a, b // a

    rows = []
    for row in range(placement.rows):
        cells = []
        for column in range(placement.columns):
            samples = []
            for j in range(down):
                top = row * cell_height + j * cell_height // down
                bottom = max(top + 1, row * cell_height + (j + 1) * cell_height // down)
                for i in range(across):
                    left = column * cell_width + i * cell_width // across
                    right = max(left + 1, column * cell_width + (i + 1) * cell_width // across)
                    samples.append(sample(left, top, right, bottom))
            cells.append(_ink(samples, glyphs.chars))
        rows.append(tuple(cells))
    return tuple(rows)


def _ink(samples: list[tuple[int, int, int] | None], chars: str) -> Ink:
    """Split a cell's pixels into ink and background, and find the glyph for them."""
    shown = [pixel for pixel in samples if pixel is not None]
    if not shown:
        return None
    if len(shown) < len(samples):  # clear pixels show the text's background, the rest are ink
        mask = sum(1 << bit for bit, pixel in enumerate(samples) if pixel is not None)
        return Color("rgb", _mean(shown)), None, chars[mask]
    # Split at the middle of the channel that varies most; the top left pixel's side is the ink.
    spread, channel = max((max(p[c] for p in shown) - min(p[c] for p in shown), c) for c in range(3))
    if not spread:
        return None, Color("rgb", shown[0]), chars[0]
    middle = (max(p[channel] for p in shown) + min(p[channel] for p in shown)) / 2
    side = samples[0][channel] > middle
    mask = sum(1 << bit for bit, pixel in enumerate(samples) if (pixel[channel] > middle) == side)
    ink = [pixel for pixel in samples if (pixel[channel] > middle) == side]
    paper = [pixel for pixel in samples if (pixel[channel] > middle) != side]
    return Color("rgb", _mean(ink)), Color("rgb", _mean(paper)), chars[mask]


def _mean(pixels: list[tuple[int, int, int]]) -> tuple[int, int, int]:
    return tuple(sum(channel) // len(pixels) for channel in zip(*pixels))


def composite(cells: Sequence[Cell], bands: Sequence[Band], glyphs: Glyphs) -> list[Cell]:
    """A row of text with the images on it drawn in, in order, cut at the row's end. An image
    under the text shows only in its blank cells, as a glyph can't be drawn over a picture."""
    row = list(cells)
    for band in bands:
        if not isinstance(band.placement, Placement):
            continue  # sized text: the cells show it at their size
        start = band.placement.column
        erased = band.placement.erased
        under = band.placement.stacking < band.placement.TEXT
        for x, ink in enumerate(rasterize(band.placement, glyphs)[band.row][: len(row) - start], start):
            if ink is None or (x - start, band.row) in erased:
                continue
            behind, char = row[x]
            if under and char != " ":
                continue
            # Half a wide glyph cannot show: blank the other half.
            if char == CONTINUATION:
                row[x - 1] = (row[x - 1][0], " ")
            elif isinstance(char, WideHead) and x + 1 < len(row):
                row[x + 1] = (row[x + 1][0], " ")
            fg, bg, glyph = ink
            row[x] = (Style(fg=fg, bg=behind.bg if bg is None else bg), glyph)
    return row


_SOFT = chr(FIRST)


def soften(cells: Sequence[Cell], glyph: Callable[[str], Glyph | None], glyphs: Glyphs) -> Sequence[Cell]:
    """A row with its soft characters drawn in glyphs (`glyph` is the screen's), an undefined one
    as the reversed question mark, and kitty's Unicode placeholders blank, for their images to
    show in. A row with none is given back as it is."""
    row = None
    for x, (style, char) in enumerate(cells):
        if char >= _SOFT and (is_soft(char) or char[0] == PLACEHOLDER):
            row = row or list(cells)
            pixels = None if char[0] == PLACEHOLDER else glyph(char)
            row[x] = (style, " " if char[0] == PLACEHOLDER else ERROR if pixels is None else _sampled(pixels, glyphs))
    return cells if row is None else row


@lru_cache(maxsize=512)
def _sampled(glyph: Glyph, glyphs: Glyphs) -> str:
    """The glyph inking the parts of a cell that a soft character's pixels mostly fill."""
    across, down = glyphs.columns, glyphs.rows
    mask = 0
    for j in range(down):
        top, bottom = j * glyph.height // down, (j + 1) * glyph.height // down
        for i in range(across):
            left, right = i * glyph.width // across, (i + 1) * glyph.width // across
            lit = sum(glyph.lit(x, y) for y in range(top, bottom) for x in range(left, right))
            if 2 * lit >= (right - left) * (bottom - top) > 0:
                mask |= 1 << (j * across + i)
    return glyphs.chars[mask]


class Tube:
    """A Tektronix 4014's storage tube shown in text, stretched over columns x rows: its vectors in
    glyph pixels, its lettering as text running on from the cell it starts in (the venue's cells
    are its font). What it holds only grows until PAGE erases it, so each look draws what is new."""

    def __init__(self, columns: int, rows: int, glyphs: Glyphs) -> None:
        self.columns, self.rows, self.glyphs = columns, rows, glyphs
        self._across, self._down = columns * glyphs.columns, rows * glyphs.rows
        self._erase()

    def _erase(self) -> None:
        self._lit = bytearray(self._across * self._down)
        self._text: dict[tuple[int, int], str] = {}
        self._first: Vector | Lettering | None = None  # what was drawn first, to know a PAGE by
        self._drawn = 0

    def cells(self, drawn: Sequence[Vector | Lettering]) -> list[list[Cell]]:
        """The rows of cells showing what is drawn on the tube."""
        if self._drawn > len(drawn) or (drawn and self._first is not None and drawn[0] is not self._first):
            self._erase()  # PAGE
        for item in drawn[max(self._drawn - 1, 0) :]:  # the last again: more letters join it as they come
            self._letter(item) if isinstance(item, Lettering) else self._vector(item)
        self._first, self._drawn = (drawn[0] if drawn else None), len(drawn)
        across, chars, glyphs = self._across, self.glyphs.chars, self.glyphs
        rows = []
        for row in range(self.rows):
            cells = []
            for column in range(self.columns):
                char = self._text.get((column, row))
                if char is None:
                    mask = 0
                    for bit, (dy, dx) in enumerate(
                        (dy, dx) for dy in range(glyphs.rows) for dx in range(glyphs.columns)
                    ):
                        if self._lit[(row * glyphs.rows + dy) * across + column * glyphs.columns + dx]:
                            mask |= 1 << bit
                    char = chars[mask]
                cells.append((_PLAIN, char))
            rows.append(cells)
        return rows

    def _pixel(self, x: int, y: int) -> tuple[int, int]:
        return x * self._across // WIDTH, self._down - 1 - y * self._down // HEIGHT

    def _vector(self, vector: Vector) -> None:
        """Bresenham's line, in the line type's runs of pixels lit and dark."""
        x, y = self._pixel(vector.x0, vector.y0)
        x1, y1 = self._pixel(vector.x1, vector.y1)
        dx, dy = abs(x1 - x), -abs(y1 - y)
        sx, sy = (1 if x < x1 else -1), (1 if y < y1 else -1)
        runs = DASHES.get(vector.line_type)  # None: solid
        run, left, lit = 0, runs[0] if runs else 0, True
        error = dx + dy
        while True:
            if lit and 0 <= x < self._across and 0 <= y < self._down:
                self._lit[y * self._across + x] = 1
            if (x, y) == (x1, y1):
                return
            left -= 1
            if runs and left == 0:
                run = (run + 1) % len(runs)
                left, lit = runs[run], not lit
            twice = 2 * error
            if twice >= dy:
                error, x = error + dy, x + sx
            if twice <= dx:
                error, y = error + dx, y + sy

    def _letter(self, lettering: Lettering) -> None:
        row = self.rows - 1 - lettering.y * self.rows // HEIGHT
        start = lettering.x * self.columns // WIDTH
        for column, char in enumerate(lettering.text, start):
            if 0 <= column < self.columns and 0 <= row < self.rows:
                self._text[column, row] = char


_PLAIN = Style()
