"""Style operation handler for the current board state."""

from __future__ import annotations

from collections import deque
from dataclasses import replace
from typing import TYPE_CHECKING

from ..operations import Operation
from .. import linux_attributes
from ..style import Style
from ..video import PLAIN
from .base import Device

if TYPE_CHECKING:
    from .board import Board


class StyleDevice(Device):
    """Owns current style state and applies style operations."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.vga = board.model.vga_attributes  # the colours VGA text shows italic, underline and half-bright in
        self.default = Style()  # ESC[8]: the attributes SGR 0 resets to
        self.current = Style()
        self.stack: deque[Style] = deque(maxlen=10)  # XTPUSHSGR / XTPOPSGR; xterm: "limited to 10 levels"
        self._monochrome = board.model.color_depth == "monochrome"
        self.handlers = {
            "SGR": self._handle_linux_sgr if self.vga else self._handle_sgr,
            "OSC_HYPERLINK": lambda op: self.set_hyperlink(*op.args),
            "DECSCA": lambda op: self.set_protected(op.args[0]),
            "SPA": lambda op: self.set_protected(1),  # start protected area
            "EPA": lambda op: self.set_protected(0),  # end protected area
            "XTPUSHSGR": lambda op: self.push_sgr(),
            "XTPOPSGR": lambda op: self.pop_sgr(),
        }

    @property
    def current(self) -> Style:
        """The attributes the host has set: what SGR changes, DECSC saves and DECRQSS reports."""
        return self._current

    @current.setter
    def current(self, style: Style) -> None:
        self._current = style
        self.ink = linux_attributes.build_attr(style, self.default, self.vga) if self.vga else style

    def set_attribute_color(self, attribute: str, index: int) -> None:
        """setterm 1 and 2: VGA text's underline or half-bright colour, one of 16; the ink changes at once."""
        if self.vga and 0 <= index < 16:
            self.vga = replace(self.vga, **{attribute: index})
            self.current = self._current

    def push_sgr(self) -> None:
        """XTPUSHSGR — save the current SGR attributes; the oldest of ten goes."""
        self.stack.append(self.current)

    def pop_sgr(self) -> None:
        """XTPOPSGR — restore the SGR attributes saved by the matching XTPUSHSGR."""
        if self.stack:
            self.current = self.stack.pop()

    def apply_sgr(self, style: Style | None, reset: bool = False) -> None:
        """Apply an SGR style update (API/testing surface over the hot handler)."""
        self._handle_sgr(Operation("SGR", (style, reset)))
        self.current = self._current  # the hot handler leaves VGA text's ink to the setter

    def _handle_linux_sgr(self, op: Operation) -> None:
        """SGR as the linux console's csi_m reads it, from the control itself."""
        style, reset = linux_attributes.parse_sgr(op.raw)
        if style is not None or reset:
            self.apply_sgr(style, reset)

    def _handle_sgr(self, op: Operation) -> None:
        """Apply an SGR operation; a monochrome terminal drops colour attributes.

        reset means "clear, then apply style" — ESC[0;31m arrives as (red, reset=True),
        and a pure ESC[0m as (None, True). This is the per-styled-cell hot path,
        so the registry points here directly: one frame, no lambda unpacking hop.
        """
        style, reset = op.args
        if reset:
            # SGR 0 resets to the default attributes but keeps the active hyperlink/protection.
            # No active link/protection (the common case) -> reuse the shared default, no rebuild.
            current = self._current
            if current.hyperlink is None and current.protected is None:
                merged = self.default
            else:
                merged = self.default.replace(hyperlink=current.hyperlink, protected=current.protected)
            if style is not None:  # attributes following the reset token
                merged = merged.merge(style)
        else:
            # merge() already preserves hyperlink/protected — SGR never sets them — so no
            # extra rebuild is needed on the hot per-cell path.
            merged = self._current.merge(style)
        if self._monochrome:
            merged = merged.replace(fg=None, bg=None)
        self._current = self.ink = merged  # the current setter, inlined on the hot path

    def set_default(self) -> None:
        """ESC [ 8 ] — make the current attributes the default (the SGR 0 target).

        The linux console keeps the attribute byte as written, its colours and blink bit, and
        turns every attribute off (vt.c default_attr)."""
        if self.vga:
            self.default = linux_attributes.default_of(self.ink)
            self.current = Style()
        else:
            self.default = self.current

    def set_hyperlink(self, uri: str, link_id: str = "") -> None:
        """OSC 8 — start (non-empty URI) or end (empty) the active hyperlink.

        The id= param groups link segments a layout has split (wrapped lines,
        columns); the chrome uses it to hover them as one link.
        """
        self.current = self.current.replace(
            hyperlink=uri or None,
            hyperlink_id=(link_id or None) if uri else None,
        )

    def set_protected(self, mode: int) -> None:
        """DECSCA — 1 protects subsequent characters from selective erase; 0/2 clears it."""
        self.current = self.current.replace(protected=True if mode == 1 else None)

    def reset(self) -> None:
        """Reset to the default style, clearing the ESC[8] default register and the SGR stack.

        The linux console's reset_terminal keeps its default (vc_def_color)."""
        if not self.vga:
            self.default = Style()
        self.current = Style()
        self.stack.clear()

    def background(self) -> Style:
        """What erasing paints: the active background colour and nothing else."""
        if self.vga:
            return linux_attributes.erase_style(self._current, self.default) or PLAIN
        bg = self._current.bg
        return Style(bg=bg) if bg is not None and bg.mode != "default" else PLAIN
