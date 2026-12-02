"""Capability probing for the stdio terminal.

Ask the real outer terminal what it can do, then hand a TerminalCaps up to the
board. Uses a DA1-terminated handshake: fire all the queries plus a Primary DA
request, then read until the (universally answered) DA reply arrives, so optional
queries that go unanswered never make us hang. Non-tty or timeout ⇒ env/config
caps only.

The probe measures colour and geometry facts plus the outer terminal's ambiguous-width
and grapheme-clustering behaviour. The board uses the latter two to keep its cell grid
aligned with the destination.
"""

from __future__ import annotations

import os
import re
import select
import time
from dataclasses import replace

from ..caps import MODE_STATES, TerminalCaps

# The replies to the startup queries, which are consumed wherever they arrive: here during
# the handshake, and in the stdio terminal's input after it (a late or repeated answer).
REPLIES = {
    "colour": r"\x1b\](4;[0-9]+|1[012]);([^\x07\x1b]*)(?:\x07|\x9c|\x1b\\)",  # OSC 4 ; n ; rgb:R/G/B, OSC 10-12
    "cell": r"\x1b\[6;([0-9]+);([0-9]+)t",  # cell size in pixels, height;width (CSI 16 t)
    "window": r"\x1b\[4;([0-9]+);([0-9]+)t",  # window size in pixels, height;width (CSI 14 t)
    "screen": r"\x1b\[5;([0-9]+);([0-9]+)t",  # the display's size in pixels, height;width (CSI 15 t)
    "cursor": r"\x1b\[([0-9]+);([0-9]+)R",  # CPR row;column, around the measured text
    "grapheme_mode": r"\x1b\[\?2027;([0-4])\$y",  # DECRPM for the Unicode Core mode
    "keyboard": r"\x1b\[\?([0-9]{1,10})u",  # the Kitty keyboard flags in force
    "scheme": r"\x1b\[\?997;[12]n",  # its colours changed, dark or light (mode 2031)
    "da1": r"\x1b\[\?[0-9;]*c",  # Primary DA: the handshake terminator
}
REPLY = re.compile("|".join(REPLIES.values()))
_COLOUR, _CELL, _WINDOW, _SCREEN, _CPR, _GRAPHEME_MODE, _KEYBOARD, _SCHEME, _DA1 = map(re.compile, REPLIES.values())
_ROLES = {"10": "foreground", "11": "background", "12": "cursor"}
_RGB = re.compile(r"rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)")
# Only the replies are consumed. Other bytes (including partial UTF-8 after the final DA)
# belong to the input decoder unchanged, and a paste is not searched for replies.
_PROBE_PARTS = re.compile(rb"\x1b\[20[01]~|" + REPLY.pattern.encode())


def _split_probe(raw: bytes) -> tuple[bytes, bytes]:
    """Separate query replies from typing without interpreting pasted contents."""
    replies, typed = [], []
    pasting = False
    position = 0
    for match in _PROBE_PARTS.finditer(raw):
        typed.append(raw[position : match.start()])
        part = match.group()
        if part == b"\x1b[200~":
            pasting = True
            typed.append(part)
        elif part == b"\x1b[201~":
            pasting = False
            typed.append(part)
        elif pasting:
            typed.append(part)
        else:
            replies.append(part)
        position = match.end()
    typed.append(raw[position:])
    return b"".join(replies), b"".join(typed)


# Measure U+00A7 SECTION SIGN (East Asian Width=A), then a complex ZWJ emoji
# whose grapheme width is 2 but whose legacy codepoint widths sum to more.
# Each measurement uses the already-cleared startup screen and cleans up after
# itself. Primary DA remains last so its reply terminates the handshake.
_WIDTH_QUERY = "\0337\033[1;1H\033[6n§\033[6n\033[1;1H\033[2K\0338"
_GRAPHEME_SAMPLE = "⛓️‍💥"
_GRAPHEME_WIDTH_QUERY = f"\0337\033[1;1H\033[6n{_GRAPHEME_SAMPLE}\033[6n\033[1;1H\033[2K\0338"
# The venue's colours: its ANSI 16, then its text's and cursor's.
COLOUR_QUERY = "\033]4;" + ";".join(f"{n};?" for n in range(16)) + "\007\033]10;?\007\033]11;?\007\033]12;?\007"
PROBE_QUERY = _WIDTH_QUERY + _GRAPHEME_WIDTH_QUERY + COLOUR_QUERY + "\033[16t\033[14t\033[15t\033[?2027$p\033[?u\033[c"


def color_depth_from_env(env) -> str:
    """Best-effort colour depth from COLORTERM / TERM (no query exists for this)."""
    if env.get("COLORTERM", "") in ("truecolor", "24bit"):
        return "truecolor"
    term = env.get("TERM", "")
    if "256color" in term:
        return "256"
    if term in ("", "dumb"):
        return "unknown"
    return "16"


def _high_byte(hex_channel: str) -> int:
    """The 8-bit value of a terminal colour channel reported as 1-4 hex digits."""
    return int(hex_channel[:2].ljust(2, "0"), 16)


def _cursor_delta(positions: list[tuple[int, int]], offset: int) -> int | None:
    """Measured cursor advance for one before/after CPR pair."""
    if len(positions) < offset + 2:
        return None
    (before_row, before_col), (after_row, after_col) = positions[offset : offset + 2]
    if before_row != after_row:
        return None
    return after_col - before_col


def parse_colours(buf: str) -> tuple[tuple[int | str, tuple[int, int, int]], ...]:
    """The colours in replies to COLOUR_QUERY: (entry or role, RGB) pairs, as TerminalCaps.colours has them."""
    colours = []
    for m in _COLOUR.finditer(buf):
        if (rgb := _RGB.fullmatch(m.group(2))) is not None:
            key = int(m.group(1)[2:]) if m.group(1).startswith("4;") else _ROLES[m.group(1)]
            colours.append((key, (_high_byte(rgb.group(1)), _high_byte(rgb.group(2)), _high_byte(rgb.group(3)))))
    return tuple(colours)


def parse_probe_replies(buf: str, env) -> TerminalCaps:
    """Build TerminalCaps from a probe-reply buffer, unioned with env (probe wins)."""
    cell_px = None
    if (m := _CELL.search(buf)) is not None:  # reply is height;width
        cell_px = (int(m.group(2)), int(m.group(1)))
    window_px = None
    if (m := _WINDOW.search(buf)) is not None:
        window_px = (int(m.group(2)), int(m.group(1)))
    screen_px = (int(m.group(2)), int(m.group(1))) if (m := _SCREEN.search(buf)) is not None else None
    ambiguous_width = None
    positions = [(int(m.group(1)), int(m.group(2))) for m in _CPR.finditer(buf)]
    if (delta := _cursor_delta(positions, 0)) in (1, 2):
        ambiguous_width = delta
    grapheme_width = _cursor_delta(positions, 2)
    grapheme_mode = MODE_STATES[int(m.group(1))] if (m := _GRAPHEME_MODE.search(buf)) else None
    if grapheme_mode in (None, "unsupported") and grapheme_width == 2:
        # tmux and similar intermediaries may implement always-on grapheme
        # clustering without implementing mode 2027 itself.
        grapheme_mode = "permanently-set"
    return TerminalCaps(
        color_depth=color_depth_from_env(env),
        cell_px=cell_px,
        window_px=window_px,
        screen_px=screen_px,
        colours=parse_colours(buf),
        ambiguous_width=ambiguous_width,
        grapheme_mode=grapheme_mode,
        kitty_keyboard_flags=int(m.group(1)) if (m := _KEYBOARD.search(buf)) else None,
    )


def probe_caps(stdin_fd, write, env=None, timeout: float = 0.5, *, on_input=None) -> TerminalCaps:
    """Query the real terminal and return TerminalCaps; env-only on a non-tty/timeout.

    `write` is a callable that writes a str to the outer terminal (and flushes).
    """
    env = os.environ if env is None else env
    if stdin_fd is None or not os.isatty(stdin_fd):
        return parse_probe_replies("", env)

    write(PROBE_QUERY)
    raw = bytearray()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        readable, _, _ = select.select([stdin_fd], [], [], max(0.0, end - time.monotonic()))
        if not readable:
            break
        chunk = os.read(stdin_fd, 4096)
        if not chunk:
            break
        raw.extend(chunk)
        replies, _ = _split_probe(raw)
        if _DA1.search(replies.decode("utf-8", errors="replace")) or len(raw) >= 16384:
            break
    replies, typed = _split_probe(raw)
    buf = replies.decode("utf-8", errors="replace")
    caps = parse_probe_replies(buf, env)
    if on_input is not None:
        on_input(typed)
    if caps.grapheme_mode is None:
        # The query was sent on a real tty. No reply before the DA terminator
        # (or timeout) is a conservative "not supported", not "no opinion".
        caps = replace(caps, grapheme_mode="unsupported")
    return caps
