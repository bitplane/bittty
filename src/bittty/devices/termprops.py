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

vte.cwd, vte.cwf and xterm.title are what OSC 7, OSC 6 and the window title set, which OSC 666 can
reset and query but not set. OSC 7 and 6 take a file: URI that GLib's g_uri_parse reads; anything
else, or nothing, resets them. The working directory is told as CwdChanged and the title as
TitleChanged.

Not here: vte.icon.image, which only a sixel image of ID 65535 sets, and VTE draws none until its
embedder turns sixel on (enable-sixel, off by default); and the vte.ext names, which an embedder
installs, each of a type to read its value by.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..colour.specs import vte_parse_any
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


_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
_BAD_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _ip_literal(address: str) -> bool:
    """parse_ip_literal: what is between [ and ], an IPv6 address and any zone after a %25."""
    address, percent, zone = address.partition("%")
    if percent and not (zone.startswith("25") and len(zone) > 2):
        return False
    try:
        ipaddress.IPv6Address(address)
    except ValueError:
        return False
    return True


def _file_uri(text: str) -> bool:
    """Whether g_uri_parse, with G_URI_FLAGS_ENCODED, reads text as a URI whose scheme is file: its
    %-escapes, and an authority's host and port, are checked; nothing else is."""
    scheme = _SCHEME.match(text)
    if scheme is None or scheme[0].lower() != "file:" or _BAD_ESCAPE.search(text):
        return False
    rest = text[scheme.end() :]
    if not rest.startswith("//"):
        return True
    authority = re.match(r"[^/?#]*", rest[2:])[0]
    user, at, host = authority.partition("@")
    host = host if at else user
    if host.startswith("["):
        address, bracket, port = host[1:].partition("]")
        if not (bracket and _ip_literal(address) and port[:1] in ("", ":")):
            return False
        port = port[1:]
    else:
        port = host.partition(":")[2]
    return not port or port.isascii() and port.isdigit() and int(port) <= 0xFFFF


# The registry: name -> how its value is read (None: it has none, and is signalled), in VTE's
# order, which is the order changes are told in. vte.cwd, vte.cwf and xterm.title are read by OSC 7,
# OSC 6 and the title controls, not OSC 666.
_REGISTRY: dict[str, Callable[[str], object] | None] = {
    "vte.cwd": None,
    "vte.cwf": None,
    "xterm.title": None,
    "vte.container.name": _string,
    "vte.container.runtime": _string,
    "vte.container.uid": lambda text: _integer(text, signed=False),
    "vte.shell.precmd": None,
    "vte.shell.preexec": None,
    "vte.shell.postexec": lambda text: _integer(text, signed=False),
    "vte.progress.hint": _in_range(0, 4, signed=True),
    "vte.progress.value": _in_range(0, 100),
    "vte.icon.color": vte_parse_any,
}
_NO_OSC = frozenset({"vte.cwd", "vte.cwf", "xterm.title"})
_SIGNALS = frozenset(name for name, parse in _REGISTRY.items() if parse is None) - _NO_OSC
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
            self.handlers = {
                "VTE_TERMPROP": self.termprop,
                "CONEMU_PROGRESS": self.conemu_progress,
                "OSC_CWD": lambda op: self.uri("vte.cwd", op.args[0]),
                "OSC_SPECIAL_COLOR_ENABLE": lambda op: op.args[0] == 6 and self.uri("vte.cwf", op.args[1]),
            }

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
        elif operator == "!" and name in _SIGNALS and not value:
            self.dirty.add(name)
        return operator == "?" and not value

    def _set(self, name: str, value: object) -> None:
        if self.values.get(name) != value:
            self.values[name] = value
            self.dirty.add(name)

    def _reset(self, name: str) -> None:
        if name == "xterm.title":  # the title device keeps it
            self.board.title.untitle()
        elif self.values.pop(name, None) is not None:
            self.dirty.add(name)

    def uri(self, name: str, text: str) -> None:
        """OSC 7 and VTE's OSC 6 (set_termprop_uri): a file: URI sets the working directory or the
        current file; any other text, or none, resets it."""
        if not text:
            self._reset(name)
        elif self.values.get(name) != text:
            if _file_uri(text):
                self.values[name] = text
            else:
                self.values.pop(name, None)
            self.dirty.add(name)
        self._tell()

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
        self.dirty -= _SIGNALS
        self._tell()

    def _tell(self) -> None:
        """Tell the chrome what has changed: marks, progress, and the rest as they are now."""
        board = self.board
        for name, kind in _MARKS.items():
            if name in self.dirty:
                status = self.values.get(name)
                board.blitter.mark(Mark(kind, status=None if status is None else str(status)))
        if "vte.cwd" in self.dirty:
            board.console.set_cwd(self.values.get("vte.cwd") or "")
        for name in _REGISTRY:
            if name in self.dirty and name not in _MARKS and name not in _PROGRESS and name != "vte.cwd":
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
