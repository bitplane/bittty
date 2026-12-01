"""Palette device: owns the live colour palette and the OSC colour surface."""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING

from ..operations import Operation
from ..palette import RGB, PaletteDefaults, build_256, format_rgb, parse_color_spec
from ..parser.osc import DYNAMIC_COLORS
from .base import Device

if TYPE_CHECKING:
    from .board import Board

_SPECIALS = ("foreground", "background", "cursor")


class PaletteDevice(Device):
    """Holds the current 256-colour table plus fg/bg/cursor, and applies OSC colour ops."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self._defaults = board.model.palette
        self._default_colors = build_256(self._defaults.base16)
        # Colour-state version: bumped after every palette operation (and reset),
        # so chromes can key colour-conversion caches on it and invalidate cheaply.
        self.generation = 0
        self.reset()
        self.handlers = {
            "OSC_SET_PALETTE": self.set_palette,
            "OSC_DYNAMIC_COLOR": lambda op: self.dynamic_colors(*op.args),
            "OSC_RESET_DYNAMIC_COLOR": lambda op: self.reset_dynamic_color(op.args[0]),
            "OSC_RESET_PALETTE": self.reset_palette,
            "LINUX_PALETTE_SET": self.set_linux_palette,
            "LINUX_PALETTE_RESET": lambda op: self.reset(),
            "XTPUSHCOLORS": lambda op: self.push_colors(),
            "XTPOPCOLORS": lambda op: self.pop_colors(),
            "OSC_SPECIAL_COLOR": self.special_color,
            "OSC_SPECIAL_COLOR_ENABLE": self.special_color_enable,
            "OSC_RESET_SPECIAL_COLOR": lambda op: self.special_colors.clear(),
        }
        # Every handler bumps the generation; a query op over-bumps, which only
        # costs the chrome one spurious cache rebuild — never a stale colour.
        self.handlers = {name: self._counted(handler) for name, handler in self.handlers.items()}

    def _counted(self, handler):
        def run(operation: Operation) -> None:
            handler(operation)
            self.generation += 1

        return run

    def special_color(self, operation: Operation) -> None:
        """OSC 5 — set or (spec == '?') query a special colour (0=bold, 1=underline, …)."""
        index, _, spec = operation.args[0].partition(";")
        try:
            idx = int(index)
        except ValueError:
            return
        if spec == "?":
            rgb = self.special_colors.get(idx)
            if rgb is not None:
                self._respond(f"5;{idx};{format_rgb(rgb)}")
            return
        rgb = parse_color_spec(spec)
        if rgb is not None:
            self.special_colors[idx] = rgb

    def special_color_enable(self, operation: Operation) -> None:
        """OSC 6 — enable or disable a special colour."""
        index, _, value = operation.args[0].partition(";")
        try:
            self.special_color_enabled[int(index)] = value not in ("0", "")
        except ValueError:
            pass

    def reset(self) -> None:
        """Restore the model's default colours plus construction overrides (RIS)."""
        self.colors = list(self._default_colors)
        # The other dynamic colours (OSC 13-19); None reports the colour DYNAMIC_COLORS names.
        self.mouse_foreground: RGB | None = None
        self.mouse_background: RGB | None = None
        self.highlight_foreground: RGB | None = None
        self.highlight_background: RGB | None = None
        self.tek_foreground: RGB | None = None
        self.tek_background: RGB | None = None
        self.tek_cursor: RGB | None = None
        self.special_colors: dict[int, RGB] = {}  # OSC 5 special-role colours
        self.special_color_enabled: dict[int, bool] = {}  # OSC 6
        self.stack: deque[tuple] = deque(maxlen=10)  # XTPUSHCOLORS / XTPOPCOLORS, ten deep like xterm's
        self.draw_in(self._defaults)
        for slot, rgb in self.board.palette_overrides.items():
            self._set_slot(slot, rgb)

    def draw_in(self, colours: PaletteDefaults) -> None:
        """Draw text, bold text and the cursor in these colours: a VT340's come from its colour map.

        On such a terminal `colour_map` is the map and `inverse` its partners' colours, which
        blinking text shows in its other phase (reversed as reverse video says), and the cursor
        shows over text and images, an image's pixels painted as `image.repaint(inverse.colour_map)`.
        Elsewhere both are None, and the terminal blinks and draws its cursor its own way.
        """
        self.generation += 1
        self.foreground, self.background, self.cursor = colours.foreground, colours.background, colours.cursor
        self.colour_map, self.inverse = colours.colour_map, colours.inverse
        if colours.bold:
            self.special_colors[0], self.special_color_enabled[0] = colours.bold, True

    def dynamic_colors(self, number: int, data: str) -> None:
        """OSC 10-19 — set, or (spec == '?') query, dynamic colour number and the ones after it."""
        for number, spec in zip(range(number, 20), data.split(";")):
            slot, unset = DYNAMIC_COLORS[number]
            if spec == "?":
                self._respond(f"{number};{format_rgb(getattr(self, slot) or getattr(self, unset))}")
                continue
            rgb = parse_color_spec(spec)
            if rgb is not None:
                setattr(self, slot, rgb)

    def reset_dynamic_color(self, number: int) -> None:
        """OSC 110-119 — unset a dynamic colour; the text colours return to the model's."""
        slot, unset = DYNAMIC_COLORS[number]
        setattr(self, slot, None if unset else getattr(self._defaults, slot))

    def push_colors(self) -> None:
        """XTPUSHCOLORS — save the whole palette (256 entries plus fg/bg/cursor); the oldest of ten goes."""
        self.stack.append((list(self.colors), self.foreground, self.background, self.cursor))

    def pop_colors(self) -> None:
        """XTPOPCOLORS — restore the palette saved by the matching XTPUSHCOLORS."""
        if self.stack:
            colors, self.foreground, self.background, self.cursor = self.stack.pop()
            self.colors = list(colors)

    def _set_slot(self, slot, rgb: RGB) -> None:
        if slot in _SPECIALS:
            setattr(self, slot, rgb)
        elif isinstance(slot, int) and 0 <= slot < 256:
            self.colors[slot] = rgb

    def resolve(self, color) -> RGB | None:
        """Resolve a Style colour to concrete RGB. None means "use the default fg/bg"."""
        if color is None or color.mode == "default":
            return None
        if color.mode == "indexed":
            index = color.value
            return self.colors[index] if 0 <= index < 256 else None
        if color.mode == "rgb":
            return color.value
        return None

    def _respond(self, body: str) -> None:
        self.board.reply(f"\x1b]{body}\x07")

    def set_palette(self, operation: Operation) -> None:
        """OSC 4 ; n ; spec [; n ; spec ...] — set or (spec == '?') query palette entries."""
        fields = operation.args[0].split(";")
        for i in range(0, len(fields) - 1, 2):
            try:
                index = int(fields[i])
            except ValueError:
                continue
            if not 0 <= index < 256:
                continue
            spec = fields[i + 1]
            if spec == "?":
                self._respond(f"4;{index};{format_rgb(self.colors[index])}")
            else:
                rgb = parse_color_spec(spec)
                if rgb is not None:
                    self.colors[index] = rgb

    def reset_palette(self, operation: Operation) -> None:
        """OSC 104 — reset all palette entries, or just the listed indices."""
        data = operation.args[0].strip()
        if not data:
            self.colors = list(self._default_colors)
            return
        for field in data.split(";"):
            try:
                index = int(field)
            except ValueError:
                continue
            if 0 <= index < 256:
                self.colors[index] = self._default_colors[index]

    def set_linux_palette(self, operation: Operation) -> None:
        """ESC ] P nrrggbb — the linux console's own single-entry palette set."""
        payload = operation.args[0]
        if len(payload) != 7:
            return
        try:
            index = int(payload[0], 16)
            r, g, b = int(payload[1:3], 16), int(payload[3:5], 16), int(payload[5:7], 16)
        except ValueError:
            return
        self.colors[index] = (r, g, b)
