"""Kitty graphics: images the host transmits, keeps by id, and places on the page (kitty's
docs/graphics-protocol.rst, and kitty's graphics.c and screen.c where they say more).

An image is transmitted once (a=t), in chunks if need be (m=1 until the last), and kept by its
id, or by a number the terminal gives an id to. It is shown any number of times (a=p, or a=T
to transmit and show at once), each a placement: on a layer of its own (z, under the text when
negative) that text leaves alone, cut (x, y, w, h), scaled to cells (c, r) and moved in its cell
(X, Y). Placements are deleted (a=d) by what they show or where they are, and with the data of
an image no longer shown when the letter is upper case. Clearing the screen takes them all.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..image import Image, Placement
from ..kitty_graphics import GraphicsError, KittyRef, load, parse_controls, supported
from ..operations import Operation
from .base import Device

if TYPE_CHECKING:
    from .board import Board


@dataclass(frozen=True)
class _Stored:
    image: Image
    number: int  # the number it was transmitted with, or 0


class KittyGraphicsDevice(Device):
    """The images a model with kitty graphics keeps, and their placements. Not yet done:
    Unicode placeholders (U=1), placements relative to others (P, Q, H, V), animation (a=f,
    a=a, a=c), indexed colour (f=8, f=16), and files and shared memory (t=f, t=t, t=s), which
    the board, having no filesystem of its own, fails as one unreadable file."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.spec = board.model.kitty_graphics
        self.handlers = {"KITTY_GRAPHICS": self.command} if self.spec else {}
        self.quota = self.spec.quota if self.spec else 0  # bytes of pixels kept
        self.images: dict[int, _Stored] = {}  # by id, oldest first
        self.numbers: dict[int, int] = {}  # image number -> the id of the newest with it
        self.loading: tuple[dict, list[str]] | None = None  # a chunked transmission's first command and payloads
        self._next_id = 1  # for images transmitted with a number

    def reset(self, hard: bool = True) -> None:
        """RIS takes every image, kept or shown; the page has already let go of its placements."""
        if hard:
            self.images.clear()
            self.numbers.clear()
            self.loading = None

    def cell(self) -> tuple[int, int]:
        """The pixels a cell holds: the chrome's, or the model's when it has not said."""
        return self.board.caps.cell_px or self.spec.cell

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
        elif action in ("t", "T", "q"):
            if action == "q" and not controls.get("i"):
                return  # a query without an id has nowhere to send its answer
            if controls.get("m"):
                self.loading = (controls, [payload])
            else:
                self._add(controls, payload)
        elif action == "p":
            self._put_command(controls)
        elif action == "d":
            self.loading = None  # a delete aborts a chunked transmission
            self._delete(controls)

    # --- transmission --- #

    def _continue(self, controls: dict, payload: str) -> None:
        """A chunk of a transmission: only m, and q, which goes for the rest."""
        first, chunks = self.loading
        chunks.append(payload)
        if "q" in controls:
            first = {**first, "q": controls["q"]}
        if controls.get("m"):
            self.loading = first, chunks
            return
        self.loading = None
        self._add(first, "".join(chunks))

    def _add(self, controls: dict, payload: str) -> None:
        """Transmit an image: keep it (unless it is only a query), and show it under a=T."""
        try:
            image = load(controls, payload)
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
            self.images[image_id] = _Stored(image, number)
            if number:
                self.numbers[number] = image_id
            self._trim(image_id)
        self._answer({**controls, "i": image_id}, "OK")
        if action == "T":
            self._put(controls, image_id, image)

    def _new_id(self) -> int:
        while self._next_id in self.images:
            self._next_id += 1
        return self._next_id

    def _trim(self, keep: int) -> None:
        """Over the quota, the oldest images go, those shown nowhere first."""
        used = sum(len(stored.image.rgba) for stored in self.images.values())
        oldest = sorted((self._shown(image_id), age, image_id) for age, image_id in enumerate(self.images))
        for _, _, image_id in oldest:
            if used <= self.quota:
                return
            if image_id != keep:
                used -= len(self.images[image_id].image.rgba)
                self._free(image_id)

    def _free(self, image_id: int) -> None:
        stored = self.images.pop(image_id, None)
        if stored is not None and self.numbers.get(stored.number) == image_id:
            del self.numbers[stored.number]

    def _forget(self, image_id: int) -> None:
        """Take an image and all its placements away."""
        for page in self.board.blitter.videos:
            page.remove([p for p in page.placements() if isinstance(p.name, KittyRef) and p.name.image == image_id])
        self._free(image_id)

    def _shown(self, image_id: int) -> bool:
        return any(
            isinstance(p.name, KittyRef) and p.name.image == image_id
            for page in self.board.blitter.videos
            for p in page.placements()
        )

    # --- display --- #

    def _put_command(self, controls: dict) -> None:
        """a=p: show an image kept by its id or number."""
        image_id, number = controls.get("i", 0), controls.get("I", 0)
        if not image_id and not number:
            return
        image_id = image_id or self.numbers.get(number, 0)
        stored = self.images.get(image_id)
        if stored is None:
            message = f"Put command refers to non-existent image with id: {controls.get('i', 0)} and number: {number}"
            self._answer(controls, f"ENOENT:{message}")
            return
        self._put(controls, image_id, stored.image)
        self._answer({**controls, "i": image_id}, "OK")

    def _put(self, controls: dict, image_id: int, image: Image) -> None:
        """Place an image at the cursor, and move the cursor past it unless C=1."""
        board, blitter, cursor = self.board, self.board.blitter, self.board.cursor
        cell_width, cell_height = self.cell()
        x, y = min(controls.get("x", 0), image.width), min(controls.get("y", 0), image.height)
        width = min(controls.get("w", 0) or image.width, image.width - x)
        height = min(controls.get("h", 0) or image.height, image.height - y)
        offset = min(controls.get("X", 0), cell_width - 1), min(controls.get("Y", 0), cell_height - 1)
        placement_id = controls.get("p", 0) if image_id else 0
        name = KittyRef(image_id, placement_id)
        if image_id and placement_id:  # the same image and placement ids: it moves
            for page in blitter.videos:
                page.remove([p for p in page.placements() if p.name == name])
        placement = Placement(
            image,
            cursor.x,
            (cell_width, cell_height),
            source=(x, y, width, height),
            offset=offset,
            size=_drawn(width, height, controls.get("c", 0), controls.get("r", 0), (cell_width, cell_height), offset),
            z=controls.get("z", 0),
            name=name,
        )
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

    # --- deletion --- #

    def _delete(self, controls: dict) -> None:
        """a=d: take the placements d names off the page; upper case frees images no longer shown."""
        what = controls.get("d", "a")
        page, cursor = self.board.blitter.current_page, self.board.cursor
        x, y, z = controls.get("x", 0), controls.get("y", 0), controls.get("z", 0)
        image_id, placement_id = controls.get("i", 0), controls.get("p", 0)
        if what in "nN":
            image_id = self.numbers.get(controls.get("I", 0), 0)

        def covers(placement: Placement, top: int, column: int | None, row: int | None) -> bool:
            across = column is None or placement.column <= column < placement.column + placement.columns
            return across and (row is None or top <= row < top + placement.rows)

        choose = {
            "a": lambda p, top: True,
            "i": lambda p, top: p.name.image == image_id and placement_id in (0, p.name.placement),
            "c": lambda p, top: covers(p, top, cursor.x, cursor.y),
            "p": lambda p, top: covers(p, top, x - 1, y - 1),
            "q": lambda p, top: covers(p, top, x - 1, y - 1) and p.z == z,
            "x": lambda p, top: covers(p, top, x - 1, None),
            "y": lambda p, top: covers(p, top, None, y - 1),
            "z": lambda p, top: p.z == z,
            "r": lambda p, top: x <= p.name.image <= y,
        }.get("i" if what in "nN" else what.lower())
        if choose is None:
            return  # f and F: animation frames
        chosen = [p for p, top in page.placements().items() if isinstance(p.name, KittyRef) and choose(p, top)]
        page.remove(chosen)
        if what.isupper():
            freed = {p.name.image for p in chosen}
            if what in "IN":
                freed.add(image_id)
            elif what == "R":
                freed.update(i for i in self.images if x <= i <= y)
            for gone in freed:
                if gone and not self._shown(gone):
                    self._free(gone)

    # --- answers --- #

    def _answer(self, controls: dict, message: str, keys: list[str] | None = None) -> None:
        """Answer a command that gave an id or a number, unless q quiets it: 1 the OKs, 2 everything."""
        ok, quiet = message == "OK", controls.get("q", 0)
        if quiet and (ok or quiet > 1):
            return
        named = [f"{key}={controls[key]}" for key in "iIp" if controls.get(key)]
        if not controls.get("i") and not controls.get("I"):
            return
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
