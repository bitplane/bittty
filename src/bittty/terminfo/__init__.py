"""terminfo: the database that tells a program what its terminal can do, and how to ask.

A program learns its terminal's name from TERM and looks it up in the terminfo database. Each
entry is a list of capabilities of three kinds: flags (``am``, the cursor wraps at the margin),
numbers (``colors#256``) and strings (``cup=\\E[%i%p1%d;%p2%dH``, how to move the cursor; ``kf1=\\EOP``,
what the F1 key sends). Before terminfo there was termcap, which named the same capabilities in
two letters (``cm`` for ``cup``, ``k1`` for ``kf1``); the old names live on.

The terminal can be asked too. XTGETTCAP is a program asking the terminal itself for an entry's
capabilities, which works across ssh where the database may not have the entry; XTSETTCAP tells
xterm which entry its function keys should follow.

This module reads terminfo source, the text form ``tic`` compiles and ``infocmp`` writes, and
carries the entries of bittty's models (``terminfo.src`` beside it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files

# A capability's value as the source writes it, ended by a comma that is not escaped.
_FIELD = re.compile(r"\s*((?:\\.|\^.|[^,\\^])*),", re.DOTALL)
_ESCAPES = {"E": "\x1b", "e": "\x1b", "n": "\n", "l": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "s": " "}
_ESCAPE = re.compile(r"\\([0-7]{3}|.)|\^(.)", re.DOTALL)


@dataclass(frozen=True)
class Entry:
    """One terminal's description: its names (the first is the one TERM gives, the last describes
    it), and its capabilities. Strings are kept as the source writes them; `string` decodes one."""

    names: tuple[str, ...]
    flags: frozenset[str] = frozenset()
    numbers: dict[str, int] = field(default_factory=dict)
    strings: dict[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.names[0]

    def string(self, capability: str) -> str | None:
        """A string capability as the terminal sends or receives it, or None if it has none."""
        written = self.strings.get(capability)
        return None if written is None else decode(written)


def decode(written: str) -> str:
    """A string capability's characters from its source form: ``\\E`` is ESC, ``^X`` is Ctrl-X
    (``^?`` DEL), ``\\nnn`` is octal, and ``\\0`` is 0x80, the null that does not end a string."""

    def character(match: re.Match) -> str:
        escaped, control = match.groups()
        if control is not None:
            return "\x7f" if control == "?" else chr(ord(control) & 0x1F)
        if len(escaped) == 3:
            return chr(int(escaped, 8) or 0x80)
        return "\x80" if escaped == "0" else _ESCAPES.get(escaped, escaped)

    return _ESCAPE.sub(character, written)


def parse(source: str) -> dict[str, Entry]:
    """Every entry in terminfo source, by each of its names but the description.

    The source is as ``infocmp`` writes it, each entry whole: no ``use=``. A line beginning ``#``
    is a comment; an entry's first line names it, the lines indented under it are its
    capabilities, each ended with a comma (``\\,`` is a comma within a string).
    """
    entries: dict[str, Entry] = {}
    for block in re.split(r"\n(?=\S)", "\n".join(line for line in source.splitlines() if not line.startswith("#"))):
        fields = _FIELD.findall(block)
        if not fields:
            continue
        names = tuple(fields[0].split("|"))
        flags, numbers, strings = set(), {}, {}
        for capability in fields[1:]:
            if "=" in capability:
                name, _, value = capability.partition("=")
                strings[name] = value
            elif "#" in capability:
                name, _, value = capability.partition("#")
                numbers[name] = int(value, 16 if value[:2] in ("0x", "0X") else 8 if value[:1] == "0" else 10)
            elif not capability.endswith("@"):
                flags.add(capability)
        entry = Entry(names, frozenset(flags), numbers, strings)
        entries.update(dict.fromkeys(names[:-1] if len(names) > 1 else names, entry))
    return entries


@cache
def _database() -> dict[str, Entry]:
    return parse(files(__package__).joinpath("terminfo.src").read_text(encoding="ascii"))


def lookup(name: str) -> Entry | None:
    """The entry bittty carries for a terminal name, or None."""
    return _database().get(name)


def _termcap_names() -> dict[str, str]:
    """termcap's name for each capability -> terminfo's; where ncurses gives one two meanings,
    the first, the standard capability, is kept."""
    names: dict[str, str] = {}
    for line in files(__package__).joinpath("termcap.txt").read_text(encoding="ascii").splitlines():
        if not line.startswith("#"):
            termcap, terminfo = line.split("\t")
            names.setdefault(termcap, terminfo)
    return names


TERMCAP = _termcap_names()
