"""Core Parser class with state machine and sequence dispatching (fast state-specific scanners)."""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from threading import RLock

from ..constants import BEL, ESC
from ..operations import Operation, OperationSink, StringReceiver, control_name
from .apc import parse_apc_operation
from .csi import parse_csi_operation
from .dcs import DCS_HEADER, hook_dcs_operation, parse_dcs_operation
from .escape import ESCAPE_OPERATION_NAMES, parse_charset_operation, parse_escape_operation, parse_hash_operation
from .osc import OSC_HEADER, hook_osc_operation, parse_osc_operation

# -------------------------
# Unified 7-bit + 8-bit tokens (GROUND only)
# Order matters: specific before generic.
# -------------------------
GROUND_PATTERNS = {
    # A run of printable text as one match. Without this the engine fails the
    # whole alternation at every printable position; with it, bulk text is one
    # C-speed class scan per run. Excludes C0, DEL and C1, which the patterns
    # below claim. Every character starts some match, so the matches tile the buffer.
    "text": r"[^\x00-\x1F\x7F-\x9F]+",
    # A complete CSI in one match (params, intermediates, final — the ECMA-48 byte
    # ranges are regular). Matching whole sequences here keeps the scanner in a
    # single finditer pass; the old starter below is the fallback for incomplete
    # or malformed sequences and drops into the mode machinery.
    "csi_seq": r"(?:\x1b\[|\x9B)[0-9;:?<=>]*[ -/]*[@-~]",
    # CR+LF fused into one token: a scroll flood is 30k of these pairs, and one
    # pipeline trip per pair halves its dispatch cost.
    "crlf": r"\r\n",
    # Paired sequence starters
    "osc": r"(?:\x1b\]|\x9D)",
    "dcs": r"(?:\x1bP|\x90)",
    "apc": r"(?:\x1b_|\x9F)",
    "pm": r"(?:\x1b\^|\x9E)",
    "sos": r"(?:\x1bX|\x98)",
    "csi": r"(?:\x1b\[|\x9B)",
    # screen's ESC k title ST; a string only where strings are read as screen's or tmux's.
    "title": r"\x1bk",
    # SCS (charset designation) MUST precede generic ESC minis
    # G0-G3 94-character and G1-G3 96-character sets, with a designator of one final or
    # an intermediate and a final (ESC ( % 5)
    "esc_charset": r"\x1b[()*+\-./][ -/]?[0-~]",
    # Singles / minis
    "ss2": r"(?:\x1bN|\x8E)",
    "ss3": r"(?:\x1bO|\x8F)",
    # ESC # n — line size / alignment (DECALN is ESC # 8). Before generic ESC minis.
    "esc_hash": r"\x1b#[0-9]",
    # ESC SP F/G — C1 transmission (S7C1T/S8C1T); ESC SP L/M/N — ANSI conformance level.
    "esc_space": r"\x1b\x20[FGLMN]",
    # Any other ESC with intermediates (ECMA-35: SP to /, then a final): ESC $ B designates
    # a multibyte set, ESC % G selects UTF-8. None does anything here; each is consumed whole.
    "esc_intermediate": r"\x1b[ -/]+[0-~]",
    # End-of-buffer guard: bare ESC, an incomplete paired starter, or ESC and intermediates
    # still waiting for their final. MUST precede the generic 'esc' alternative, or a chunk
    # split after e.g. ESC ( is consumed as an ESC mini and the designator that arrives next
    # chunk prints as text.
    "trail": r"(?:\x1b(?:[\[\]P_^X]|[ -/]+)?|\x90|\x9B|\x9D|\x9E|\x9F|\x98)\Z",
    # Generic simple ESC minis (not starters for paired strings)
    # excludes [, ], P, _, ^, X, and ST (\)
    "esc": r"\x1b[^][P_^XO\x1b]",  # a stray ESC \ (ST) is one of these: it does nothing
    # ESC ESC: the second ESC begins the sequence again, so the first is dropped.
    "esc_esc": r"\x1b(?=\x1b)",
    # C0 controls and DEL, except BEL and ESC. CAN and SUB cancel a sequence, but here
    # in ground there is none, so they are plain controls.
    "ctrl": r"[\x00-\x06\x08-\x1A\x1C-\x1F\x7F]",
    # Raw 8-bit C1 controls that are an ESC sequence's: IND NEL HTS RI SPA EPA, and DECID (9/10).
    "c1_ctrl": r"[\x84\x85\x88\x8d\x96\x97\x9a]",
    # Any other C1 character, a stray ST among them: xterm 407 does nothing with it.
    "c1_other": r"[\x80-\x9F]",
    "bel": r"\x07",
}


def _compile(name_to_pat: dict[str, str]) -> re.Pattern:
    return re.compile("|".join(f"(?P<{k}>{v})" for k, v in name_to_pat.items()))


# CSI: only final byte or cancel. (No trail inside CSI; just wait for more.)
# An ESC aborts the CSI and begins the next sequence; any other C0 control acts at once
# and the CSI carries on around it (the DEC parser, as in xterm 407).
CSI_TERM_RE = re.compile(
    r"(?P<csi_final>[\x40-\x7E])|(?P<cancel>[\x18\x1A])|(?P<esc>\x1b)|(?P<ctrl>[\x00-\x17\x19\x1C-\x1F])"
)

# STRING terminators: allow ST or BEL for all string classes, plus cancel.
# An ESC that is not ST aborts the string, unperformed, and begins the next sequence.
STR_TERM_RE = re.compile(r"(?P<st>(?:\x1b\\|\x9C))|(?P<bel>\x07)|(?P<cancel>[\x18\x1A])|(?P<esc>\x1b(?=[^\\]))")

# How a terminal ends its control strings, by the string's kind: a terminator's group says what
# it does. st, bel and end finish the string, which is performed; end_esc too, leaving the ESC
# to begin the next sequence. cancel abandons it; esc too, leaving the ESC. And what is dropped
# from the string's text, if anything.
_ALL_STRINGS = ("osc", "dcs", "apc", "pm", "sos", "title")
_SCREEN_ST = re.compile(r"(?P<st>\x1b\\|\x9C)")
_TMUX_ENDS = r"(?P<end>[\x18\x1A])|(?P<st>\x1b\\)|(?P<end_esc>\x1b(?=[^\\]))"
_TMUX_DROPPED = re.compile(r"[\x00-\x17\x19\x1C-\x1F]")
STRING_RULES: dict[str, dict[str, tuple[re.Pattern, re.Pattern | None]]] = {
    # xterm's, and most terminals': ST or BEL finish any string, CAN or SUB or another ESC abandon it.
    "xterm": dict.fromkeys(_ALL_STRINGS, (STR_TERM_RE, None)),
    # GNU screen's (ansi.c, WriteString): only ST ends a string, and an ESC before anything else is
    # part of it, save an OSC, which any control but ^E also ends; that control is not performed.
    # NUL is dropped, and a title (ESC k, ESC ") loses its controls (ChangeAKA).
    "screen": {
        **dict.fromkeys(_ALL_STRINGS, (_SCREEN_ST, re.compile("\x00"))),
        "osc": (re.compile(r"(?P<st>\x1b\\|\x9C)|(?P<end>[\x01-\x04\x06-\x1A\x1C-\x1F])"), re.compile("\x00")),
        "title": (_SCREEN_ST, re.compile(r"[\x00-\x1F\x7F-\x9F]")),
    },
    # tmux's (input.c, its state tables): leaving a string by any way performs it, so CAN, SUB and
    # any ESC finish an OSC, an APC or a title, as BEL does an OSC; the other controls are dropped.
    # PM and SOS are read to their end and ignored. A DCS ends only at ST, and loses its other ESCs.
    "tmux": {
        "osc": (re.compile(r"(?P<bel>\x07)|" + _TMUX_ENDS), re.compile(r"[\x00-\x06\x08-\x17\x19\x1C-\x1F]")),
        "apc": (re.compile(_TMUX_ENDS), _TMUX_DROPPED),
        "title": (re.compile(_TMUX_ENDS), _TMUX_DROPPED),
        "pm": (re.compile(r"(?P<cancel>[\x18\x1A])|(?P<st>\x1b\\)|(?P<esc>\x1b(?=[^\\]))"), None),
        "sos": (re.compile(r"(?P<cancel>[\x18\x1A])|(?P<st>\x1b\\)|(?P<esc>\x1b(?=[^\\]))"), None),
        "dcs": (re.compile(r"(?P<st>\x1b\\)"), re.compile("\x1b")),
    },
}
# rxvt-unicode (command.C, get_to_st): an OSC or DCS ends at BEL, ESC \ or 0x9C. Any other C0
# control abandons it, taken with it, and so does ESC with the character after it.
_URXVT_STRING = (
    re.compile(r"(?P<bel>\x07)|(?P<st>\x1b\\|\x9C)|(?P<cancel>[\x00-\x06\x08-\x1A\x1C-\x1F]|\x1b[^\\])"),
    None,
)
STRING_RULES["urxvt"] = STRING_RULES["xterm"] | {"osc": _URXVT_STRING, "dcs": _URXVT_STRING}


@lru_cache(maxsize=None)
def ground_scanner(screen_strings: bool, c1: bool) -> re.Pattern:
    """The ground state's scanner. GNU screen's strings also begin with ESC " (a title) and ESC !
    (a message to every display). Without C1 controls, as rxvt-unicode is built by default, a
    character from 0x80 to 0x9F does nothing (command.C, process_nonprinting)."""
    patterns = GROUND_PATTERNS | ({"title": r'\x1bk|\x1b[!"]'} if screen_strings else {})
    if not c1:
        patterns = {name: re.sub(r"\|\\x[89][0-9A-F]", "", pattern) for name, pattern in patterns.items()}
        del patterns["c1_ctrl"]
    return _compile(patterns)


def _escaped(chars: str) -> str:
    """Characters for a regex class, each as its escape."""
    return "".join(f"\\u{ord(char):04x}" for char in chars)


@lru_cache(maxsize=None)
def linux_ground_scanner(controls: str, csi: str) -> re.Pattern:
    """The linux console's ground state (vt.c, vc_is_control), whose controls change with what it
    reads (bittty.text.linux_charsets). `controls` are the C0 controls and DEL that act; the others are
    text. `csi` begins a CSI as ESC [ does: U+009B, decoded from UTF-8, or U+DC9B, the byte 0x9B the
    decoder could not decode, when the console reads bytes; then a U+009B is the bytes 0xC2 0x9B, a
    character and a CSI (c2_csi). No other C1 character is a control: each is text."""
    patterns = {name: re.sub(r"\|\\x[89][0-9A-F]", "", pattern) for name, pattern in GROUND_PATTERNS.items()}
    del patterns["c1_ctrl"], patterns["c1_other"]
    introducer = _escaped(csi)
    patterns["text"] = f"[^{_escaped(controls + csi + chr(0x9B))}]+"
    patterns["csi_seq"] = patterns["csi_seq"].replace("(?:\\x1b\\[)", f"(?:\\x1b\\[|{introducer})")
    patterns["csi"] = patterns["csi"].replace("(?:\\x1b\\[)", f"(?:\\x1b\\[|{introducer})")
    patterns["trail"] = patterns["trail"].replace(")\\Z", f"|{introducer})\\Z")
    patterns["ctrl"] = f"[{_escaped(controls.replace(BEL, '').replace(ESC, ''))}]"
    if BEL not in controls:
        del patterns["bel"]
    if csi != "\x9b":
        patterns["c2_csi"] = "\\x9b"
    return _compile(patterns)


# VT52 mode: text, C0 controls, ESC Y row column, and ESC with one character. An ESC
# (or ESC Y and its coordinates) cut off at the end of the buffer waits for more.
VT52_RE = re.compile(
    r"(?P<text>[^\x00-\x1f\x7f]+)|(?P<cup>\x1bY[\s\S]{2})|(?P<trail>\x1b(?:Y[\s\S]?)?\Z)"
    r"|(?P<esc>\x1b[\s\S])|(?P<ctrl>[\x00-\x1f\x7f])"
)
_VT52_OPS = {
    "A": Operation("CUU", (1,)),
    "B": Operation("CUD", (1,)),
    "C": Operation("CUF", (1,)),
    "D": Operation("CUB", (1,)),
    "F": Operation("VT52_GRAPHICS", (True,)),
    "G": Operation("VT52_GRAPHICS", (False,)),
    "H": Operation("CUP", (0, 0)),
    "I": Operation("RI"),
    "J": Operation("ED", (0,)),
    "K": Operation("EL", (0,)),
    "Z": Operation("VT52_IDENTIFY"),
    "=": Operation("DECKPAM"),
    ">": Operation("DECKPNM"),
    "<": Operation("VT52_EXIT"),
}

PAIRED = {"osc", "dcs", "apc", "pm", "sos", "csi"}
# VT100 mode on DEC's terminals: each character of the 8-bit code table loses its 8th bit.
_SEVEN_BITS = {code: code & 0x7F for code in range(0x80, 0x100)}

# One shared frozen Operation per C0 control (a scroll flood is mostly CR/LF).
_BEL_OP = Operation("C0_BEL", raw="\x07")
_CRLF_OP = Operation("C0_CRLF", raw="\r\n")
_CTRL_OPS: dict[str, Operation] = {}
# Control strings: (content between introducer and terminator, raw text) -> operation.
_STRING_OPERATIONS = {
    "osc": parse_osc_operation,
    "dcs": parse_dcs_operation,
    "apc": parse_apc_operation,
    "pm": lambda content, raw: Operation("PM", (content,), raw),
    "sos": lambda content, raw: Operation("SOS", (content,), raw),
    "title": lambda content, raw: Operation("SCREEN_MESSAGE" if raw[1] == "!" else "SCREEN_TITLE", (content,), raw),
}
# The strings whose header may hook a function: their header's pattern, and what it hooks.
_HOOKS = {"dcs": (DCS_HEADER, hook_dcs_operation), "osc": (OSC_HEADER, hook_osc_operation)}
# A hooked string whose function nothing here carries out: its data goes nowhere.
_IGNORED = StringReceiver(lambda data: None, lambda cancelled: None)
# ESC SP F/G = 7/8-bit C1 transmission; ESC SP L/M/N = ANSI conformance level 1/2/3.
_ESC_SPACE_OPS = {
    "F": ("S7C1T", ()),
    "G": ("S8C1T", ()),
    "L": ("ANSI_LEVEL", (1,)),
    "M": ("ANSI_LEVEL", (2,)),
    "N": ("ANSI_LEVEL", (3,)),
}


def _control(data: str) -> Operation:
    operation = _CTRL_OPS.get(data)
    if operation is None:
        operation = _CTRL_OPS[data] = Operation(control_name(data), raw=data)
    return operation


# One-token controls and escape sequences: scanner kind -> the token's operation, or None.
_TOKEN_OPERATIONS = {
    "bel": lambda data: _BEL_OP,
    "ctrl": _control,
    # An 8-bit C1 control is ESC and the character 0x40 above it, and names the same operation.
    "c1_ctrl": lambda data: Operation(ESCAPE_OPERATION_NAMES[chr(ord(data) - 0x40)], raw=data),
    "ss2": lambda data: Operation("SS2", raw=data),
    "ss3": lambda data: Operation("SS3", raw=data),
    "esc": lambda data: parse_escape_operation(data) or Operation("ESC", raw=data),
    "title": lambda data: Operation("ESC", raw=data),  # ESC k on a model without screen's titles
    "esc_charset": parse_charset_operation,
    "esc_hash": lambda data: parse_hash_operation(data) or Operation("ESC_HASH", (data[2],), data),
    "esc_space": lambda data: Operation(*_ESC_SPACE_OPS[data[2]], data),
    # ESC % F designates another coding system (DOCS): ESC % G is UTF-8, ESC % @ back to ISO 2022.
    "esc_intermediate": lambda data: Operation("DOCS", (data[2:],), data) if data[1] == "%" else None,
    "esc_esc": lambda data: None,  # the second ESC begins the sequence again
    "c1_other": lambda data: None,
}


class Parser:
    """
    State machine: GROUND → (CSI | STRING[osc|dcs|apc|pm|sos]) → GROUND
    Uses small, state-specific scanners for speed.
    """

    def __init__(
        self,
        sink: OperationSink,
        *,
        feed_lock=None,
        max_string_size: int = 1024 * 1024,
        strings: str = "xterm",
        c1: bool = True,
        ground: re.Pattern | None = None,
    ) -> None:
        # Bound complete OSC/DCS/APC/PM/SOS sequences, including delimiters, in characters.
        self.max_string_size = max_string_size
        self._discarding_string = False
        self._feed_lock = feed_lock if feed_lock is not None else RLock()
        self.sink = sink
        self.buffer = ""
        self.pos = 0
        self.mode: str | None = None  # None, 'csi', 'osc', 'dcs', 'apc', 'pm', 'sos', 'title'

        # bounds for current paired sequence
        self._seq_start = 0  # index where introducer starts
        self._scan_from = 0  # index just after introducer (for searching finals)
        self._hooking = False  # a DCS or OSC whose header may yet hook a function
        self._stream: StringReceiver | None = None  # the hooked string's receiver

        # Fast dispatch: hot tokens call the sink's registry handlers directly, skipping
        # the handle_operation frame, so a repeated CSI costs one memo hit and one call.
        self._handle = sink.handle_operation
        self._registry = sink.registry
        self._crlf_h = sink.registry.get("C0_CRLF", sink.handle_operation)
        self._print_text = sink.print_text  # printable runs, with no Operation wrapper
        self._csi_memo: dict = {}  # raw sequence -> (handler, operation); see forget_dispatch
        # REP repeats only a graphic character printed immediately before it (xterm), so
        # every other token, even one that does nothing, makes the blitter forget it.
        self._printed = sink.blitter
        self.screen_titles = strings in ("screen", "tmux")  # ESC k begins a string
        self._strings = STRING_RULES[strings]  # how its strings end (STRING_RULES)
        # How the output is read: the ground scanner, VT52 or the Tektronix's. A change takes over
        # from the next token; `_switched` says the ground scan has to stop for it.
        self._ground = ground or ground_scanner(strings == "screen", c1)
        self._vt52 = False
        self._tek: Callable[[str, int], int | None] | None = None
        self._switched = False
        self._sent: str | None = None  # under seven_bit, the buffer as it was sent
        self.stalled = False  # the terminal reads no further: what arrives waits in the buffer (stall)

    @property
    def ground(self) -> re.Pattern:
        """The ground state's scanner: what is text and what a control. The linux console's changes as
        it reads (linux_ground_scanner)."""
        return self._ground

    @ground.setter
    def ground(self, scanner: re.Pattern) -> None:
        self._ground = scanner
        self._switched = True

    @property
    def vt52(self) -> bool:
        """DECANM reset: the VT52 grammar replaces the ANSI one."""
        return self._vt52

    @vt52.setter
    def vt52(self, on: bool) -> None:
        self._vt52 = on
        self._switched = True

    @property
    def tek(self) -> Callable[[Parser], bool] | None:
        """Mode 38: the Tektronix 4014's reader. It reads the buffer from pos, moving pos past each
        character before acting on it, and says whether the VT grammar takes up again (after ESC ETX)."""
        return self._tek

    @tek.setter
    def tek(self, reader: Callable[[Parser], bool] | None) -> None:
        self._tek = reader
        self._switched = True

    @property
    def seven_bit(self) -> bool:
        """VT100 mode on a DEC terminal: the 8th bit of each character received, U+0080 to U+00FF,
        is zero. A change takes over from the next character, which is read as it was sent."""
        return self._sent is not None

    @seven_bit.setter
    def seven_bit(self, on: bool) -> None:
        if on == self.seven_bit:
            return
        pos = self.pos
        if on:
            self._sent = self.buffer
            self.buffer = self.buffer[:pos] + self.buffer[pos:].translate(_SEVEN_BITS)
        else:
            self.buffer = self.buffer[:pos] + self._sent[pos:]
            self._sent = None
        self._switched = True

    # ---- internal helpers ----
    def _set_seq_bounds(self, start: int) -> None:
        """Begin a paired sequence at start; the scan for its end begins after the introducer."""
        self._seq_start = start
        self._discarding_string = False
        self._scan_from = self._payload_start()
        self._hooking = self.mode in _HOOKS

    def _payload_start(self) -> int:
        """Where the current sequence's payload begins: an 8-bit introducer is one character, ESC x two."""
        return self._seq_start + (2 if self.buffer[self._seq_start] == "\x1b" else 1)

    def stall(self) -> None:
        """Read no further than the sequence being acted on: the rest of the chunk waits unread until
        resume(). The VT420 stops reading while a report waits to go (TransmitBufferSpec)."""
        self.stalled = True
        self._switched = True

    def resume(self) -> None:
        """Read on from where the stall stopped."""
        self.stalled = False
        self.feed("")

    def discard(self) -> None:
        """Clear Comm: what waited unread is gone, and reading goes on with what comes."""
        self.stalled = False
        self.buffer = self.buffer[: self.pos]
        if self._sent is not None:
            self._sent = self._sent[: self.pos]

    @property
    def waiting(self) -> int:
        """The characters received and not yet read."""
        return len(self.buffer) - self.pos

    def forget_dispatch(self) -> None:
        """Forget the handlers remembered for control sequences, when the sink's registry changes."""
        self._csi_memo.clear()

    # ---- main entry ----
    def feed(self, chunk: str) -> None:
        """Consume a chunk without interleaving another feed or board resize."""
        with self._feed_lock:
            self._feed(chunk)

    def _feed(self, chunk: str) -> None:
        if self._sent is not None:
            self._sent += chunk
            chunk = chunk.translate(_SEVEN_BITS)
        self.buffer += chunk

        handle = self._handle
        registry = self._registry
        print_text = self._print_text
        crlf_h = self._crlf_h
        csi_memo = self._csi_memo
        printed = self._printed

        while True:
            if self.stalled:
                break
            if self._tek is not None:
                if not self._tek(self):
                    break
                continue
            if self._vt52:
                if self._feed_vt52():
                    break
                continue
            if self.mode is None:
                # ---- GROUND: scan for next token
                self._switched = False
                for m in self._ground.finditer(self.buffer, self.pos):
                    kind = m.lastgroup
                    end = m.end()

                    # Hot one-shot tokens: dispatch inline and stay in this
                    # finditer pass (no mode transition, no scanner restart).
                    # Each token is used up before it is acted on, so a handler that fails
                    # loses its own sequence and nothing after it.
                    if kind == "text":
                        self.pos = end
                        print_text(m.group())
                        continue
                    if kind == "csi_seq":
                        raw = m.group()
                        entry = csi_memo.get(raw)
                        if entry is None:
                            op = parse_csi_operation(raw) or Operation("CSI", raw=raw)
                            entry = (registry.get(op.name, handle), op)
                            if len(csi_memo) < 4096:  # bounded like the parse cache
                                csi_memo[raw] = entry
                        self.pos = end
                        entry[0](entry[1])
                        printed.last_printed_char = None
                        if self._switched:  # the rest is read another way
                            break
                        continue
                    if kind == "crlf":
                        self.pos = end
                        crlf_h(_CRLF_OP)
                        printed.last_printed_char = None
                        continue

                    if kind == "c2_csi":  # the linux console reading bytes: U+009B is 0xC2, then a CSI
                        print_text("\udcc2")
                        kind = "csi"
                    if kind in PAIRED or (kind == "title" and self.screen_titles):
                        # enter a paired sequence; keep starter in buffer
                        self.mode = kind
                        self._set_seq_bounds(self.pos)
                        break

                    if kind == "trail":  # a sequence cut off at the end of the buffer waits for more
                        break

                    # Standalone controls/minis
                    self.pos = end
                    self.dispatch(kind, m.group())
                    if self._switched:
                        break

                # if we entered a mode, handle it now
                if self.mode is None:
                    if self._switched:
                        continue
                    break

            if self.mode == "csi":
                # Find final or cancel, searching AFTER the introducer
                m = CSI_TERM_RE.search(self.buffer, self._scan_from)
                if not m:
                    # incomplete CSI, wait for more
                    break
                end = m.end()
                if m.lastgroup == "ctrl":
                    control = m.group()
                    self.dispatch("bel" if control == "\x07" else "ctrl", control)
                    self.buffer = self.buffer[: m.start()] + self.buffer[end:]
                    if self._sent is not None:
                        self._sent = self._sent[: m.start()] + self._sent[end:]
                    self._scan_from = m.start()
                    continue
                if m.lastgroup in ("cancel", "esc"):
                    # abort CSI; an ESC stays to begin the next sequence
                    printed.last_printed_char = None
                    self.pos = end if m.lastgroup == "cancel" else m.start()
                    self.mode = None
                    continue
                # dispatch full sequence from introducer to final
                raw = self.buffer[self._seq_start : end]
                self.pos = end
                self.mode = None
                self.emit(parse_csi_operation(raw) or Operation("CSI", raw=raw))
                printed.last_printed_char = None
                continue

            # Linux console fixed-length palette forms hijack the OSC introducer but carry no
            # ST/BEL terminator: ESC ] P nrrggbb and ESC ] R, read while the header is unread.
            if self.mode == "osc" and self._hooking:
                start = self._payload_start()
                head = self.buffer[start : start + 1]
                if head in ("P", "R"):
                    end = start + (8 if head == "P" else 1)
                    if end > len(self.buffer):
                        break  # ESC ] P + 7 hex not all here yet — wait for the next chunk
                    raw = self.buffer[self._seq_start : end]
                    self.pos = end
                    self.mode = None
                    if head == "P":
                        self.emit(Operation("LINUX_PALETTE_SET", (self.buffer[start + 1 : end],), raw))
                    else:
                        self.emit(Operation("LINUX_PALETTE_RESET", (), raw))
                    printed.last_printed_char = None
                    continue

            if self._hooking and self._hook():
                break  # the header is still arriving
            if self._stream is not None:
                if self._put():
                    break
                continue

            # STRING modes (OSC/DCS/APC/PM/SOS, screen's titles): ended as the terminal ends them
            terminator, dropped = self._strings[self.mode]
            m = terminator.search(self.buffer, self._scan_from)
            if not m:
                # Only a trailing ESC can participate in a terminator in the next chunk.
                self._scan_from = len(self.buffer) - int(self.buffer.endswith("\x1b"))
                if len(self.buffer) - self._seq_start > self.max_string_size:
                    self._discarding_string = True
                if self._discarding_string:
                    self.pos = self._scan_from
                break
            end = m.end()
            if m.lastgroup in ("cancel", "esc"):
                # abort string; an ESC stays to begin the next sequence
                printed.last_printed_char = None
                self.pos = end if m.lastgroup == "cancel" else m.start()
                self.mode = None
                continue
            # performed: the text from introducer to terminator, less what the terminal drops
            mode, self.mode = self.mode, None
            self.pos = m.start() if m.lastgroup == "end_esc" else end
            if not self._discarding_string and end - self._seq_start <= self.max_string_size:
                content = self.buffer[self._payload_start() : m.start()]
                if dropped is not None:
                    content = dropped.sub("", content)
                self.emit(_STRING_OPERATIONS[mode](content, self.buffer[self._seq_start : self.pos]))
            printed.last_printed_char = None
            # loop to handle next token immediately

        self._compact()

    def _hook(self) -> bool:
        """Read a string's header, and hook its function if its data goes as it arrives; True to wait for more."""
        pattern, hook = _HOOKS[self.mode]
        header = pattern.match(self.buffer, self._payload_start())
        final = header[pattern.groups]  # the last group: the final, or the separator
        if not final and header.end() - self._seq_start <= self.max_string_size:
            return True
        self._hooking = False
        operation = hook(header, self.buffer[self._seq_start : header.end()])
        if operation is not None:
            self.pos = self._scan_from = header.end()
            self._stream = _IGNORED  # the string's data goes nowhere if the handler fails
            self._stream = self._registry.get(operation.name, self._handle)(operation) or _IGNORED
        return False

    def _put(self) -> bool:
        """Put a hooked string's data to its receiver, and unhook it at the end; True to wait for more."""
        buffer, stream = self.buffer, self._stream
        terminator, dropped = self._strings[self.mode]
        m = terminator.search(buffer, self._scan_from)
        stop = m.start() if m else len(buffer) - buffer.endswith("\x1b")  # ESC may begin ST
        data = buffer[self._scan_from : stop]
        if dropped is not None:
            data = dropped.sub("", data)
        if m is None:
            self.pos = self._scan_from = stop
            if data:
                stream.put(data)
            return True
        cancelled = m.lastgroup in ("cancel", "esc")
        self.pos = m.start() if m.lastgroup in ("esc", "end_esc") else m.end()  # an ESC begins the next sequence
        self.mode, self._stream = None, None
        self._printed.last_printed_char = None
        if data:
            stream.put(data)
        stream.unhook(cancelled)
        return False

    def _feed_vt52(self) -> bool:
        """Scan in VT52 mode; True once the buffer is used up, False on leaving VT52 mode."""
        for m in VT52_RE.finditer(self.buffer, self.pos):
            kind, data = m.lastgroup, m.group()
            if kind == "trail":
                return True
            self.pos = m.end()
            if kind == "text":
                self._print_text(data)
                continue
            if kind == "cup":
                self.emit(Operation("VT52_CUP", (ord(data[2]) - 32, ord(data[3]) - 32), data))
            elif kind == "esc":
                operation = _VT52_OPS.get(data[1])
                if operation is not None:
                    self.emit(operation)
            elif data not in "\x0e\x0f":  # no locking shifts in VT52 mode
                self.dispatch("bel" if data == "\x07" else "ctrl", data)
            self._printed.last_printed_char = None
            if not self._vt52 or self.stalled:
                return False
        self.pos = len(self.buffer)
        return True

    def _compact(self) -> None:
        # compact processed buffer
        if self.pos > 0:
            delta = self.pos
            self.buffer = self.buffer[self.pos :]
            if self._sent is not None:
                self._sent = self._sent[self.pos :]
            self.pos = 0
            # if we were mid-sequence, keep bounds consistent after compaction
            if self.mode is not None:
                self._seq_start = max(0, self._seq_start - delta)
                self._scan_from = max(0, self._scan_from - delta)

    # ---- dispatchers ----
    def dispatch(self, kind: str, data: str) -> None:
        """Emit a one-token control or escape sequence; like every token but text, it ends REP's memory."""
        operation = _TOKEN_OPERATIONS[kind](data)
        if operation is not None:
            self.emit(operation)
        self._printed.last_printed_char = None

    def emit(self, operation: Operation) -> None:
        self._registry.get(operation.name, self._handle)(operation)
