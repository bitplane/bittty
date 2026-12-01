"""Palette device: owns the live colour palette and the OSC colour surface."""

from __future__ import annotations

from collections import deque
from dataclasses import replace
from typing import TYPE_CHECKING

from ..operations import Operation
from ..palette import INDEXED_ROLES, RGB, ROLES, SPECIAL_ROLES, Role, build_256, format_rgb, parse_color_spec
from ..parser.osc import DYNAMIC_COLORS
from .modes import CONTOUR_PALETTE_UPDATES
from .base import Device

if TYPE_CHECKING:
    from .board import Board


class PaletteDevice(Device):
    """The colours a terminal draws in: the 256-colour table (`colors`), and the roles text,
    the cursor and the rest are drawn in (`roles`, see `palette.ROLES`), each an entry of the
    table, a colour of its own, or unset. OSC colour sequences change and ask about both.

    A chrome asks for colours, not entries: `colour(role)`, `resolve(style colour)`, and
    `table()` for an image whose pixels are entries. Where the model has `partners`, as a
    VT340 does, each takes `partnered=True` for blinking text's other phase and the cursor.
    `generation` goes up with every change, and images of entries are painted again.
    """

    def __init__(self, board: Board) -> None:
        self.board = board
        self._defaults = board.model.palette
        self._default_colors = build_256(self._defaults.base16)
        self.partners = self._defaults.partners
        # Colour-state version: bumped after every palette operation (and reset),
        # so chromes can key colour-conversion caches on it and invalidate cheaply.
        self.generation = 0
        self._painted: list[RGB] | None = None  # the table images of entries were last painted from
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
            "OSC_RESET_SPECIAL_COLOR": lambda op: self._reset_special_colors(),
        }
        if CONTOUR_PALETTE_UPDATES in board.model.settable_modes:
            self.handlers["DSR_COLOUR_SCHEME"] = lambda op: self.report_scheme()
        # Every handler bumps the generation; a query op over-bumps, which only
        # costs the chrome one spurious cache rebuild — never a stale colour.
        self.handlers = {name: self._counted(handler) for name, handler in self.handlers.items()}

    def _counted(self, handler):
        def run(operation: Operation) -> None:
            handler(operation)
            self.changed()

        return run

    def changed(self) -> None:
        """After any change: a new generation, and the images of entries in the colours as they are."""
        self.generation += 1
        table = self.table()
        if table != self._painted:
            self._painted = table
            for page in self.board.blitter.videos:
                page.repaint(table)

    # --- what things are drawn in --- #

    def colour(self, role: str, partnered: bool = False) -> RGB | None:
        """The colour a role is drawn in, or None if neither it nor what it falls back to is set."""
        value = self.roles[role]
        if value is None:
            fallback = ROLES[role]
            return None if fallback is None else self.colour(fallback, partnered)
        return self.entry(value, partnered) if isinstance(value, int) else value

    def entry(self, index: int, partnered: bool = False) -> RGB:
        """An entry of the table's colour, or its partner's."""
        if partnered and self.partners and index < len(self.partners):
            index = self.partners[index]
        return self.colors[index]

    @property
    def foreground(self) -> RGB:
        return self.colour("foreground")

    @property
    def background(self) -> RGB:
        return self.colour("background")

    @property
    def cursor(self) -> RGB:
        return self.colour("cursor")

    def table(self, partnered: bool = False) -> list[RGB]:
        """The colours of an image's entries, kitty's indexed colour: 0 to 247 the table's, and
        248 to 255 the roles in INDEXED_ROLES. A VT340's images use the first 16, its colour map."""
        entries = [self.entry(index, partnered) for index in range(248)]
        return entries + [self.colour(role, partnered) for role in INDEXED_ROLES]

    def resolve(self, color, partnered: bool = False) -> RGB | None:
        """Resolve a Style colour to concrete RGB. None means "use the default fg/bg"."""
        if color is None or color.mode == "default":
            return None
        if color.mode == "indexed":
            return self.entry(color.value, partnered) if 0 <= color.value < 256 else None
        if color.mode == "rgb":
            return color.value
        return None

    # --- changes --- #

    def reset(self) -> None:
        """Restore the model's default colours plus construction overrides (RIS)."""
        self.colors = list(self._default_colors)
        self.roles: dict[str, Role] = dict.fromkeys(ROLES)
        defaults = self._defaults
        self.roles |= {"foreground": defaults.foreground, "background": defaults.background}
        self.roles |= {"cursor": defaults.cursor, "bold": defaults.bold}
        self.enabled = {role: False for role in SPECIAL_ROLES} | {"bold": defaults.bold is not None}  # OSC 6
        self.stack: deque[tuple] = deque(maxlen=10)  # XTPUSHCOLORS / XTPOPCOLORS, ten deep like xterm's
        for slot, rgb in self.board.palette_overrides.items():
            self._set_slot(slot, rgb)
        self.changed()

    def adopt(self, colours: dict[int | str, RGB]) -> None:
        """Take these as the colours the terminal starts with, and goes back to when reset: the
        venue's, for a model whose colours are settings. Entries by number, roles by name."""
        for key, rgb in colours.items():
            if isinstance(key, int):
                self._default_colors[key] = self.colors[key] = rgb
            else:
                self._defaults = replace(self._defaults, **{key: rgb})
                self.roles[key] = rgb
        self.changed()
        if self.board.modes.palette_updates:  # mode 2031: the terminal's own colours changed
            self.report_scheme()

    @property
    def dark(self) -> bool:
        """Whether the terminal's own colours, not the child's changes to them, are dark: its
        default background darker than its default foreground."""

        def luminance(role: str) -> float:
            value = getattr(self._defaults, role)
            r, g, b = self._default_colors[value] if isinstance(value, int) else value
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        return luminance("background") < luminance("foreground")

    def report_scheme(self) -> None:
        """CSI ? 997 ; 1 n for dark, 2 for light (Contour's color-palette-update-notifications)."""
        self.board.reply(f"\x1b[?997;{1 if self.dark else 2}n")

    def set_entries(self, colours: list[RGB], start: int = 0) -> None:
        """Change entries of the table, from start: a VT340's images change its colour map."""
        self.colors[start : start + len(colours)] = colours
        self.changed()

    def _reset_special_colors(self) -> None:
        """OSC 105: the special colours back to the model's."""
        for role in SPECIAL_ROLES:
            self.roles[role] = self._defaults.bold if role == "bold" else None

    def special_color(self, operation: Operation) -> None:
        """OSC 5 — set or (spec == '?') query a special colour (0=bold, 1=underline, …)."""
        index, _, spec = operation.args[0].partition(";")
        if not index.isdigit() or int(index) >= len(SPECIAL_ROLES):
            return
        role = SPECIAL_ROLES[int(index)]
        if spec == "?":
            rgb = self.colour(role)
            if rgb is not None:
                self._respond(f"5;{index};{format_rgb(rgb)}")
            return
        rgb = parse_color_spec(spec)
        if rgb is not None:
            self.roles[role] = rgb

    def special_color_enable(self, operation: Operation) -> None:
        """OSC 6 — which ; value pairs, each enabling (not 0) or disabling a special colour.

        As xterm 407's misc.c reads them: an empty field is 0, and the first that is not a
        number, or an empty last field, ends them (so iTerm2's OSC 6 ; 1 ; bg ; ... does nothing).
        """
        fields = operation.args[0].split(";")
        numbers = []
        for n, field in enumerate(fields):
            if field.isascii() and field.isdigit():
                numbers.append(int(field))
            elif field or n == len(fields) - 1:
                break
            else:
                numbers.append(0)
        for which, value in zip(numbers[::2], numbers[1::2]):
            if which < len(SPECIAL_ROLES):
                self.enabled[SPECIAL_ROLES[which]] = value != 0

    def dynamic_colors(self, number: int, data: str) -> None:
        """OSC 10-19 — set, or (spec == '?') query, dynamic colour number and the ones after it."""
        for number, spec in zip(range(number, 20), data.split(";")):
            role = DYNAMIC_COLORS[number]
            if spec == "?":
                self._respond(f"{number};{format_rgb(self.colour(role))}")
                continue
            rgb = parse_color_spec(spec)
            if rgb is not None:
                self.roles[role] = rgb

    def reset_dynamic_color(self, number: int) -> None:
        """OSC 110-119 — unset a dynamic colour; the text colours return to the model's."""
        role = DYNAMIC_COLORS[number]
        self.roles[role] = getattr(self._defaults, role) if ROLES[role] is None else None

    def push_colors(self) -> None:
        """XTPUSHCOLORS — save the whole palette (256 entries and the roles); the oldest of ten goes."""
        self.stack.append((list(self.colors), dict(self.roles)))

    def pop_colors(self) -> None:
        """XTPOPCOLORS — restore the palette saved by the matching XTPUSHCOLORS."""
        if self.stack:
            colors, roles = self.stack.pop()
            self.colors, self.roles = list(colors), dict(roles)

    def _set_slot(self, slot, rgb: RGB) -> None:
        if slot in ROLES:
            self.roles[slot] = rgb
        elif isinstance(slot, int) and 0 <= slot < 256:
            self.colors[slot] = rgb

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
