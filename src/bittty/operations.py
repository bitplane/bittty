"""Parser operation model."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from . import constants


@dataclass(frozen=True)
class Operation:
    """A parsed terminal operation."""

    name: str
    args: tuple[Any, ...] = field(default_factory=tuple)
    raw: str = ""


@dataclass(frozen=True)
class StringReceiver:
    """Where a control string's data goes as it arrives, rather than all at once at its end.

    DEC's parser names the three steps: the string's header *hooks* a function (a handler
    given the operation the header names returns one of these, or None to ignore the data),
    each piece of data is *put* to it, and the string's end *unhooks* it. `cancelled` says
    the string was ended by CAN, SUB or an ESC that was not ST, rather than by ST or BEL.
    Data that is never kept whole has no size limit.
    """

    put: Callable[[str], None]
    unhook: Callable[[bool], None]


def param(params, index=0, default=None):
    """The index-th CSI parameter, or default when it is missing or empty."""
    return params[index] if len(params) > index and params[index] is not None else default


def param_count(params, index=0):
    """A count or selector parameter: missing, empty or zero means one (xterm)."""
    return param(params, index) or 1


def atoi(text: str) -> int:
    """C's atoi, as terminals read a number from a string's text: the number it starts with, after
    spaces and a sign; 0 when there is none."""
    match = re.match(r"\s*([+-]?[0-9]+)", text)
    return int(match[1]) if match else 0


class OperationSink(Protocol):
    """What the parser drives: the board, or anything with the same four parts."""

    # operation name -> handler, called directly; a handler of a hooked string returns its receiver
    registry: dict[str, Callable[[Operation], StringReceiver | None]]
    blitter: Any  # its last_printed_char, REP's memory, is cleared by every token but text

    def print_text(self, text: str) -> None:
        """Take a run of printable text."""

    def handle_operation(self, operation: Operation) -> StringReceiver | None:
        """Take an operation no registry handler claims."""


CONTROL_NAMES = {
    constants.ENQ: "C0_ENQ",
    constants.BEL: "C0_BEL",
    constants.BS: "C0_BS",
    constants.HT: "C0_HT",
    constants.LF: "C0_LF",
    constants.VT: "C0_VT",
    constants.FF: "C0_FF",
    constants.CR: "C0_CR",
    constants.SO: "C0_SO",
    constants.SI: "C0_SI",
    constants.DEL: "C0_DEL",
}


def control_name(ch: str) -> str:
    """Return a stable operation name for a C0 control character."""
    return CONTROL_NAMES.get(ch, f"C0_{ord(ch):02X}")
