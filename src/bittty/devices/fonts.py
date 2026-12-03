"""The font memory: the soft character sets the host downloads (DECDLD, see `bittty.soft_fonts`)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..operations import Operation
from ..soft_fonts import FIRST, SLOTS, Glyph, draw
from .base import Device

if TYPE_CHECKING:
    from .board import Board

_DSCS = re.compile(r"([ -/]{0,2}[0-~])(.*)", re.DOTALL)  # the set's name, then its characters
_VT200_MATRICES = {2: 5, 3: 6, 4: 7}  # character matrix -> width, 10 pixels high, in an 8 x 10 box


class Font:
    """A soft character set as loaded: its name as G-sets hold it ("96" before a 96-character
    set's), its character height, and its glyphs for 80 and 132 columns, by position from 2/0.
    A position with no glyph is undefined, drawn as the reversed question mark."""

    def __init__(self, name: str, height: int, slot: int) -> None:
        self.name = name
        self.height = height
        self.slot = slot  # which 96 code points of the private use area stand for it
        self.glyphs: dict[int, list[Glyph | None]] = {}  # 80 or 132 columns -> 96 positions

    @property
    def positions(self) -> range:
        """Where its characters are: 2/1 to 7/14 of a 94-character set, 2/0 to 7/15 of a 96."""
        return range(96) if self.name.startswith("96") else range(1, 95)

    def copy(self, slot: int) -> Font:
        font = Font(self.name, self.height, slot)
        font.glyphs = {columns: list(glyphs) for columns, glyphs in self.glyphs.items()}
        return font


class FontDevice(Device):
    """The DRCS buffers: the sets loaded, each a `Font`, and the glyphs the cells' characters stand for.

    A terminal's sets are its model's `soft_fonts`. On most, a set reloaded redraws the
    characters already on the screen from it, and one replaced by another set leaves them
    undefined; on a VT340 they stay as they were drawn, so each load is a set of its own.
    """

    def __init__(self, board: Board) -> None:
        self.board = board
        self.spec = board.model.soft_fonts
        self.buffers: list[Font | None] = [None] * (self.spec.buffers if self.spec else 0)
        self._loaded: list[int] = []  # the buffers, the most recently loaded last
        self._fonts: dict[int, Font] = {}  # slot -> the set it stands for
        self._next_slot = 0
        self.handlers = {"DECDLD": self.download} if self.spec else {}

    def reset(self, hard: bool = True) -> None:
        """RIS clears the sets; DECSTR keeps them."""
        if hard and self.spec:
            for index in range(len(self.buffers)):
                self._retire(index)
            self._publish()

    def glyph(self, char: str) -> Glyph | None:
        """A soft character's pixels for the columns on the screen, or None for one undefined or not soft.

        A set with no glyphs for this many columns is drawn with its others, as a VT220 draws
        one font in 80 and 132 columns.
        """
        code = ord(char) - FIRST
        font = self._fonts.get(code // 96) if 0 <= code < SLOTS * 96 else None
        if font is None or not font.glyphs:
            return None
        glyphs = font.glyphs.get(132 if self.board.width > 80 else 80) or next(iter(font.glyphs.values()))
        return glyphs[code % 96]

    def download(self, operation: Operation) -> None:
        """DECDLD — load characters into a soft set, or ignore the whole string if a parameter is wrong."""
        params, body = operation.args
        spec, board = self.spec, self.board
        pfn, pcn, pe, pcmw, pss, pt, pcmh, pcss = (p or 0 for p in (*params, *(None,) * 8)[:8])
        match = _DSCS.fullmatch(body)
        pss = pss or 1
        size = (94, 96)[pcss] if pcss <= 1 else None
        cell = spec.cells.get(pss)
        pcmw = pcmw or spec.default_matrix
        if (
            board.conformance_level < 62  # VT100 mode has no soft sets
            or match is None
            or pfn > spec.buffers
            or pcn > 95
            or pe > 2
            or pt > 2
            or cell is None
            or size not in spec.sizes
            or pcmw == 1
            or (pcmw not in _VT200_MATRICES and pcmw > cell[0])
            or (pcmw not in _VT200_MATRICES and pcmh > cell[1])
        ):
            return
        name, data = match.groups()
        cell_width, cell_height = cell
        if pcmw in _VT200_MATRICES:
            width = min(8, cell_width)
            box = ((cell_width - width) // 2, width, 10)
            stretch = spec.stretches_vt200 and cell_height > 10
            height = 10
        else:
            height = pcmh or cell_height
            width = pcmw or cell_width
            box = (0 if pt == 2 else (cell_width - width) // 2, width, height)  # a text font is centred
            stretch = False
        name = f"96{name}" if size == 96 else name
        columns = 132 if pss % 10 == 2 else 80
        font = self._load(self._buffer(pfn), name, height, pe, columns)
        glyphs = font.glyphs.setdefault(columns, [None] * 96)
        positions = font.positions
        for position, pattern in enumerate(data.split(";"), pcn):
            if position > 95:
                break
            if position in positions:
                glyphs[position] = draw(pattern, cell, box, stretch)
        self._publish()

    def _buffer(self, pfn: int) -> int:
        """The buffer a font number loads: 0 is the first empty one, else the first."""
        if pfn:
            return pfn - 1
        return next((index for index, font in enumerate(self.buffers) if font is None), 0)

    def _load(self, index: int, name: str, height: int, erase: int, columns: int) -> Font:
        """The set in buffer `index` to load into, erased as DECDLD's Pe asks: 0 the glyphs for
        these columns, 1 only those reloaded, 2 every set's. Another name, size or height is
        another set, which replaces the one there."""
        old = self.buffers[index]
        if erase == 2:
            for other in range(len(self.buffers)):
                if other != index:
                    self._retire(other)
        same = old is not None and (old.name, old.height) == (name, height)
        if same and not self.spec.keeps_shown:
            font = old
            if erase == 2:
                font.glyphs.clear()
        else:
            font = old.copy(self._slot()) if same and erase != 2 else Font(name, height, self._slot())
            if not same:
                self._retire(index)
            self._fonts[font.slot] = font
        if erase == 0:
            font.glyphs.pop(columns, None)
        self.buffers[index] = font
        if index in self._loaded:
            self._loaded.remove(index)
        self._loaded.append(index)
        return font

    def _retire(self, index: int) -> None:
        """Empty a buffer. Its characters on the screen become undefined, unless they keep what they showed."""
        font = self.buffers[index]
        if font is not None and not self.spec.keeps_shown:
            font.glyphs.clear()
        self.buffers[index] = None
        if index in self._loaded:
            self._loaded.remove(index)

    def _slot(self) -> int:
        """The next code points free to stand for a set, going round when they run out."""
        held = {font.slot for font in self.buffers if font is not None}
        while self._next_slot in held:
            self._next_slot = (self._next_slot + 1) % SLOTS
        slot, self._next_slot = self._next_slot, (self._next_slot + 1) % SLOTS
        return slot

    def _publish(self) -> None:
        """Give the charsets the sets loaded, the most recent of a name winning, and redraw the screen."""
        sets = {}
        for index in self._loaded:
            font = self.buffers[index]
            sets[font.name] = {chr(0x20 + p): chr(FIRST + font.slot * 96 + p) for p in font.positions}
        self.board.charset.soft = sets
        self.board.blitter.redraw()
