"""Kitty graphics: images the host transmits, keeps by id, and places on the page (kitty's
docs/graphics-protocol.rst, and kitty's graphics.c and screen.c where they say more).

An image is transmitted once (a=t), in chunks if need be (m=1 until the last), and kept by its
id, or by a number the terminal gives an id to. It is shown any number of times (a=p, or a=T
to transmit and show at once), each a placement: on a layer of its own (z, under the text when
negative) that text leaves alone, cut (x, y, w, h), scaled to cells (c, r) and moved in its cell
(X, Y). Placements are deleted (a=d) by what they show or where they are, and with the data of
an image no longer shown when the letter is upper case. Clearing the screen takes them all.

A virtual placement (U=1) is shown nowhere itself: text shows it, in Unicode placeholders,
which move with the text as any character does. A placement may be relative to another
(P, Q, offset by H and V cells), following it wherever it goes, and goes when it goes. Both
are worked out as the chrome draws the lines (`bands`), as kitty does when it renders.

An image may have frames (a=f), laid over a frame before or a colour, played by the chrome
(a=a) and composed from each other (a=c); its placements show the current one, with an
`Animation` of them all.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from ..graphics.image import Animation, Band, Image, Placement
from ..graphics.kitty import (
    PLACEHOLDER,
    GraphicsError,
    KittyRef,
    Run,
    compose,
    decoded_size,
    fit,
    load,
    parse_controls,
    placeholder_runs,
    room,
    supported,
)
from ..operations import Operation
from ..colour.palette import RGB
from .base import Device

if TYPE_CHECKING:
    from ..video import Line
    from .board import Board

DEFAULT_GAP = 40  # milliseconds a new frame shows, when not told
DEPTH = 8  # the most parents a relative placement may have above it (kitty's PARENT_DEPTH_LIMIT)
_STATES = {1: "stopped", 2: "loading", 3: "looping"}


@dataclass(eq=False)
class _Stored:
    """An image as kept: its frames, the first the image as transmitted, and how they play."""

    frames: list[Image]
    number: int  # the number it was transmitted with, or 0
    gaps: list[int] = field(default_factory=lambda: [0])  # the first frame has none until given one
    current: int = 0
    state: str = "stopped"
    loops: int = 0
    run: int = 0

    @property
    def image(self) -> Image:
        """The frame shown."""
        return self.frames[self.current]

    @property
    def animation(self) -> Animation | None:
        if len(self.frames) == 1:
            return None
        return Animation(tuple(self.frames), tuple(self.gaps), self.current, self.state, self.loops, self.run)

    @property
    def size(self) -> int:
        return sum(len(frame.rgba) for frame in self.frames)


@dataclass(frozen=True)
class _Virtual:
    """A virtual placement (U=1): the box of cells its image is fit to, 0 for the image's own size."""

    placement: int
    columns: int
    rows: int


@dataclass(eq=False)
class _Relative:
    """A placement relative to its `parent`, `offset` (H, V) cells from its top left. `placement`
    is it as drawn in column 0; the parent's placement id 0 is any of the parent image's."""

    name: KittyRef
    parent: KittyRef
    offset: tuple[int, int]
    placement: Placement


class KittyGraphicsDevice(Device):
    """The images a model with kitty graphics keeps, and their placements. Files and shared
    memory (t=f, t=t, t=s) are not done: the board, having no filesystem of its own, fails
    them as one unreadable file. While an animation plays, the board does not know which frame
    the chrome shows, so stopping it shows the frame it was last set to (c), not that one.
    A relative placement that would start left of the screen is not drawn."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.spec = board.model.kitty_graphics
        self.handlers = {"KITTY_GRAPHICS": self.command} if self.spec else {}
        self.images: dict[int, _Stored] = {}  # by id, oldest first
        self.numbers: dict[int, int] = {}  # image number -> the id of the newest with it
        # a chunked transmission: its first command, payloads, and the bytes they have room for still
        self.loading: tuple[dict, list[str], int] | None = None
        self.virtual: dict[int, list[_Virtual]] = {}  # by image id, oldest first
        self.relatives: list[_Relative] = []  # oldest first
        self._next_id = 1  # for images transmitted with a number
        self._drawn: dict[tuple, Placement | None] = {}  # placeholder runs and relatives as drawn, kept for the chrome

    def reset(self, hard: bool = True) -> None:
        """RIS takes every image, kept or shown; the page has already let go of its placements."""
        if hard:
            self.images.clear()
            self.numbers.clear()
            self.virtual.clear()
            self.relatives.clear()
            self._drawn.clear()
            self.loading = None

    def command(self, operation: Operation) -> None:
        text, payload = operation.args
        controls = parse_controls(text)
        if controls is None:
            return
        action = controls.get("a", "t")
        if action == "q" and "e" in controls:  # a feature query, which leaves a chunked load be
            if controls.get("i"):
                self._answer(controls, "OK", supported(controls))
            return
        if self.loading is not None and action != "d":
            self._continue(controls, payload)
            return
        if controls.get("i") and controls.get("I"):
            self._answer(controls, "EINVAL:Must not specify both image id and image number")
        elif action in ("t", "T", "q", "f"):
            if action == "q" and not controls.get("i"):
                return  # a query without an id has nowhere to send its answer
            if controls.get("m"):
                self._start(controls, payload)
            else:
                self._load(controls, payload)
        elif action == "p":
            self._put_command(controls)
        elif action == "d":
            self.loading = None  # a delete aborts a chunked transmission
            self._delete(controls)
        elif action == "a":
            self._control(controls)
        elif action == "c":
            self._compose(controls)

    # --- transmission --- #

    def _start(self, controls: dict, payload: str) -> None:
        """The first chunk of a transmission. kitty answers its header now, and if it refuses it
        loads nothing; the chunks that follow start transmissions of their own, which fail."""
        try:
            left = room(controls)
        except GraphicsError as error:
            self._answer(controls, str(error))
            return
        self.loading = controls, [], left
        self._continue(controls, payload)

    def _continue(self, controls: dict, payload: str) -> None:
        """A chunk of a transmission: only m, and q, which goes for the rest. One past the data's
        room ends it, answered EFBIG (kitty's load_image_data)."""
        first, chunks, left = self.loading
        if "q" in controls:
            first = {**first, "q": controls["q"]}
        left -= decoded_size(payload)
        if left < 0:
            self.loading = None
            self._answer(first, "EFBIG:Too much data")
            return
        chunks.append(payload)
        if controls.get("m"):
            self.loading = first, chunks, left
            return
        self.loading = None
        self._load(first, "".join(chunks))

    def _load(self, controls: dict, payload: str) -> None:
        """A whole transmission: an image (a=t, T, q), or an animation frame (a=f)."""
        if controls.get("a") == "f":
            self._frame(controls, payload)
        else:
            self._add(controls, payload)

    def _add(self, controls: dict, payload: str) -> None:
        """Transmit an image: keep it (unless it is only a query), and show it under a=T."""
        try:
            image = load(controls, payload, self.board.palette.table())
        except GraphicsError as error:
            self._answer(controls, str(error))
            return
        action = controls.get("a", "t")
        if action == "q":
            self._answer(controls, "OK")
            return
        image_id, number = controls.get("i", 0), controls.get("I", 0)
        if image_id:
            self._forget(image_id)  # an id sent again replaces the image, placements and all
        elif number:
            image_id = self._new_id()
        if image_id:
            self.images[image_id] = _Stored([image], number)
            if number:
                self.numbers[number] = image_id
            self._trim(image_id)
        error = self._put(controls, image_id, image) if action == "T" else None
        self._answer({**controls, "i": image_id}, error or "OK")

    def _new_id(self) -> int:
        while self._next_id in self.images:
            self._next_id += 1
        return self._next_id

    def _trim(self, keep: int) -> None:
        """Over the quota, the oldest images go, those shown nowhere first."""
        used = sum(stored.size for stored in self.images.values())
        if used <= self.spec.quota:
            return
        shown = {name.image for name in self._names()}
        for _, _, image_id in sorted((image_id in shown, age, image_id) for age, image_id in enumerate(self.images)):
            if used <= self.spec.quota:
                return
            if image_id != keep:
                used -= self.images[image_id].size
                self._forget(image_id)

    def _free(self, image_id: int) -> None:
        stored = self.images.pop(image_id, None)
        if stored is not None and self.numbers.get(stored.number) == image_id:
            del self.numbers[stored.number]
        self._drawn.clear()

    def _forget(self, image_id: int) -> None:
        """Take an image and all its placements away, and those relative to them."""
        self._remove(lambda name: name.image == image_id)
        self._free(image_id)

    def _shown(self, image_id: int) -> bool:
        return any(name.image == image_id for name in self._names())

    def _names(self) -> list[KittyRef]:
        """The placements there are, on the pages, virtual and relative, by their ids."""
        names = [
            p.name for page in self.board.blitter.videos for p in page.placements() if isinstance(p.name, KittyRef)
        ]
        names += [KittyRef(image_id, v.placement) for image_id, kept in self.virtual.items() for v in kept]
        return names + [relative.name for relative in self.relatives]

    def _remove(self, chosen, cascade: bool = True) -> None:
        """Take away the placements, on the pages, virtual and relative, whose names are `chosen`.
        Unless the ids are only moving to another placement, those relative to them go as well."""
        gone: set[KittyRef] = set()
        for page in self.board.blitter.videos:
            taken = [p for p in page.placements() if isinstance(p.name, KittyRef) and chosen(p.name)]
            page.remove(taken)
            gone.update(p.name for p in taken)
        for image_id in list(self.virtual):
            kept = [v for v in self.virtual[image_id] if not chosen(KittyRef(image_id, v.placement))]
            gone.update(KittyRef(image_id, v.placement) for v in self.virtual[image_id] if v not in kept)
            if kept:
                self.virtual[image_id] = kept
            else:
                del self.virtual[image_id]
        gone |= self._drop([r for r in self.relatives if chosen(r.name)])  # and forgets what was drawn
        if cascade:
            self._cascade(gone)

    def _drop(self, relatives: Sequence[_Relative]) -> set[KittyRef]:
        """Take relative placements away; returns their names."""
        self.relatives = [relative for relative in self.relatives if relative not in relatives]
        self._drawn.clear()
        return {relative.name for relative in relatives}

    def _cascade(self, gone: set[KittyRef]) -> None:
        """Placements relative to those gone go with them, and so on down, and their images too
        when they were their last placements: a parent and those relative to it are one group."""
        while gone:
            names = self._names()
            doomed = [
                r
                for r in self.relatives
                if any(_matches(r.parent, name) for name in gone) and not _found(r.parent, names)
            ]
            gone = self._drop(doomed)
            for name in gone:
                if not self._shown(name.image):
                    self._free(name.image)

    # --- display --- #

    def _put_command(self, controls: dict) -> None:
        """a=p: show an image kept by its id or number."""
        image_id, number = controls.get("i", 0), controls.get("I", 0)
        image_id = image_id or self.numbers.get(number, 0)
        stored = self.images.get(image_id)
        if stored is None:
            message = f"Put command refers to non-existent image with id: {controls.get('i', 0)} and number: {number}"
            self._answer(controls, f"ENOENT:{message}")
            return
        error = self._put(controls, image_id, stored.image)
        self._answer({**controls, "i": image_id}, error or "OK")

    def _put(self, controls: dict, image_id: int, image: Image) -> str | None:
        """Place an image: virtual (U=1), relative to another (P), or at the cursor, moving the
        cursor past it unless C=1. Returns the error, if it fails."""
        board, blitter, cursor = self.board, self.board.blitter, self.board.cursor
        placement_id = controls.get("p", 0) if image_id else 0
        name = KittyRef(image_id, placement_id)
        parent = controls.get("P", 0)
        if controls.get("U") == 1:
            if parent:
                return "EINVAL:Put command creating a virtual placement cannot refer to a parent"
            if placement_id:
                self._remove(lambda other: other == name, cascade=False)  # the same ids: this is it now
            virtual = _Virtual(placement_id, controls.get("c", 0), controls.get("r", 0))
            self.virtual.setdefault(image_id, []).append(virtual)
            self._drawn.clear()
            return None
        placement = self._placement(controls, name, image)
        if parent:
            return self._relate(controls, name, placement)
        if placement_id:  # the same image and placement ids: it moves, and what is relative to it with it
            self._remove(lambda other: other == name, cascade=False)
        blitter.current_page.place(cursor.y, placement)
        if controls.get("C", 0) == 1:
            return
        # kitty's screen_handle_graphics_command: to the next line past the right edge, and
        # scrolling up as far as the image went below the bottom margin.
        column, row = cursor.x + placement.columns, cursor.y + placement.rows - 1
        if column >= board.width:
            column, row = 0, row + 1
        if row > blitter.scroll_bottom:
            blitter.scroll(row - blitter.scroll_bottom)
            row = blitter.scroll_bottom
        cursor.set_position(column, row)
        return None

    def _placement(self, controls: dict, name: KittyRef, image: Image) -> Placement:
        """The placement a display command asks for, at the cursor's column."""
        cell_width, cell_height = self.board.cell_px
        x, y = min(controls.get("x", 0), image.width), min(controls.get("y", 0), image.height)
        width = min(controls.get("w", 0) or image.width, image.width - x)
        height = min(controls.get("h", 0) or image.height, image.height - y)
        offset = min(controls.get("X", 0), cell_width - 1), min(controls.get("Y", 0), cell_height - 1)
        stored = self.images.get(name.image)
        return Placement(
            image,
            self.board.cursor.x,
            (cell_width, cell_height),
            source=(x, y, width, height),
            offset=offset,
            size=_drawn(width, height, controls.get("c", 0), controls.get("r", 0), (cell_width, cell_height), offset),
            z=controls.get("z", 0),
            name=name,
            animation=stored.animation if stored else None,
        )

    # --- relative placements --- #

    def _relate(self, controls: dict, name: KittyRef, placement: Placement) -> str | None:
        """A placement relative to another, which must be there, and not make a loop of them or
        a chain more than DEPTH long. The cursor stays."""
        parent = KittyRef(controls["P"], controls.get("Q", 0))
        names = self._names()
        if parent.image not in self.images:
            return f"ENOPARENT:Put command refers to a parent image with id: {parent.image} that does not exist"
        if not any(other.image == parent.image for other in names):
            return f"ENOPARENT:Put command refers to a parent image with id: {parent.image} that has no placements"
        if parent.placement and parent not in names:
            return (
                f"ENOPARENT:Put command refers to a parent image placement with id: {parent.image} and "
                f"placement id: {parent.placement} that does not exist"
            )
        if name.placement and parent == name:
            return "EINVAL:Put command refers to itself as its own parent"
        ancestor, depth = parent, 1
        while (above := self._relative(ancestor)) is not None:
            ancestor, depth = above.parent, depth + 1
            if name.placement and ancestor == name:
                return "ECYCLE:This parent reference creates a cycle"
            if depth > DEPTH:
                return "ETOODEEP:Too many levels of parent references"
        if name.placement:
            self._remove(lambda other: other == name, cascade=False)
        self.relatives.append(_Relative(name, parent, (controls.get("H", 0), controls.get("V", 0)), placement))
        self._drawn.clear()
        return None

    def _relative(self, name: KittyRef) -> _Relative | None:
        """The relative placement a name finds, if it is one."""
        return next((r for r in self.relatives if _matches(name, r.name)), None)

    # --- drawing --- #

    def bands(self, lines: Sequence[Line]) -> list[tuple[Band, ...]]:
        """The bands to draw on lines shown one above the other: each line's own, the images its
        Unicode placeholders show, and the placements relative to others, where those are."""
        if not self.virtual and not self.relatives:
            return [line.bands for line in lines]
        rows, _ = self._resolve(lines)
        return [tuple(sorted(row, key=lambda band: band.placement.stacking)) for row in rows]

    def _resolve(self, lines: Sequence[Line]) -> tuple[list[list[Band]], dict[_Relative, tuple[int, Placement]]]:
        """The lines' bands with the placeholders' and relative placements' added, and where each
        relative placement is drawn: its top row and its placement."""
        if len(self._drawn) > 1024:  # placeholders moved about a great deal
            self._drawn.clear()
        rows = [list(line.bands) for line in lines]
        where: dict[KittyRef, tuple[int, int]] = {}  # (column, top) of the placements on the lines
        for y, line in enumerate(lines):
            for band in line.bands:
                placement = band.placement
                if isinstance(placement, Placement) and isinstance(placement.name, KittyRef):
                    where.setdefault(placement.name, (placement.column, y - band.row))
            if self.virtual and any(char[:1] == PLACEHOLDER for _, char in line.cells):
                for run in placeholder_runs(line.cells):
                    virtual = self._virtual(run.image, run.placement)
                    if virtual is None:
                        continue
                    placement = self._cell_image(run, virtual)
                    if placement is not None:
                        rows[y].append(Band(placement, 0))
                    name = KittyRef(run.image, virtual.placement)
                    column, top = where.get(name, (run.x, y))
                    where[name] = (min(column, run.x), min(top, y))
        spots: dict[_Relative, tuple[int, Placement]] = {}
        for relative in self.relatives:
            spot = self._spot(relative, where, DEPTH + 1)
            if spot is None or spot[0] < 0:
                continue
            column, top = spot
            key = (relative, column)
            placement = self._drawn.get(key)
            if placement is None:
                placement = self._drawn[key] = replace(relative.placement, column=column)
            spots[relative] = (top, placement)
            for row in range(max(top, 0), min(top + placement.rows, len(rows))):
                rows[row].append(Band(placement, row - top))
        return rows, spots

    def _spot(self, relative: _Relative, where: dict, depth: int) -> tuple[int, int] | None:
        """The column and top row of a relative placement, from its parent's, if that is drawn."""
        if not depth:
            return None
        parent = self._relative(relative.parent)
        if parent is not None:
            spot = self._spot(parent, where, depth - 1)
        else:
            spot = next((at for name, at in where.items() if _matches(relative.parent, name)), None)
        if spot is None:
            return None
        return spot[0] + relative.offset[0], spot[1] + relative.offset[1]

    def _virtual(self, image_id: int, placement_id: int) -> _Virtual | None:
        """The virtual placement placeholders show: the one with their placement id, or the first."""
        if image_id not in self.images:
            return None
        return next(
            (v for v in self.virtual.get(image_id, ()) if not placement_id or v.placement == placement_id), None
        )

    def _cell_image(self, run: Run, virtual: _Virtual) -> Placement | None:
        """What a run of placeholders shows of its image, fit to its virtual placement's box of
        cells (kitty's grman_put_cell_image), or None for none of it. Under the text, as kitty draws
        it under the cursor."""
        cell = self.board.cell_px
        key = (run, virtual, cell)
        if key in self._drawn:
            return self._drawn[key]
        stored = self.images[run.image]
        image, (cell_width, cell_height) = stored.image, cell
        columns = virtual.columns or -(-image.width // cell_width)
        rows = virtual.rows or -(-image.height // cell_height)
        scale, image_left, image_top = fit((image.width, image.height), (columns * cell_width, rows * cell_height))
        x0, y0 = run.column * cell_width, run.row * cell_height  # the run's cells in the box, in pixels
        left, right = max(x0, image_left), min(x0 + run.length * cell_width, image_left + image.width * scale)
        top, bottom = max(y0, image_top), min(y0 + cell_height, image_top + image.height * scale)
        placement = None
        if left < right and top < bottom:
            source_left, source_top = int((left - image_left) / scale), int((top - image_top) / scale)
            source = (
                source_left,
                source_top,
                max(min(round((right - left) / scale), image.width - source_left), 1),
                max(min(round((bottom - top) / scale), image.height - source_top), 1),
            )
            offset = (math.floor(left - x0), math.floor(top - y0))
            size = (math.ceil(right - x0) - offset[0], math.ceil(bottom - y0) - offset[1])
            placement = Placement(
                image,
                run.x,
                cell,
                source=source,
                offset=offset,
                size=size,
                z=-1,
                name=KittyRef(run.image, virtual.placement),
                animation=stored.animation,
            )
        self._drawn[key] = placement
        return placement

    # --- deletion --- #

    def _delete(self, controls: dict) -> None:
        """a=d: take the placements d names away, and those relative to them; upper case frees
        images no longer shown. Virtual placements have no place, so only ids find them."""
        what = controls.get("d", "a")
        page, cursor = self.board.blitter.current_page, self.board.cursor
        x, y, z = controls.get("x", 0), controls.get("y", 0), controls.get("z", 0)
        image_id, placement_id = controls.get("i", 0), controls.get("p", 0)
        if what in "fF":
            self._delete_frame(controls)
            return
        if what in "nN":
            image_id = self.numbers.get(controls.get("I", 0), 0)

        def covers(placement: Placement, top: int, column: int | None, row: int | None) -> bool:
            across = column is None or placement.column <= column < placement.column + placement.columns
            return across and (row is None or top <= row < top + placement.rows)

        by_name = {
            "i": lambda name: name.image == image_id and placement_id in (0, name.placement),
            "r": lambda name: x <= name.image <= y,
        }.get("i" if what in "nN" else what.lower())
        choose = {
            "a": lambda p, top: True,
            "c": lambda p, top: covers(p, top, cursor.x, cursor.y),
            "p": lambda p, top: covers(p, top, x - 1, y - 1),
            "q": lambda p, top: covers(p, top, x - 1, y - 1) and p.z == z,
            "x": lambda p, top: covers(p, top, x - 1, None),
            "y": lambda p, top: covers(p, top, None, y - 1),
            "z": lambda p, top: p.z == z,
        }.get(what.lower())
        if by_name is None and choose is None:
            return
        if by_name is not None:
            named = set(self._names())
            self._remove(by_name)
            chosen = {name for name in named if by_name(name)}
        else:
            _, spots = self._resolve([page.line(row) for row in range(page.height)])
            taken = [p for p, top in page.placements().items() if isinstance(p.name, KittyRef) and choose(p, top)]
            relatives = [relative for relative, (top, p) in spots.items() if choose(p, top)]
            page.remove(taken)
            chosen = {p.name for p in taken} | self._drop(relatives)
            self._cascade(chosen)
        if what.isupper():
            freed = {name.image for name in chosen}
            if what in "IN":
                freed.add(image_id)
            elif what == "R":
                freed.update(i for i in self.images if x <= i <= y)
            for gone in freed:
                if gone and not self._shown(gone):
                    self._free(gone)

    # --- animation --- #

    def _animated(self, controls: dict) -> tuple[int, _Stored | None]:
        """The image an animation command is for, by id or number."""
        image_id = controls.get("i", 0) or self.numbers.get(controls.get("I", 0), 0)
        return image_id, self.images.get(image_id)

    def _frame(self, controls: dict, payload: str) -> None:
        """a=f: a frame's pixels, laid over a frame before it (c) or a colour (Y), as a new frame or
        over one there is (r); blended unless X=1. z is its gap: none given is DEFAULT_GAP, a
        negative one none at all."""
        image_id, stored = self._animated(controls)
        if stored is None:
            message = (
                f"Animation command refers to non-existent image with id: {controls.get('i', 0)} "
                f"and number: {controls.get('I', 0)}"
            )
            self._answer(controls, f"ENOENT:{message}")
            return
        root = stored.frames[0]
        if root.entries is not None or controls.get("f") in (8, 16):
            self._answer(controls, "EINVAL:Animation is not supported for indexed color images")
            return
        try:
            data = load(controls, payload, ())
        except GraphicsError as error:
            self._answer(controls, str(error))
            return
        if data.width > root.width or data.height > root.height:
            side = "width" if data.width > root.width else "height"
            size, most = (data.width, root.width) if side == "width" else (data.height, root.height)
            self._answer(controls, f"EINVAL:Frame {side} {size} larger than image {side}: {most}")
            return
        count, number, gap = len(stored.frames), controls.get("r", 0), controls.get("z", 0)
        new = not number or number > count
        if new:
            base = controls.get("c", 0)
            if base > count:
                self._answer(controls, f"EINVAL:No frame with number: {base} found")
                return
            if base:
                canvas = bytearray(stored.frames[base - 1].rgba)
            else:
                canvas = bytearray((controls.get("Y", 0) & 0xFFFFFFFF).to_bytes(4, "big")) * (root.width * root.height)
        else:
            canvas = bytearray(stored.frames[number - 1].rgba)
        at, size = (controls.get("x", 0), controls.get("y", 0)), (data.width, data.height)
        compose(canvas, root.width, data.rgba, data.width, at, size, controls.get("X", 0) != 1)
        frame = Image(root.width, root.height, bytes(canvas))
        if new:
            stored.frames.append(frame)
            stored.gaps.append(gap if gap > 0 else 0 if gap < 0 else DEFAULT_GAP)
            self._trim(image_id)
        else:
            stored.frames[number - 1] = frame
            if gap:
                stored.gaps[number - 1] = max(gap, 0)
        self._answer({**controls, "i": image_id}, "OK")
        self._refresh(image_id)

    def _control(self, controls: dict) -> None:
        """a=a: a frame's gap (r, z), the frame shown (c), whether it plays (s) and how many times (v)."""
        image_id, stored = self._animated(controls)
        if stored is None:
            return
        count = len(stored.frames)
        number, gap, shown = controls.get("r", 0), controls.get("z", 0), controls.get("c", 0)
        if 0 < number <= count and gap:
            stored.gaps[number - 1] = max(gap, 0)
        if 0 < shown <= count and shown - 1 != stored.current:
            stored.current = shown - 1
            stored.run += stored.state != "stopped"  # it plays on from there
        state = _STATES.get(controls.get("s", 0))
        if state:
            stored.run += stored.state == "stopped" and state != "stopped"
            stored.state = state
        if controls.get("v"):
            stored.loops = controls["v"] - 1
        self._refresh(image_id)

    def _compose(self, controls: dict) -> None:
        """a=c: a rectangle of one frame (r, from X, Y) laid over another's (c, at x, y), w by h
        pixels or the whole image, blended unless C=1."""
        image_id, stored = self._animated(controls)
        if stored is None:
            message = f"Animation command refers to non-existent image with id: {controls.get('i', 0)}"
            self._answer(controls, f"ENOENT:{message}")
            return
        count, source, target = len(stored.frames), controls.get("r", 0), controls.get("c", 0)
        if not 0 < source <= count:
            self._answer(controls, f"ENOENT:No source frame number {source} exists in image id: {image_id}")
            return
        if not 0 < target <= count:
            self._answer(controls, f"ENOENT:No destination frame number {target} exists in image id: {image_id}")
            return
        root = stored.frames[0]
        width, height = controls.get("w", 0) or root.width, controls.get("h", 0) or root.height
        (x, y), (from_x, from_y) = (
            (controls.get("x", 0), controls.get("y", 0)),
            (controls.get("X", 0), controls.get("Y", 0)),
        )
        error = None
        if x + width > root.width or y + height > root.height:
            error = "The destination rectangle is out of bounds"
        elif from_x + width > root.width or from_y + height > root.height:
            error = "The source rectangle is out of bounds"
        elif source == target and max(x, from_x) < min(x, from_x) + width and max(y, from_y) < min(y, from_y) + height:
            error = "The source and destination rectangles overlap and the src and destination frames are the same"
        if error:
            self._answer(controls, f"EINVAL:{error}")
            return
        canvas = bytearray(stored.frames[target - 1].rgba)
        over = stored.frames[source - 1].rgba[(from_y * root.width + from_x) * 4 :]
        compose(canvas, root.width, over, root.width, (x, y), (width, height), controls.get("C", 0) != 1)
        stored.frames[target - 1] = Image(root.width, root.height, bytes(canvas))
        self._answer({**controls, "i": image_id}, "OK")
        self._refresh(image_id)

    def _delete_frame(self, controls: dict) -> None:
        """d=f: take frame r (or the first) out of an animation; the one after takes its place.
        An image of one frame keeps it."""
        image_id, stored = self._animated(controls)
        if stored is None or len(stored.frames) == 1:
            return
        index = min(len(stored.frames), controls.get("r", 0) or 1) - 1
        del stored.frames[index], stored.gaps[index]
        if stored.current > index or stored.current == len(stored.frames):
            stored.current -= 1
        self._refresh(image_id)

    def repaint(self, colours: Sequence[RGB]) -> None:
        """Keep the images of palette indices in the palette's new colours, as the pages' are, so
        they are placed and drawn in them."""
        for stored in self.images.values():
            stored.frames[0] = stored.frames[0].repaint(colours)  # an indexed image has one frame
        for relative in self.relatives:
            relative.placement = relative.placement.repaint(colours)
        self._drawn.clear()

    def _refresh(self, image_id: int) -> None:
        """Show an image's frames as they are now, wherever it is placed."""
        stored = self.images[image_id]
        image, animation = stored.image, stored.animation
        for page in self.board.blitter.videos:
            page.swap(
                {
                    p: replace(p, image=image, animation=animation)
                    for p in page.placements()
                    if isinstance(p.name, KittyRef) and p.name.image == image_id
                }
            )
        for relative in self.relatives:
            if relative.name.image == image_id:
                relative.placement = replace(relative.placement, image=image, animation=animation)
        self._drawn.clear()

    # --- answers --- #

    def _answer(self, controls: dict, message: str, keys: list[str] | None = None) -> None:
        """Answer a command that gave an id or a number, unless q quiets it: 1 the OKs, 2 everything."""
        ok, quiet = message == "OK", controls.get("q", 0)
        if quiet and (ok or quiet > 1):
            return
        if not controls.get("i") and not controls.get("I"):
            return
        named = [f"{key}={controls[key]}" for key in "iIp" if controls.get(key)]
        self.board.reply(f"\x1b_G{','.join(named + (keys or []))};{message}\x1b\\")


def _drawn(
    width: int, height: int, columns: int, rows: int, cell: tuple[int, int], offset: tuple[int, int]
) -> tuple[int, int]:
    """How big kitty draws a source of width x height pixels asked to fill columns and rows (0 for
    as it is): to the cells' edges, the other side kept in proportion. Given both, it stretches."""
    (cell_width, cell_height), (dx, dy) = cell, offset
    if rows:
        drawn_height = rows * cell_height - dy
        drawn_width = columns * cell_width - dx if columns else drawn_height * width / height if height else 0
    else:
        drawn_width = columns * cell_width - dx if columns else width
        drawn_height = drawn_width * height / width if columns and width else height
    return round(drawn_width), round(drawn_height)


def _matches(wanted: KittyRef, name: KittyRef) -> bool:
    """Whether a placement's ids are those wanted: a placement id of 0 wants any of the image's."""
    return wanted.image == name.image and wanted.placement in (0, name.placement)


def _found(wanted: KittyRef, names: Sequence[KittyRef]) -> bool:
    return any(_matches(wanted, name) for name in names)
