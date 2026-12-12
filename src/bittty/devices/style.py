"""Style operation handler for the current board state."""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from typing import TYPE_CHECKING

from ..operations import Operation
from ..text import linux_attributes
from ..options import URXVT_CONTROLS
from ..style import Color, Style, parse_sgr_with_reset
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
_URXVT_ARGS = 32  # rxvt-unicode's ESC_ARGS: the parameters it keeps
# rxvt-unicode's renditions: each number to the attribute it sets (21 and 26 are bold and blink off).
_URXVT_RENDITIONS = {
    1: ("bold", True), 3: ("italic", True), 4: ("underline", True), 5: ("blink", True), 6: ("blink", True),
    7: ("reverse", True), 21: ("bold", False), 22: ("bold", False), 23: ("italic", False),
    24: ("underline", False), 25: ("blink", False), 26: ("blink", False), 27: ("reverse", False),
}  # fmt: skip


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
        self.protection = None  # whose rules the erases follow: "dec" after DECSCA, "iso" after SPA
        self.handlers = {
            "SGR": self._handle_sgr,
            "OSC_HYPERLINK": lambda op: self.set_hyperlink(*op.args),
            "DECSCA": lambda op: self.protect(op.args[0] == 1, "dec"),
            "SPA": lambda op: self.protect(True, "iso"),  # start protected area
            "EPA": lambda op: self.protect(False),  # end protected area
            "XTPUSHSGR": lambda op: self.push_sgr(op.args[0]),
            "XTPOPSGR": lambda op: self.pop_sgr(),
        }
        if self.vga:
            self.handlers["SGR"] = self._handle_linux_sgr
        elif URXVT_CONTROLS in board.model.provides:
            self.handlers["SGR"] = self._handle_urxvt_sgr
        elif board.model.renditions is not None:
            self.handlers["SGR"] = self._handle_dec_sgr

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
        style, reset, font = linux_attributes.parse_sgr(op.raw)
        if font is not None:
            self.board.charset.select_font(font)
        if style is not None or reset:
            self.apply_sgr(style, reset)

    def _handle_urxvt_sgr(self, op: Operation) -> None:
        """SGR as rxvt-unicode's process_sgr_mode reads it, from the control itself."""
        style, reset = _urxvt_sgr(op.raw)
        if style is not None or reset:
            self._handle_sgr(Operation("SGR", (style, reset), op.raw))

    def _handle_dec_sgr(self, op: Operation) -> None:
        """SGR as DEC's terminals have it: a parameter it lacks, or lacks at its DECSCL level, does nothing."""
        board = self.board
        levels = board.model.levels
        have = board.model.renditions
        if levels is not None:
            have = frozenset(p for p in have if levels.renditions.get(p, 61) <= board.conformance_level)
        style, reset = _dec_sgr(op.raw, have)
        if style is not None or reset:
            self._handle_sgr(Operation("SGR", (style, reset), op.raw))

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

    def protect(self, on: bool, rules: str | None = None) -> None:
        """Protect the characters written from now on, or stop. DECSCA (1 on, 0 or 2 off) and SPA
        set the same bit, but each chooses the rules every protected character is then erased by,
        "dec" or "iso" (xterm 407); EPA only stops."""
        self.current = self.current.replace(protected=True if on else None)
        if rules:
            self.protection = rules

    def reset(self) -> None:
        """Reset to the default style, clearing the ESC[8] default register and the SGR stack.

        The linux console's reset_terminal keeps its default (vc_def_color)."""
        if not self.vga:
            self.default = Style()
        self.current = Style()
        self.protection = None
        self.stack.clear()
        self.pushed = 0

    def reset_rendition(self) -> None:
        """DECALN's reset: the attributes go; the colours and DECSCA protection stay (xterm 407), and so
        does an OSC 8 link, which is no attribute."""
        current = self.current
        self.current = Style(
            fg=current.fg,
            bg=current.bg,
            underline_color=current.underline_color,
            hyperlink=current.hyperlink,
            hyperlink_id=current.hyperlink_id,
            protected=current.protected,
        )

    def background(self) -> Style:
        """What erasing paints: the active background colour and nothing else."""
        if self.vga:
            return linux_attributes.erase_style(self._current, self.default) or PLAIN
        bg = self._current.bg
        return Style(bg=bg) if bg is not None and bg.mode != "default" else PLAIN


@lru_cache(maxsize=1000)
def _dec_sgr(raw: str, have: frozenset[int]) -> tuple[Style | None, bool]:
    """The SGR's parameters a DEC terminal has, as (change, reset) like the board's SGR. An empty
    parameter is 0; one with a sub-parameter is none it has."""
    body = raw[2:-1] if raw.startswith("\x1b[") else raw[1:-1]
    kept = [p for p in body.split(";") if (int(p) if p.isdigit() else 0 if p == "" else -1) in have]
    return parse_sgr_with_reset(f"\x1b[{';'.join(kept)}m") if kept else (None, False)


@lru_cache(maxsize=1000)
def _urxvt_sgr(raw: str) -> tuple[Style | None, bool]:
    """rxvt-unicode 9.31's process_sgr_mode, as (change, reset) like the board's SGR.

    process_csi_seq keeps digits and ';' and skips every other byte, so 4:3 is 43; an empty
    parameter is 0, and none past the 32nd is kept. There is no faint, concealed, crossed-out or
    overlined text, nor underline styles or colours. A 38 or 48 without all its arguments is
    nothing, and they are read as parameters of their own. A colour number past 255 picks one
    of the slots it keeps 24-bit colours in, or the default; that changes nothing here.
    """
    body = raw[2:-1] if raw.startswith("\x1b[") else raw[1:-1]
    args = [int(digits or 0) for digits in "".join(c for c in body if c in "0123456789;").split(";")]
    args = args[:_URXVT_ARGS]
    change: dict = {}
    reset = False
    i = 0
    while i < len(args):
        p = args[i]
        if p == 0:
            change, reset = {}, True
        elif p in _URXVT_RENDITIONS:
            name, on = _URXVT_RENDITIONS[p]
            change[name] = on
        elif 30 <= p <= 37 or 90 <= p <= 97:
            change["fg"] = Color("indexed", p - 30 if p < 90 else p - 82)
        elif 40 <= p <= 47 or 100 <= p <= 107:
            change["bg"] = Color("indexed", p - 40 if p < 100 else p - 92)
        elif p in (39, 49):
            change["fg" if p == 39 else "bg"] = Color("default")
        elif p in (38, 48) and len(args) > i + 2 and args[i + 1] == 5:
            if args[i + 2] < 256:
                change["fg" if p == 38 else "bg"] = Color("indexed", args[i + 2], by_number=True)
            i += 2
        elif p in (38, 48) and len(args) > i + 4 and args[i + 1] == 2:
            change["fg" if p == 38 else "bg"] = Color("rgb", tuple(value & 0xFF for value in args[i + 2 : i + 5]))
            i += 4
        i += 1
    return (Style(**change) if change else None), reset
