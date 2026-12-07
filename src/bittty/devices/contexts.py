"""systemd's hierarchical contexts: OSC 3008, the UAPI Group's spec UAPI.15.

Control of a terminal passes down a chain: a shell runs a command, which may be run0 taking root,
which may start a container with its own shell. Each link can say so. OSC 3008 ; start=ID opens a
context, with fields saying what it is (type=shell, command, elevate, container, ...) and where
(user, hostname, cwd, the command line); it becomes the active one, and the one before it its
parent. OSC 3008 ; end=ID closes it, a command's with how it ended (exit=, status=, signal=).
systemd's run0, nspawn, vmspawn and machinectl send them, and its profile script gives bash's
prompt and each command one.

The board keeps the open contexts, outermost first, and marks each start and end on the row it
was made on (bittty.marks), so the terminal (chrome) can tell who wrote any row, on the page or
in scrollback. What to do with that (tint what root wrote, a breadcrumb of the nesting, jump
between commands, mark a failure) is the chrome's.

The spec leaves some of it open; here:
- Ending a context ends the ones inside it first, innermost first, each marked; so does starting
  one again (the spec's update), and the line hanging up ends them all. Every start has its end.
- An end for a context not open does nothing, nor does a start past 64 deep (the spec's own
  rule: keep the earlier ones).
- A reset (RIS, DECSTR) leaves them, as the spec asks, so a program cannot hide who is above it.
- BEL ends one as well as ST: systemd sends ST, and the spec asks for leniency.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..marks import Mark
from .base import Device

if TYPE_CHECKING:
    from .board import Board

DEPTH = 64  # the spec leaves it to the terminal; each context's fields are bounded


class ContextDevice(Device):
    """The open contexts, and the marks of their starts and ends."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.open: list[Mark] = []  # each context's start, outermost first
        self.handlers = {"OSC_CONTEXT": lambda op: self.signal(*op.args)}

    def signal(self, command: str, identifier: str, fields: tuple[tuple[str, str], ...]) -> None:
        """A start or an end, with its fields."""
        index = next((index for index, mark in enumerate(self.open) if mark.option("id") == identifier), None)
        if command == "end":
            if index is not None:
                self._close(index, fields)
            return
        if index is None and len(self.open) >= DEPTH:
            return
        mark = Mark("context", (("id", identifier), *fields))
        if index is None:
            self.open.append(mark)
        else:  # started again: what was inside it ends, and its fields are these
            self._close(index + 1)
            self.open[index] = mark
        self.board.blitter.mark(mark)

    def hang_up(self) -> None:
        """The line dropped: every context ends with it."""
        self._close(0)

    def _close(self, index: int, fields: tuple[tuple[str, str], ...] = ()) -> None:
        """End the contexts from index in, innermost first; the one at index with the fields given."""
        while len(self.open) > index:
            start = self.open.pop()
            given = fields if len(self.open) == index else ()
            status = dict(given).get("status")
            self.board.blitter.mark(Mark("context end", (("id", start.option("id")), *given), status=status))
