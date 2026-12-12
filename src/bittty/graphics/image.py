"""Images in video memory: pixels, where they are placed, and the bands that carry them on rows.

Every graphics protocol decodes into these, and every terminal (chrome) draws from them, so
neither end knows the other's protocol. An image is placed against an anchor cell; each row it
covers holds a band naming the placement and which of its cell rows that is, so the image moves
with its rows as they scroll, into history and out of it.

Text drawn at another size than its cells' (kitty's text sizing) is placed the same way, as a
`SizedText`. A band carries either; a chrome draws what it can and leaves the rest, the cells
under it showing what a plain grid would. An image that moves is an `Animation` of images,
which the chrome plays by its own clock, as it blinks text.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, replace
from typing import ClassVar

from ..colour.palette import RGB


@dataclass(frozen=True, slots=True, eq=False)
class Image:
    """Pixels: `width` x `height`, row-major RGBA, eight bits a channel.

    An image whose pixels are entries of the palette's table, as a VT340's are of its colour
    map and kitty's indexed colour are of the 256 colours, keeps each pixel's entry, a byte,
    in `entries`, and its alpha in `alpha` (None: opaque), so it can be painted again when the
    colours change (`palette.table()`).
    """

    width: int
    height: int
    rgba: bytes
    entries: bytes | None = None
    alpha: bytes | None = None

    @classmethod
    def painted(
        cls, width: int, height: int, entries: bytes, colours: Sequence[RGB], alpha: bytes | None = None
    ) -> Image:
        """An image of entries in the colours of a table of up to 256."""
        rgba = bytearray(len(entries) * 4)
        for channel, values in enumerate(zip(*colours)):
            rgba[channel::4] = entries.translate(bytes(values).ljust(256, b"\0"))
        rgba[3::4] = alpha if alpha is not None else b"\xff" * len(entries)
        return cls(width, height, bytes(rgba), entries, alpha)

    def repaint(self, colours: Sequence[RGB]) -> Image:
        """The image in a table's colours; one of plain colours stays as it is."""
        if self.entries is None:
            return self
        return Image.painted(self.width, self.height, self.entries, colours, self.alpha)

    def below(self, rows: int) -> Image:
        """The image less its top `rows` rows."""
        start = rows * self.width
        entries = None if self.entries is None else self.entries[start:]
        alpha = None if self.alpha is None else self.alpha[start:]
        return Image(self.width, max(self.height - rows, 0), self.rgba[start * 4 :], entries, alpha)


@dataclass(frozen=True, slots=True, eq=False)
class Animation:
    """An image's frames and how they play (kitty's animation): `frames`, images the size of the
    first, each shown `gaps` milliseconds before the next; a frame with no gap is never shown
    while it plays, as it is kept only to build others on.

    `current` is the frame shown while it is stopped, and the one it plays on from. `state` is
    "stopped", "loading" (it plays to the last frame and waits there for more) or "looping".
    Looping, it stops on its last frame when it gets there for the `loops`th time; 0 loops for
    ever. `run` counts the times it was set going: a chrome times a run from when it first sees
    it, and goes on with the same run when frames are added or changed.
    """

    frames: tuple[Image, ...]
    gaps: tuple[int, ...]
    current: int = 0
    state: str = "stopped"
    loops: int = 0
    run: int = 0

    @property
    def plays(self) -> bool:
        """Whether a chrome has frames to change: it is going, with more than one frame and some gap."""
        return self.state != "stopped" and len(self.frames) > 1 and any(self.gaps)

    def frame(self, elapsed: float) -> int:
        """The frame shown `elapsed` milliseconds into the run (kitty's scan_active_animations)."""
        gaps, count = self.gaps, len(self.frames)
        if not self.plays:
            return self.current
        index, wraps, cycle = self.current, 0, sum(gaps)
        while elapsed >= gaps[index]:
            elapsed -= gaps[index]
            while True:
                following = (index + 1) % count
                if not following:
                    if self.state == "loading":
                        return index
                    wraps += 1
                    if self.loops and wraps >= self.loops:
                        return index
                    if not self.loops:
                        elapsed %= cycle  # whole cycles change nothing
                index = following
                if gaps[index]:
                    break
        return index


@dataclass(frozen=True, slots=True, eq=False)
class Placement:
    """An image placed against a cell: the top left of a cell in `column`, on cells `cell`
    pixels (width, height) in size. The cells it reaches are the ones it covers.

    `source` is the part of the image shown, (x, y, width, height) in its pixels, or None for
    all of it. `offset` moves it right and down from the cell's corner, in pixels, and `size`
    is how big it is drawn, in pixels, the source scaled to fit; None is the source's own size.

    `z` is how it stacks with the text. None is the text's own plane, as a sixel image is: text
    and graphics share the bitmap, so whatever sets a cell takes it out of the image (`erased`,
    the cells (column, row) from its top left that text has taken back). A number is a layer
    of its own, which text leaves alone: over the text, or under it when negative, and over
    the lower numbers. `name` is what the protocol that placed it calls it, to find it again
    by (kitty's image and placement ids); video never looks inside it.

    An image that moves has an `animation`, whose current frame is `image`: a chrome that
    cannot play it shows that.
    """

    image: Image
    column: int
    cell: tuple[int, int]
    source: tuple[int, int, int, int] | None = None
    offset: tuple[int, int] = (0, 0)
    size: tuple[int, int] | None = None
    z: int | None = None
    name: Hashable = None
    erased: frozenset[tuple[int, int]] = frozenset()
    animation: Animation | None = None

    @property
    def shown(self) -> tuple[int, int, int, int]:
        """The part of the image shown: (x, y, width, height) in its pixels."""
        return self.source or (0, 0, self.image.width, self.image.height)

    @property
    def drawn(self) -> tuple[int, int]:
        """How big it is drawn, in pixels."""
        return self.size or self.shown[2:]

    @property
    def columns(self) -> int:
        return -(-(self.offset[0] + self.drawn[0]) // self.cell[0])

    @property
    def rows(self) -> int:
        return -(-(self.offset[1] + self.drawn[1]) // self.cell[1])

    TEXT: ClassVar[float] = -0.5  # where the text's plane stacks: over the layers under it, under the rest

    @property
    def stacking(self) -> float:
        """Where it is drawn among the others, lowest first."""
        return self.TEXT if self.z is None else self.z

    def pixels(self, left: int, top: int, right: int, bottom: int) -> tuple[int, int, int, int] | None:
        """The image's pixels under a box of the placement's, counted from its cell's top left, or
        None if the box is not on the image."""
        (x, y, width, height), (drawn_width, drawn_height), (dx, dy) = self.shown, self.drawn, self.offset
        left, right = max(left - dx, 0), min(right - dx, drawn_width)
        top, bottom = max(top - dy, 0), min(bottom - dy, drawn_height)
        if left >= right or top >= bottom or not drawn_width or not drawn_height:
            return None
        return (
            x + left * width // drawn_width,
            y + top * height // drawn_height,
            x + max(-(-right * width // drawn_width), left * width // drawn_width + 1),
            y + max(-(-bottom * height // drawn_height), top * height // drawn_height + 1),
        )

    def repaint(self, colours: Sequence[RGB]) -> Placement:
        """The placement with its image in a colour map's new colours."""
        image = self.image.repaint(colours)
        return self if image is self.image else replace(self, image=image)

    def erase(self, cells: set[tuple[int, int]]) -> Placement | None:
        """The placement with these cells taken out of it, or None when none of it is left."""
        erased = self.erased | cells
        return None if len(erased) >= self.columns * self.rows else replace(self, erased=erased)


@dataclass(frozen=True, slots=True)
class SizedText:
    """Text drawn in a block of cells `columns` wide and `rows` high, at another size than its
    cells': kitty's text sizing (OSC 66), whose multicell character this is.

    The block is `width` cells of its `scale`, each `scale` cells square; the text is drawn in
    a font `scale` times the cells', fitted to the block. A `fraction` (n, d) draws it n/d of
    that size instead, `vertical`ly ("top", "bottom", "centre") and `horizontal`ly ("left",
    "right", "centre") in the block, for superscripts and the like.

    The cells under it hold what a chrome that cannot size text shows: on the top row the text
    at its own width, as far as it fits, and blanks for the rest, all in the text's style. A
    chrome that can draws the band over them, the cells' style its colours. Its rows move
    together: what erases or tears any of it takes all of it away (video).

    Only `part` of the block may be drawn: (x, y, columns, rows), the cells of the whole block
    shown, counted from its top left; the text is drawn as it would be in the whole block, cut
    to them. `columns` and `rows` are then the part's, and `block` the whole character's.
    """

    text: str
    column: int
    width: int = 1
    scale: int = 1
    fraction: tuple[int, int] | None = None
    vertical: str = "top"
    horizontal: str = "left"
    part: tuple[int, int, int, int] | None = None

    @property
    def block(self) -> tuple[int, int]:
        """The whole character's columns and rows."""
        return self.scale * self.width, self.scale

    @property
    def shown(self) -> tuple[int, int, int, int]:
        """The cells of the block drawn: (x, y, columns, rows) from its top left."""
        return self.part or (0, 0, *self.block)

    @property
    def columns(self) -> int:
        return self.shown[2]

    @property
    def rows(self) -> int:
        return self.shown[3]

    @property
    def stacking(self) -> float:
        """In the text's own plane: it is text."""
        return Placement.TEXT


@dataclass(frozen=True, slots=True)
class Band:
    """The part of a placement on one row: its cell row `row`, counting from 0 at the top."""

    placement: Placement | SizedText
    row: int
