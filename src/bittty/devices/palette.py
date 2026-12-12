"""Palette device: owns the live colour palette and the OSC colour surface."""

from __future__ import annotations

import base64
import re
from dataclasses import replace
from typing import TYPE_CHECKING

from ..colour.specs import READERS
from ..operations import Operation, atoi
from ..options import KITTY_COLOURS, URXVT_CONTROLS, VTE_TERMPROPS, XTERM_SPECIAL_COLOURS
from ..colour.palette import INDEXED_ROLES, RGB, ROLES, SPECIAL_ROLES, Role, build_256, format_rgb
from ..parser.osc import DYNAMIC_COLORS
from .modes import CONTOUR_PALETTE_UPDATES
from .base import Device

if TYPE_CHECKING:
    from .board import Board


# urxvt's colours by OSC number (rxvt.h): the text's by its old numbers (Rxvt_restoreFG and BG),
# italic's, bold's, underline's, and the border's.
_URXVT_COLOURS = {39: "foreground", 49: "background", 704: "italic", 706: "bold", 707: "underline", 708: "border"}


def _vte_number(field: str) -> int | None:
    """StringTokeniser::number: decimal digits, to 65535."""
    return int(field) if field.isascii() and field.isdigit() and int(field) <= 0xFFFF else None


def _kitty_number(field: str) -> int | None:
    """Python's int(), as kitty's parse_color_set reads it."""
    try:
        return int(field)
    except ValueError:
        return None


def _tmux_number(field: str) -> int | None:
    """strtol, which input_osc_4 needs to end at the ;: none at all is 0."""
    return 0 if not field else int(field) if re.fullmatch(r"\s*[+-]?[0-9]+", field) else None


# How each terminal goes through OSC 4's number ; spec pairs (by Model.colour_specs): how it reads the
# number (None: not one), whether a number it has no colour for ends them or is passed by, whether a
# spec it cannot read does, and whether an odd number of fields is nothing at all.
_PAIRS = {
    "xlib": (atoi, True, True, False),  # xterm's misc.c, ChangeAnsiColorRequest
    "urxvt": (atoi, True, False, False),  # command.C, XTerm_Color; it reads every spec but an empty one
    "vte": (_vte_number, False, False, False),  # vteseq.cc, set_color
    "kitty": (_kitty_number, False, False, True),  # window.py, parse_color_set
    "tmux": (_tmux_number, True, False, False),  # input.c, input_osc_4
}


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
        self._urxvt = URXVT_CONTROLS in board.model.provides
        self._spec = READERS[board.model.colour_specs]
        self._pairs = _PAIRS[board.model.colour_specs]
        # The colours OSC 4 numbers: the table's, then xterm's special colours where it has them.
        self._numbered = 256 + len(SPECIAL_ROLES) * (XTERM_SPECIAL_COLOURS in board.model.provides)
        # The special colours that draw text with an attribute, the first that applies. xterm's
        # (xterm.h, MapToColorMode) draw text with no colours of its own, while enabled (OSC 6);
        # urxvt's (screen.C, scr_refresh) text in the default foreground on any background, once set.
        self.attribute_colours = (
            ("bold", "italic", "underline") if self._urxvt else ("blink", "bold", "underline", "italic")
        )
        self.attribute_on_any_background = self._urxvt
        self.reset()
        self.handlers = {
            # OSC 4 ; n ; spec [; n ; spec ...]: set or (spec == '?') query colours, the table's and
            # xterm's special colours from 256. OSC 5 the special colours alone, 0 bold, 1 underline,
            # 2 blink, 3 reverse, 4 italic. OSC 104 resets all colours, or just those listed.
            "OSC_SET_PALETTE": lambda op: self._change_colours(op, 0, 4),
            "OSC_RESET_PALETTE": lambda op: self._reset_colours(op.args[0], 0),
            "LINUX_PALETTE_SET": self.set_linux_palette,
            "LINUX_PALETTE_RESET": lambda op: self.reset(),
            "XTPUSHCOLORS": lambda op: [self.push_colors(slot) for slot in op.args[0] or (None,)],
            "XTPOPCOLORS": lambda op: [self.pop_colors(slot) for slot in op.args[0] or (None,)],
            "XTREPORTCOLORS": lambda op: self.board.reply(f"\x1b[?{self.depth};{self.deepest}#Q"),
            "OSC_SPECIAL_COLOR": lambda op: self._change_colours(op, 256, 5),
            "OSC_RESET_SPECIAL_COLOR": lambda op: self._reset_colours(op.args[0], 256),
        }
        if VTE_TERMPROPS not in board.model.provides:  # VTE's OSC 6 is the current file (termprops)
            self.handlers["OSC_SPECIAL_COLOR_ENABLE"] = lambda op: self.special_color_enable(op.args[1])
        if board.model.dynamic_colours:
            self.handlers["OSC_DYNAMIC_COLOR"] = self.dynamic_colors
            self.handlers["OSC_RESET_DYNAMIC_COLOR"] = lambda op: self.reset_dynamic_color(op.args[0])
        if self._urxvt:
            self.handlers["URXVT_COLOR"] = self.urxvt_colour
        if KITTY_COLOURS in board.model.provides:
            self.handlers["OSC_KITTY_COLOURS"] = lambda op: self.kitty_colours(op.args[0])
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
            self.board.kitty_graphics.repaint(table)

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
        return self.entry(color.value, partnered) if color.mode == "indexed" else color.value

    # --- changes --- #

    def reset(self) -> None:
        """Restore the model's default colours plus construction overrides (RIS)."""
        self.colors = list(self._default_colors)
        self.roles: dict[str, Role] = dict.fromkeys(ROLES)
        defaults = self._defaults
        self.roles |= {"foreground": defaults.foreground, "background": defaults.background}
        self.roles |= {"cursor": defaults.cursor, "bold": defaults.bold}
        self.enabled = {role: False for role in SPECIAL_ROLES} | {"bold": defaults.bold is not None}  # OSC 6
        if self._urxvt:  # its border is the background as it was set at start (init.C)
            self.roles["border"] = self.colour("background")
        # XTPUSHCOLORS / XTPOPCOLORS: xterm's ten slots, how deep the stack in them is, and the deepest it has been
        self.slots: list[tuple[list[RGB], dict] | None] = [None] * 10
        self.depth = self.deepest = 0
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

    # xterm's colours by number (misc.c): the 256 entries, then its special colours (OSC 5, 6).
    _COLOURS = 256 + len(SPECIAL_ROLES)

    def _get(self, number: int) -> RGB:
        """Colour `number` in xterm's numbering; a special colour not set is the text's, as xterm's
        resources default to it."""
        if number < 256:
            return self.colors[number]
        return self.colour(SPECIAL_ROLES[number - 256]) or self.foreground

    def _set(self, number: int, rgb: RGB) -> None:
        if number < 256:
            self.colors[number] = rgb
        else:
            self.roles[SPECIAL_ROLES[number - 256]] = rgb

    def _reset(self, number: int) -> None:
        """Back to the model's: a special colour only if the model has one (xterm 407 resets it to its
        resource, and leaves it as it is when the resource is not set)."""
        if number < 256:
            self.colors[number] = self._default_colors[number]
        elif SPECIAL_ROLES[number - 256] == "bold" and self._defaults.bold is not None:
            self.roles["bold"] = self._defaults.bold

    def _read(self, spec: str) -> RGB | None:
        """A colour spec, as the model reads it (colour_specs). urxvt's set_window_color first takes
        one that begins with a number up to 15 as that colour of the table, as it is now."""
        if self._urxvt and (alias := re.match(r"[0-9]+", spec)) and int(alias[0]) <= 15:
            return self.colors[int(alias[0])]
        return self._spec(spec)

    def _change_colours(self, operation: Operation, first: int, opcode: int) -> None:
        """OSC 4 (first 0) and OSC 5 (first 256): number ; spec pairs, each setting the colour, or
        with ? asking for it. A number it has no colour for, or a spec it cannot read, ends them or is
        passed by as the terminal does (_PAIRS): xterm 407 ends them at either, and reads OSC 4 ; x as
        entry 0."""
        number_of, bad_number_ends, bad_spec_ends, pairs_only = self._pairs
        fields = operation.args[0].split(";")
        if pairs_only and len(fields) % 2:
            return
        for field, spec in zip(fields[::2], fields[1::2]):
            number = number_of(field)
            if number is None or not 0 <= number < self._numbered - first:
                if bad_number_ends:
                    return
                continue
            if spec == "?":
                self.board.answer_osc(operation, f"{opcode};{number};{format_rgb(self._get(number + first))}")
                continue
            rgb = self._read(spec)
            if rgb is not None:
                self._set(number + first, rgb)
            elif bad_spec_ends:
                return

    def _reset_colours(self, data: str, first: int) -> None:
        """OSC 104 (first 0) and OSC 105 (first 256): the listed colours back to the model's, or with
        none listed every one, the special colours too (xterm 407). The first that is not a number
        ends them."""
        if not data:
            numbers = range(first, self._COLOURS)
        else:
            numbers = []
            for field in data.split(";"):
                if not (field.isascii() and field.isdigit()):
                    break
                numbers.append(int(field) + first)
        for number in numbers:
            if number < self._COLOURS:
                self._reset(number)

    def urxvt_colour(self, operation: Operation) -> None:
        """OSC 39 and 49, urxvt's old numbers for OSC 10 and 11, and 704, 706, 707 and 708, its
        italic, bold, underline and border colours (process_color_seq, set_window_color). A spec sets
        one, which draws its text from then on (attribute_colours); a number up to 15 sets it to that
        colour as it is now. ? asks: one never set answers with the zeroed pixel, which is not opaque,
        so as rgba."""
        number, spec = operation.args
        role = _URXVT_COLOURS[number]
        if spec == "?":
            rgb = self.colour(role)
            self.board.answer_osc(
                operation, f"{number};" + ("rgba:0000/0000/0000/0000" if rgb is None else format_rgb(rgb))
            )
            return
        rgb = self._read(spec)
        if rgb is not None:
            self.roles[role] = rgb
            if role in self.enabled:
                self.enabled[role] = True

    def special_color_enable(self, data: str) -> None:
        """OSC 6 and OSC 106 — which ; value pairs, each enabling (not 0) or disabling a special colour.

        As xterm 407's misc.c reads them: an empty field is 0, and the first that is not a
        number, or an empty last field, ends them (so iTerm2's OSC 6 ; 1 ; bg ; ... does nothing).
        """
        fields = data.split(";")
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

    def dynamic_colors(self, operation: Operation) -> None:
        """OSC 10-19 — set, or (spec == '?') query, dynamic colour number and the ones after it."""
        first, data = operation.args
        for number, spec in zip(range(first, 20), data.split(";")):
            if number not in self.board.model.dynamic_colours:
                return
            role = DYNAMIC_COLORS[number]
            if spec == "?":
                self.board.answer_osc(operation, f"{number};{format_rgb(self.colour(role))}")
                continue
            rgb = self._read(spec)
            if rgb is not None:
                self.roles[role] = rgb

    def reset_dynamic_color(self, number: int) -> None:
        """OSC 110-119 — unset a dynamic colour; the text colours return to the model's."""
        if number in self.board.model.dynamic_colours:
            self._default(DYNAMIC_COLORS[number], None)

    def push_colors(self, slot: int | None = None) -> None:
        """XTPUSHCOLORS — save the whole palette (256 entries and the roles) on top of the stack,
        or in slot 1-10, which makes the stack that deep. With ten on it a push does nothing
        (xterm 407's xtermPushColors, 0 the top of the stack but leaving it empty)."""
        index = self.depth if slot is None or slot <= 0 else slot - 1
        if index >= len(self.slots):
            return
        self.slots[index] = (list(self.colors), dict(self.roles))
        if slot is None:
            self.depth += 1
            self.deepest = max(self.deepest, self.depth)
        else:
            self.depth = slot

    def pop_colors(self, slot: int | None = None) -> None:
        """XTPOPCOLORS — restore the palette on top of the stack, or in slot 1-10, which stays
        there; the stack is left below it."""
        index = self.depth - 1 if slot is None or slot <= 0 else slot - 1
        if 0 <= index < len(self.slots) and self.slots[index] is not None:
            colors, roles = self.slots[index]
            self.colors, self.roles = list(colors), dict(roles)
            self.depth = index

    def _set_slot(self, slot, rgb: RGB) -> None:
        if slot in ROLES:
            self.roles[slot] = rgb
        elif isinstance(slot, int) and 0 <= slot < 256:
            self.colors[slot] = rgb

    # kitty's names for the roles OSC 21 sets and asks about.
    _KITTY_ROLES = {
        "foreground": "foreground",
        "background": "background",
        "selection_background": "highlight_background",
        "selection_foreground": "highlight_foreground",
        "cursor": "cursor",
        "cursor_text": "cursor_text",
    }

    def kitty_colours(self, data: str) -> None:
        """OSC 21 — kitty's colour control: key=value fields, a key a role's name or an entry's
        number. A value sets it (rgb: or #, an @alpha ignored); empty makes a role dynamic, drawn as
        it falls back (ROLES), and an entry its default; no = at all resets it; ? asks, and an unset
        role answers empty. A key bittty does not have is answered unknown=, the key in base64
        without padding (visual_bell and the transparent backgrounds among them, as bittty draws
        neither). The answer is OSC 21 with the asked and the unknown fields, in order."""
        answers = []
        for field in re.sub(r"[^ -~]", "", data).split(";"):
            key, equals, value = field.partition("=")
            if not key:
                continue
            role = self._KITTY_ROLES.get(key)
            number = int(key) if key.isascii() and key.isdigit() and int(key) < 256 else None
            if role is None and number is None:
                answers.append(f"unknown={base64.b64encode(key.encode()).decode().rstrip('=')}")
            elif value == "?" and equals:
                rgb = self.colors[number] if role is None else self._role_value(role)
                answers.append(f"{key}={'' if rgb is None else 'rgb:{:02x}/{:02x}/{:02x}'.format(*rgb)}")
            elif not equals:
                self._default(role, number)
            elif value:
                rgb = self._spec(value.partition("@")[0])
                if rgb is not None:
                    self._set_slot(role if role is not None else number, rgb)
            elif role is None or ROLES[role] is not None:
                self._default(role, number)
        if answers:
            self.board.reply(f"\x1b]21;{';'.join(answers)}\x1b\\")

    def _role_value(self, role: str) -> RGB | None:
        """A role's own colour, None when it is unset (it falls back)."""
        value = self.roles[role]
        return self.colors[value] if isinstance(value, int) else value

    def _default(self, role: str | None, number: int | None) -> None:
        if role is None:
            self.colors[number] = self._default_colors[number]
        else:
            self.roles[role] = getattr(self._defaults, role) if ROLES[role] is None else None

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
