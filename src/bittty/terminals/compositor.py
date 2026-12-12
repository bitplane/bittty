"""The compositor: what a terminal (chrome) draws, whatever its venue draws with.

Video memory holds text, and images on bands beside it. What a person sees is more: the images
drawn into the cells, soft characters drawn in glyphs, the colours a venue can show, blinking text
in its other phase, the cursor, animations at the frame the clock says, a Tektronix 4014's tube over
it all, and history while the view is scrolled back. The compositor works all that out, a row of
cells at a time, and keeps what it needs to redraw only the rows that changed.

A chrome asks it for a `Frame` when it paints: how far to scroll what it shows, the rows to draw
(each a row of cells in the colours to draw them in), and where its own cursor goes, if it shows
one. Turning cells into escape sequences, a widget's strips or pixels is the chrome's own.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import TYPE_CHECKING

from ..graphics.image import Band, Placement
from ..style import Style
from ..video import Cell
from .colors import REDUCED, in_palette, reduce_cells
from .raster import HALF_BLOCKS, Glyphs, Tube, composite, soften

if TYPE_CHECKING:
    from .base import Terminal


@dataclass
class Frame:
    """What to draw, as a chrome's venue shows it."""

    scrolled: int  # how far to scroll the board's rows up first (negative: down)
    rows: dict[int, list[Cell]]  # row -> its cells, top to bottom
    cursor: tuple[int, int] | None  # where the venue shows its own cursor; None: hidden, or drawn in the rows
    tek: bool = False  # the 4014's tube is up over everything, and there is no text cursor


class Compositor:
    """The drawing a terminal (chrome) shows of its board, kept up to date a row at a time."""

    def __init__(self, terminal: Terminal, glyphs: Glyphs = HALF_BLOCKS, blink_ms: int = 500) -> None:
        self.terminal = terminal
        self.glyphs = glyphs  # what images and soft characters are drawn in
        self.blink_ms = blink_ms  # each phase of what is blinked here, where the palette has partners
        self.reverse_screen = False  # DECSCNM, drawn here when the palette is
        self.phase = 0  # of blinking: 0 as the text is, 1 its other phase
        self.clock = 0.0  # the clock at the last tick
        self.repaint: set[int] = set()  # rows to draw though unchanged: blinking, or the cursor's
        self.tube: Tube | None = None  # the Tektronix 4014's tube, drawn over the whole venue while it is up
        self._palette_seen: int | None = None  # the palette's generation last drawn in
        self._cursor_row: int | None = None  # the row the cursor was last drawn on, here
        self._inks: dict = {}  # in_palette's styles, for this generation
        self._partnered: dict[Placement, Placement] = {}  # images in their partners' colours, for the cursor
        self._bands: list[tuple[Band, ...]] = []  # the bands each row was last drawn with
        self._runs: dict[tuple, float] = {}  # (name, run) of each animation playing -> when it was first seen
        self._playing: dict[int, tuple[list[Placement], tuple[int, ...]]] = {}  # row -> animations, frames drawn

    @property
    def port(self):
        return self.terminal.port

    @property
    def draws_palette(self) -> bool:
        """Whether colours are drawn as the board's palette says, in RGB: on a truecolor venue.
        Otherwise they go to the venue as they are, and its own colours draw them."""
        return self.terminal.caps.color_depth == "truecolor"

    @property
    def draws_partners(self) -> bool:
        """Whether text blinks and the cursor is drawn here, in the palette's partners."""
        return self.draws_palette and self.port.palette.partners is not None

    # --- what changes the drawing --- #

    def show_tek(self, active: bool, columns: int, rows: int) -> bool:
        """The 4014's tube goes up over the text, or comes down and the text is drawn again; whether it did."""
        if active == (self.tube is not None):
            return False
        self.tube = Tube(columns, rows, self.glyphs) if active else None
        self.repaint = set(range(rows))
        return True

    def resize(self, columns: int, rows: int) -> None:
        """The venue changed size: a tube that is up is made again to fit."""
        if self.tube is not None:
            self.tube = Tube(columns, rows, self.glyphs)

    def set_reverse_screen(self, enabled: bool) -> None:
        """DECSCNM: every row's colours change."""
        self.reverse_screen = enabled
        self._palette_seen = None

    def tick(self, now: float) -> bool:
        """Move the clock to `now`; whether rows need drawing again for it: an animation changed
        frame, or what blinks here changed phase."""
        self.clock = now
        for y, (playing, frames) in self._playing.items():
            if tuple(map(self._frame_now, playing)) != frames:
                self.repaint.add(y)
        phase = int(now * 1000 // self.blink_ms) % 2
        if phase != self.phase:
            self.phase = phase
            if self.draws_partners:
                self.repaint |= self._blinking_rows()
        return bool(self.repaint)

    # --- drawing --- #

    def frame(self, columns: int, rows: int) -> Frame:
        """What to draw on a venue of this many columns and rows: the rows changed since the last frame."""
        port = self.port
        tube = port.tube
        if tube is not None and self.tube is not None:
            return Frame(0, dict(enumerate(self.tube.cells(tube))), None, tek=True)
        offset = self.terminal.view_offset()
        palette = port.palette
        everything = self.draws_palette and palette.generation != self._palette_seen
        if everything:
            self._palette_seen, self._inks, self._partnered = palette.generation, {}, {}
        cursor = port.cursor
        shaped = cursor is not None and port.cursor_shape is not None
        drawn_cursor = cursor if self.draws_partners and shaped and not offset else None
        # the cursor drawn here is in its drawn phase always, unless it blinks
        shown = drawn_cursor and (not port.cursor_blinking or self.phase == 0)
        # the linux console's software cursor, which does not blink: the cell under it in other colours
        soft = port.soft_cursor if cursor is not None and not offset else None
        marked = drawn_cursor or (cursor if soft else None)
        drawn: dict[int, list[Cell]] = {}
        scrolled = 0
        if offset:  # scrolled back: everything shown has moved
            for y, row in enumerate(self.terminal.view_rows()[:rows]):
                drawn[y] = self.paint(row, columns)
        else:
            page = port.page  # no status line is drawn
            scrolled, changed = self.terminal.damage()
            bands = port.bands([page.line(y) for y in range(page.height)])
            todo = set(range(page.height) if everything else changed) | self.repaint
            todo |= {y for y, row in enumerate(bands) if y >= len(self._bands) or row != self._bands[y]}
            self._bands = bands
            todo |= {row for row in (self._cursor_row, marked and marked[1]) if row is not None}
            self._cursor_row = marked and marked[1]
            for y in sorted(todo):
                if y < min(rows, page.height):
                    cursor_x = drawn_cursor[0] if shown and drawn_cursor[1] == y else None
                    cells = page.grid[y]
                    if soft and cursor[1] == y:
                        cells = [*cells]
                        cells[cursor[0]] = (soft, cells[cursor[0]][1])
                    drawn[y] = self.paint(cells, columns, self._play(bands[y], y), cursor_x)
        self.repaint = set()
        venue_cursor = None
        if shaped and drawn_cursor is None and cursor[1] + offset < rows:
            venue_cursor = (cursor[0], cursor[1] + offset)
        return Frame(scrolled, drawn, venue_cursor)

    def paint(
        self, cells: Sequence[Cell], columns: int, bands: Sequence[Band] = (), cursor_x: int | None = None
    ) -> list[Cell]:
        """A row as the venue can show it: its images drawn in, in colours the venue has. Where
        the palette has partners, blinking text in its other phase, and the cursor at cursor_x,
        are drawn in them."""
        cells = soften(cells, self.port.glyph, self.glyphs)
        drawn = composite(cells, bands, self.glyphs)
        if not self.draws_palette:
            depth = self.terminal.caps.color_depth
            return reduce_cells(drawn, depth) if depth in REDUCED else drawn
        partners = self.draws_partners
        drawn += [(Style(), " ")] * (columns - len(drawn))  # in the board's background, not the venue's
        if cursor_x is not None and cursor_x < len(drawn) and bands:  # the pixels under it in their partners
            partnered = [
                Band(self._in_partners(band.placement), band.row)
                for band in bands
                if isinstance(band.placement, Placement)
            ]
            drawn[cursor_x] = composite(cells, partnered, self.glyphs)[cursor_x]
        other_phase = partners and self.phase == 1
        inked: list[Cell] = []
        last = ink = None  # a run of cells shares its style object: ink it once
        for x, (style, char) in enumerate(drawn):
            partnered = (other_phase and bool(style.blink)) != (x == cursor_x)
            if partnered or style is not last:
                ink = self._ink(style, partnered, partners)
                last = None if partnered else style
            inked.append((ink, char))
        return inked

    def _play(self, bands: Sequence[Band], y: int) -> Sequence[Band]:
        """A row's bands with the animations on it at the frames they are at now, by the clock;
        each plays from when it is first seen going."""
        playing = [
            band.placement
            for band in bands
            if isinstance(band.placement, Placement) and band.placement.animation and band.placement.animation.plays
        ]
        if not playing:
            self._playing.pop(y, None)
            return bands
        frames = tuple(map(self._frame_now, playing))
        self._playing[y] = playing, frames
        at = dict(zip(playing, frames))
        return [
            Band(_at(band.placement, at[band.placement]), band.row) if band.placement in at else band for band in bands
        ]

    def _frame_now(self, placement: Placement) -> int:
        animation = placement.animation
        if len(self._runs) > 256:
            self._runs.clear()
        started = self._runs.setdefault((placement.name, animation.run), self.clock)
        return animation.frame((self.clock - started) * 1000)

    def _ink(self, style: Style, partnered: bool, blinks: bool) -> Style:
        key = style, partnered, blinks
        ink = self._inks.get(key)
        if ink is None:
            ink = self._inks[key] = in_palette(style, self.port.palette, partnered, self.reverse_screen, blinks)
        return ink

    def _in_partners(self, placement: Placement) -> Placement:
        repainted = self._partnered.get(placement)
        if repainted is None:
            repainted = self._partnered[placement] = placement.repaint(self.port.palette.table(partnered=True))
        return repainted

    def _blinking_rows(self) -> set[int]:
        """The rows a change of phase changes: those with blinking text, and a blinking cursor's."""
        page = self.port.page
        rows = {y for y, row in enumerate(page.grid) if any(style.blink for style, _ in row)}
        cursor = self.port.cursor
        if cursor is not None and self.port.cursor_blinking:
            rows.add(cursor[1])
        return rows


@lru_cache(maxsize=256)
def _at(placement: Placement, frame: int) -> Placement:
    """The placement showing another of its frames, kept so its drawing is too."""
    if frame == placement.animation.current:
        return placement
    return replace(placement, image=placement.animation.frames[frame])
