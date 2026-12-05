"""VTE's termprops (OSC 666): properties of the terminal that the child sets for the chrome to show.

VTE keeps a registry of named properties, each of a type (termpropsregistry.cc, VTE 0.84). OSC 666
takes a list of them, ``;`` between, each one of (vteseq.cc parse_termprop):

- ``name=value`` sets it. A value its type cannot read resets it.
- ``name!`` signals it, a property with no value, such as the shell's precmd.
- ``name`` resets a property that has a value; ``prefix.`` resets every one whose name begins so.
- ``name?`` is a query, of any name. VTE answers each OSC that has one with an empty OSC 666.

Only ST ends one: BEL-ended, the whole control is ignored. VTE's OSC 9 ; 4 progress sets two of
them, and RIS and DECSTR reset them all, signals included.

VTE tells its embedder what changed once it has read the output; here, after each control. The
shell's signals, which vte.sh sends from its prompt, are marks (bittty.marks): precmd the prompt,
preexec the output, and postexec, whose value is the exit status, the end. postexec is ephemeral:
told once, it is unset. Progress is ProgressChanged, and the rest TermpropChanged.

Not here: vte.cwd, vte.cwf and xterm.title, VTE's copies of OSC 7, OSC 6 and the title, which only
reset and query reach; vte.icon.image, which a sixel image of ID 65535 sets; the vte.ext names,
which an embedder installs; and the X11 colour names vte.icon.color takes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..constants import BEL
from ..marks import Mark
from ..options import VTE_TERMPROPS
from ..present import ProgressChanged, TermpropChanged
from .base import Device

if TYPE_CHECKING:
    from ..operations import Operation
    from .board import Board

_MAX_STRING = 1024  # Registry::k_max_string_len, in characters
_UINT64 = 1 << 64
_ESCAPES = {"n": "\n", "\\": "\\", "s": ";"}  # parse_string_escape: \s is the ; that would end the value


def _string(text: str) -> str | None:
    """parse_termprop_string: \\n, \\\\ and \\s escaped; any other escape is no string."""
    parts = re.split(r"\\(.?)", text)
    if any(escape not in _ESCAPES for escape in parts[1::2]):
        return None
    value = "".join(part if i % 2 == 0 else _ESCAPES[part] for i, part in enumerate(parts))
    return value if len(value) <= _MAX_STRING else None


def _integer(text: str, signed: bool) -> int | None:
    """parse_termprop_integral: fast_float's decimal, a minus sign only when signed, in 64 bits."""
    if not re.fullmatch(r"-?[0-9]+" if signed else r"[0-9]+", text):
        return None
    value = int(text)
    low, high = (-(_UINT64 >> 1), _UINT64 >> 1) if signed else (0, _UINT64)
    return value if low <= value < high else None


def _in_range(low: int, high: int, signed: bool = False) -> Callable[[str], int | None]:
    """parse_termprop_integral_range."""

    def parse(text: str) -> int | None:
        value = _integer(text, signed)
        return value if value is not None and low <= value <= high else None

    return parse


# --- colours: vte::color::parse_any, CSS's forms and then X11's --- #

_HEX = re.compile(r"#([0-9a-fA-F]+)")
_X11_RGB = re.compile(r"rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)")
_FLOAT = r" *([+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?) *"
_CHANNEL = _FLOAT + "(%?) *"
_CSS_FUNCTION = re.compile(rf"(rgba?|hsla?) *\({_CHANNEL},{_CHANNEL},{_CHANNEL}(?:,{_FLOAT})?\) *")


def _from_bits(value: int, bits: int, alpha: bool) -> tuple[float, float, float]:
    """color.hh from_bits: channels of bits each, the last alpha's if alpha, each widened to 16
    bits by repeating its own, as fractions."""
    if alpha:
        value >>= bits
    channels = []
    for shift in (2 * bits, bits, 0):
        channel, width = (value >> shift & (1 << bits) - 1) << 16 - bits, bits
        while width < 16:
            channel |= channel >> width
            width <<= 1
        channels.append(channel / 0xFFFF)
    return tuple(channels)


def _from_hex(digits: str, sizes: dict[int, tuple[int, bool]]) -> tuple[float, float, float] | None:
    size = sizes.get(len(digits))
    return None if size is None else _from_bits(int(digits, 16), *size)


def _hsl(hue: float, saturation: float, lightness: float) -> tuple[float, float, float] | None:
    """rgba_from_hsla, gtk's."""
    if saturation == 0:
        return (lightness, lightness, lightness)
    m2 = lightness * (1 + saturation) if lightness <= 0.5 else lightness + saturation - lightness * saturation
    m1 = 2 * lightness - m2
    if hue < -240 or hue > 360:
        hue = math.fmod(hue, 360)

    def channel(h: float) -> float:
        h = (h + 360) % 360 if not 0 <= h <= 360 else h
        if h < 60:
            return m1 + (m2 - m1) * h / 60
        if h < 180:
            return m2
        if h < 240:
            return m1 + (m2 - m1) * (240 - h) / 60
        return m1

    return (channel(hue + 120), channel(hue), channel(hue - 120))


def _css_function(match: re.Match) -> tuple[float, float, float] | None:
    """gtk's rgb(), rgba(), hsl() and hsla(): numbers, or percentages; alpha only in the a forms."""
    name, *fields = match.groups()
    if (fields[6] is not None) != name.endswith("a"):
        return None
    hsl = name.startswith("hsl")
    values = []
    for i in range(3):
        number, percent = float(fields[2 * i]), fields[2 * i + 1]
        if percent:
            values.append(min(max(number / 100, 0.0), 1.0))
        elif hsl and i == 0:
            values.append(min(max(math.fmod(number, 360) % 360 / 360, 0.0), 1.0))
        else:
            values.append(min(max(number / (100 if hsl else 255), 0.0), 1.0))
    return _hsl(values[0] * 360, values[1], values[2]) if hsl else tuple(values)


def _color(text: str) -> tuple[int, int, int] | None:
    """An RGB termprop: CSS's #rgb, #rgba, #rrggbb, #rrggbbaa and functions; then X11's #rrrgggbbb,
    #rrrrggggbbbb and rgb:r/g/b, each channel as many digits. Alpha is dropped."""
    channels = None
    if hexadecimal := _HEX.fullmatch(text):
        sizes = {3: (4, False), 4: (4, True), 6: (8, False), 8: (8, True), 9: (12, False), 12: (16, False)}
        channels = _from_hex(hexadecimal[1], sizes)
    elif function := _CSS_FUNCTION.fullmatch(text):
        channels = _css_function(function)
    elif (x11 := _X11_RGB.fullmatch(text)) and len(text) in (9, 12, 15, 18):
        bits = (len(text) - 6) // 3 * 4  # by the length alone: rgb:f/80/0 is none, rgb:f/fff/ff mangled
        red, green, blue = (int(part, 16) for part in x11.groups())
        channels = _from_bits(red << 2 * bits | green << bits | blue, bits, False)
    return None if channels is None else tuple(round(channel * 255) for channel in channels)


# The registry: name -> how its value is read (None: it has none, and is signalled), in VTE's
# order, which is the order changes are told in. Those OSC 666 cannot set are left out.
_REGISTRY: dict[str, Callable[[str], object] | None] = {
    "vte.container.name": _string,
    "vte.container.runtime": _string,
    "vte.container.uid": lambda text: _integer(text, signed=False),
    "vte.shell.precmd": None,
    "vte.shell.preexec": None,
    "vte.shell.postexec": lambda text: _integer(text, signed=False),
    "vte.progress.hint": _in_range(0, 4, signed=True),
    "vte.progress.value": _in_range(0, 100),
    "vte.icon.color": _color,
}
_EPHEMERAL = frozenset({"vte.shell.postexec"})
# The shell's signals as marks, in the order a prompt sees them: the last command ends, then the prompt.
_MARKS = {"vte.shell.postexec": "end", "vte.shell.precmd": "prompt", "vte.shell.preexec": "output"}
_PROGRESS = ("vte.progress.hint", "vte.progress.value")
_HINTS = ("none", "normal", "error", "indeterminate", "paused")  # VteProgressHint


def _conemu_number(field: str) -> int | None:
    """StringTokeniser::number: empty is -1; a decimal past 16 bits is none."""
    if not field:
        return -1
    return int(field) if field.isascii() and field.isdigit() and int(field) <= 0xFFFF else None


class TermpropDevice(Device):
    """VTE's termprops: what the child has set, and what it has changed since the chrome was told."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.values: dict[str, object] = {}  # those set
        self.dirty: set[str] = set()  # changed or signalled, not yet told
        self.progress = ("none", 0)  # as last told
        self.handlers = {}
        if VTE_TERMPROPS in board.model.provides:
            self.handlers = {"VTE_TERMPROP": self.termprop, "CONEMU_PROGRESS": self.conemu_progress}

    def termprop(self, operation: Operation) -> None:
        """OSC 666 ; termprop ; termprop ...: each set, signalled, reset or queried in turn."""
        if operation.raw.endswith(BEL):
            return
        queried = False
        for token in operation.args[0].split(";"):
            queried |= self._read(token)
        self._tell()
        if queried:  # reserved, VTE says: an empty answer, once
            self.board.answer_osc(operation, "666")

    def _read(self, token: str) -> bool:
        """One termprop of the list; whether it was a query."""
        split = re.search(r"[=?!]", token)
        name, operator, value = (
            (token, "", "") if split is None else (token[: split.start()], split[0], token[split.end() :])
        )
        known = name in _REGISTRY
        parse = _REGISTRY.get(name)
        if not operator:
            if known:
                self._reset(name)
            elif name.endswith("."):
                for each in _REGISTRY:
                    if each.startswith(name):
                        self._reset(each)
        elif operator == "=" and parse is not None:
            parsed = parse(value)
            if parsed is None:
                self._reset(name)
            else:
                self._set(name, parsed)
        elif operator == "!" and known and parse is None and not value:
            self.dirty.add(name)
        return operator == "?" and not value

    def _set(self, name: str, value: object) -> None:
        if self.values.get(name) != value:
            self.values[name] = value
            self.dirty.add(name)

    def _reset(self, name: str) -> None:
        if self.values.pop(name, None) is not None:
            self.dirty.add(name)

    def conemu_progress(self, operation: Operation) -> None:
        """OSC 9 ; 4 ; state ; percent, as conemu_extension sets the progress termprops: BEL ends
        none, a state that is no number is 0, and the percent is not bounded."""
        if operation.raw.endswith(BEL):
            return
        fields = operation.args
        state = _conemu_number(fields[0]) if fields else 0
        percent = _conemu_number(fields[1]) if len(fields) > 1 else 0
        state, percent = state or 0, (percent or 0) % _UINT64  # a uint64_t: -1 wraps
        if state == 0:
            self._reset("vte.progress.hint")
            self._reset("vte.progress.value")
        elif state in (1, 2, 3, 4):
            self._set("vte.progress.hint", state)
            self._set("vte.progress.value", 0 if state == 3 else percent)
        self._tell()

    def reset(self, hard: bool = True) -> None:
        """RIS and DECSTR reset every termprop, and take back a signal not yet told."""
        for name in _REGISTRY:
            self._reset(name)
        self.dirty -= {name for name, parse in _REGISTRY.items() if parse is None}
        self._tell()

    def _tell(self) -> None:
        """Tell the chrome what has changed: marks, progress, and the rest as they are now."""
        board = self.board
        for name, kind in _MARKS.items():
            if name in self.dirty:
                status = self.values.get(name)
                board.blitter.mark(Mark(kind, status=None if status is None else str(status)))
        for name in _REGISTRY:
            if name in self.dirty and name not in _MARKS and name not in _PROGRESS:
                board.present(TermpropChanged(name, self.values.get(name)))
        value = self.values.get("vte.progress.value")
        state = "none" if value is None else _HINTS[self.values.get("vte.progress.hint", 1)]
        progress = (state, 0 if state == "none" else value)
        if progress != self.progress:
            self.progress = progress
            board.present(ProgressChanged(*progress))
        for name in self.dirty & _EPHEMERAL:
            self.values.pop(name, None)
        self.dirty.clear()
