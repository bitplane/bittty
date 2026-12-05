"""Style operation handler for the current board state."""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from typing import TYPE_CHECKING

from ..operations import Operation
from .. import linux_attributes
from ..style import Color, Style
from ..video import PLAIN
from .base import Device

if TYPE_CHECKING:
    from .board import Board

# XTPUSHSGR's items (xterm 407's PushSGR): the SGR that sets each attribute, 10 and 11 the old
# numbers for the colours.
_PUSHED_ITEMS = {
    1: ("bold",), 2: ("dim",), 3: ("italic",), 5: ("blink",), 7: ("reverse",), 8: ("conceal",), 9: ("strike",),
    10: ("fg",), 30: ("fg",), 11: ("bg",), 31: ("bg",),
}  # fmt: skip
# xterm keeps the double underline (21) apart from the others (4): item -> whether it is the double.
_UNDERLINES = {4: False, 21: True}
_UNDERLINE = ("underline", "underline_style", "underline_color")
# What a push of everything restores: the SGR attributes, not DECSCA's protection nor OSC 8's link.
_SGR_FIELDS = (
    "fg", "bg", "bold", "dim", "italic", "underline", "blink", "reverse", "conceal", "strike",
    "underline_style", "overline", "underline_color", "font", "fraktur", "framed", "encircled", "ideogram",
    "superscript", "subscript",
)  # fmt: skip
_SAVED_SGR = 10  # xterm's MAX_SAVED_SGR


@lru_cache(maxsize=1024)
def _bold_coloured(style: Style) -> Style:
    """Bold text as xterm's boldColors writes it: colours 0-7 of SGR 30-37 as 8-15 (setExtendedFG)."""
    fg = style.fg
    if not style.bold or fg is None or fg.mode != "indexed" or fg.value >= 8 or fg.by_number:
        return style
    return style.replace(fg=Color("indexed", fg.value + 8))


def _brightened(color: Color | None) -> Color | None:
    return Color("indexed", color.value + 8) if color and color.mode == "indexed" and color.value < 8 else color


@lru_cache(maxsize=1024)
def _intensity_coloured(style: Style) -> Style:
    """urxvt's intensityStyles: a bold foreground and a blinking background of 0-7, however chosen,
    as 8-15 (rxvt.h, fgcolor_of and bgcolor_of)."""
    return style.replace(
        fg=_brightened(style.fg) if style.bold else style.fg, bg=_brightened(style.bg) if style.blink else style.bg
    )


_BRIGHTENERS = {None: None, "xterm": _bold_coloured, "urxvt": _intensity_coloured}


def _restored(current: Style, saved: Style, items: tuple[int, ...] | None) -> dict:
    """The fields a pop takes back: every SGR field without items. An underline item takes the
    saved underline if it was of the item's kind, else takes away a current one of that kind."""
    if items is None:
        return {field: getattr(saved, field) for field in _SGR_FIELDS}
    changes = {field: getattr(saved, field) for item in items for field in _PUSHED_ITEMS.get(item, ())}
    for double in {_UNDERLINES[item] for item in items if item in _UNDERLINES}:
        if _underlined(saved, double):
            changes |= {field: getattr(saved, field) for field in _UNDERLINE}
        elif _underlined(current, double):
            changes |= {field: getattr(PLAIN, field) for field in _UNDERLINE}
    return changes


def _underlined(style: Style, double: bool) -> bool:
    return bool(style.underline) and (style.underline_style == "double") == double


class StyleDevice(Device):
    """Owns current style state and applies style operations."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.vga = board.model.vga_attributes  # the colours VGA text shows italic, underline and half-bright in
        self._brighten = _BRIGHTENERS[board.model.bold_colors]
        self.default = Style()  # ESC[8]: the attributes SGR 0 resets to
        self.current = Style()
        self.stack: list[tuple[Style, tuple[int, ...] | None]] = []  # XTPUSHSGR: each push's style and items
        self.pushed = 0  # how many pushes are not popped, the ones past ten among them
        self._monochrome = board.model.color_depth == "monochrome"
        self.handlers = {
            "SGR": self._handle_linux_sgr if self.vga else self._handle_sgr,
            "OSC_HYPERLINK": lambda op: self.set_hyperlink(*op.args),
            "DECSCA": lambda op: self.set_protected(op.args[0]),
            "SPA": lambda op: self.set_protected(1),  # start protected area
            "EPA": lambda op: self.set_protected(0),  # end protected area
            "XTPUSHSGR": lambda op: self.push_sgr(op.args[0]),
            "XTPOPSGR": lambda op: self.pop_sgr(),
        }

    @property
    def current(self) -> Style:
        """The attributes the host has set: what SGR changes and DECSC saves. The ink, which text is
        written in and DECRQSS reports, follows from them."""
        return self._current

    @current.setter
    def current(self, style: Style) -> None:
        self._current = style
        if self.vga:
            self.ink = linux_attributes.build_attr(style, self.default, self.vga)
        else:
            brighten = self._brighten
            self.ink = brighten(style) if brighten and (style.bold or style.blink) else style

    def set_attribute_color(self, attribute: str, index: int) -> None:
        """setterm 1 and 2: VGA text's underline or half-bright colour, one of 16; the ink changes at once."""
        if self.vga and 0 <= index < 16:
            self.vga = replace(self.vga, **{attribute: index})
            self.current = self._current

    def push_sgr(self, items: tuple[int | None, ...] = ()) -> None:
        """XTPUSHSGR — save the SGR attributes, for the pop to restore all of them or, with items,
        those (`_PUSHED_ITEMS`, `_UNDERLINES`). Ten are kept: one past them is counted, and its
        pop restores nothing (xterm 407's xtermPushSGR)."""
        if self.pushed < _SAVED_SGR:
            self.stack.append((self.current, None if items in ((), (None,)) else tuple(i or 0 for i in items)))
        self.pushed += 1

    def pop_sgr(self) -> None:
        """XTPOPSGR — restore what the matching XTPUSHSGR saved."""
        if self.pushed:
            self.pushed -= 1
            if self.pushed < _SAVED_SGR:
                saved, items = self.stack.pop()
                self.current = self.current.replace(**_restored(self.current, saved, items))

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
        # The current setter, inlined on the hot path.
        self._current = merged
        brighten = self._brighten
        self.ink = brighten(merged) if brighten and (merged.bold or merged.blink) else merged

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
        self.pushed = 0

    def background(self) -> Style:
        """What erasing paints: the active background colour and nothing else."""
        if self.vga:
            return linux_attributes.erase_style(self._current, self.default) or PLAIN
        bg = self._current.bg
        return Style(bg=bg) if bg is not None and bg.mode != "default" else PLAIN
