"""OSC (Operating System Command) controls: the table from command number to operation.

An OSC is OSC, a decimal command number, ``;``, the command's text, and ST (or BEL).
The number names the control; each control decodes the text into its operation's
arguments.
"""

from __future__ import annotations

import re
import shlex
from urllib.parse import quote, unquote

from ..marks import Mark
from ..operations import Operation

# An OSC's header, its number and the ; after it: the second group is empty while the header
# is still arriving, and not ; when there is no number to hook.
OSC_HEADER = re.compile(r"([0-9]*)(.?)", re.DOTALL)
# The commands whose text goes to the device as it arrives (see `StringReceiver`): iTerm2's,
# whose inline images come whole in one command.
_HOOKED = {1337: "ITERM2"}


def hook_osc_operation(header: re.Match, raw: str) -> Operation | None:
    """The operation a complete OSC header hooks, or None if its text is kept whole."""
    number, separator = header.groups()
    name = _HOOKED.get(int(number)) if number and separator == ";" else None
    return None if name is None else Operation(name, (), raw)


def text(data: str) -> tuple:
    return (data,)


def hyperlink(data: str) -> tuple:
    """OSC 8 ; params ; URI — an empty URI closes the link. params is key=value pairs split by ':'."""
    params, _, uri = data.partition(";")
    link_id = next((p[3:] for p in params.split(":") if p.startswith("id=")), "")
    return (uri, link_id)


def clipboard(data: str) -> tuple:
    """OSC 52 ; selection ; base64 data, or ? to query."""
    selection, _, payload = data.partition(";")
    return (selection, payload)


def path_uri(path: str) -> str | None:
    """A file URI for an absolute path, POSIX or Windows (quoted or not), as ConEmu, VS Code and
    iTerm2 report the working directory; None for any other. OSC 7 sends the URI itself."""
    if len(path) > 1 and path[0] == path[-1] == '"':
        path = path[1:-1]
    if path.startswith("/"):
        return "file://" + quote(path, safe="/:")
    if re.match(r"[A-Za-z]:[\\/]", path):
        return "file:///" + quote(path.replace("\\", "/"), safe="/:")
    return None


# ConEmu numbers its OSC 9 commands 1 to 12, and Windows Terminal and kitty take some from it:
# 4 is progress, 9 the working directory, 12 a prompt. iTerm2's OSC 9 is a notification's title.
_CONEMU = re.compile(r"(1[0-2]|[1-9])(?:;|$)")


def osc_9(data: str) -> tuple[str, tuple] | None:
    """OSC 9: one of ConEmu's commands, or iTerm2's notification."""
    conemu = _CONEMU.match(data)
    if conemu is None:
        return ("OSC_NOTIFY", (data, ""))
    command, rest = conemu[1], data[conemu.end() :]
    if command == "4":  # its fields as sent, which terminals read differently
        return ("CONEMU_PROGRESS", tuple(rest.split(";")) if conemu[0].endswith(";") else ())
    if command == "9":
        uri = path_uri(rest)
        return None if uri is None else ("OSC_CWD", (uri,))
    if command == "12":
        return ("MARK", (Mark("prompt"), False))
    return None


def osc_777(data: str) -> tuple[str, tuple] | None:
    """OSC 777 ; notify ; title ; body, as kitty reads it. VTE's precmd, preexec and container are not ours."""
    command, _, rest = data.partition(";")
    if command != "notify":
        return None
    title, _, body = rest.partition(";")
    return ("OSC_NOTIFY", (title, body))


def _options(fields: list[str]) -> tuple[tuple[str, str], ...]:
    """name=value fields; a bare name has an empty value."""
    return tuple(tuple(field.partition("=")[::2]) for field in fields if field)


def _shell_quoted(text: str) -> str:
    """bash's printf %q, undone; its $'...' form (for control characters) is left as sent."""
    try:
        return " ".join(shlex.split(text)) if "$'" not in text else text
    except ValueError:
        return text


# OSC 133 (and 633's first four) letter -> the kind of its mark.
_SEMANTIC_KINDS = {"A": "prompt", "N": "prompt", "P": "prompt", "B": "input", "I": "input", "C": "output", "D": "end"}


def _semantic_mark(letter: str, fields: list[str]) -> Mark | None:
    """A mark from FinalTerm's letters and the spec's options; D's first field may be the exit status."""
    kind = _SEMANTIC_KINDS.get(letter)
    if kind is None:
        return None
    status = None
    if kind == "end" and fields and "=" not in fields[0]:
        status, fields = fields[0], fields[1:]
    options = _options(fields)
    names = dict(options)
    command = ""
    if kind == "output":  # kitty: C ; cmdline=<%q> or C ; cmdline_url=<%-escaped>
        if "cmdline_url" in names:
            command = unquote(names["cmdline_url"])
        elif "cmdline" in names:
            command = _shell_quoted(names["cmdline"])
    return Mark(kind, options, status, command)


def osc_133(data: str) -> tuple[str, tuple] | None:
    """FinalTerm's semantic prompt marks, as the semantic-prompts spec extends them. L, and A and N
    before their mark, ask for a fresh line: a new one unless the cursor is at the first column."""
    letter, *fields = data.split(";")
    if letter == "L":
        return ("MARK", (None, True))
    mark = _semantic_mark(letter, fields)
    return None if mark is None else ("MARK", (mark, letter in ("A", "N")))


def _vscode_text(text: str) -> str:
    """VS Code's escaping undone: \\\\ is \\, and \\xAB the character AB."""
    return re.sub(r"\\(\\|x([0-9a-fA-F]{2}))", lambda m: chr(int(m[2], 16)) if m[2] else "\\", text)


def osc_633(data: str) -> tuple[str, tuple] | None:
    """VS Code's shell integration: 133's A to D; E the command line (and a nonce, which only VS Code
    can check); P ; Cwd=; SetMark. F to I are unfinished, VS Code says, and not to be sent."""
    letter, *fields = data.split(";")
    if letter == "E":
        command = _vscode_text(fields[0]) if fields else ""
        options = (("nonce", fields[1]),) if len(fields) > 1 else ()
        return ("VSCODE_MARK", (Mark("command", options, command=command), False))
    if letter == "P":
        name, _, value = _vscode_text(fields[0] if fields else "").partition("=")
        uri = path_uri(value) if name == "Cwd" else None
        return None if uri is None else ("OSC_CWD", (uri,))
    if letter == "SetMark":
        return ("VSCODE_MARK", (Mark("bookmark", _options(fields)), False))
    mark = _semantic_mark(letter, fields) if letter in ("A", "B", "C", "D") else None
    return None if mark is None else ("VSCODE_MARK", (mark, False))


# systemd's OSC 3008 (UAPI.15): start= or end=, a context's ID, then name=value fields. The fields
# the spec's ABNF defines, each with what makes its value valid (UTF-8 text of at most 255
# characters, unless said otherwise); an invalid one is dropped and the rest kept.
_ID128 = re.compile(r"[0-9A-Fa-f-]{32,36}").fullmatch
_UINT64 = re.compile(r"[0-9]{1,20}").fullmatch
_CONTEXT_TYPES = frozenset(
    {"service", "session", "shell", "command", "vm", "container", "elevate", "chpriv", "subcontext"}
    | {"remote", "boot", "app"}
)
_CONTEXT_START_FIELDS = {
    "type": _CONTEXT_TYPES.__contains__,
    "machineid": _ID128,
    "bootid": _ID128,
    "pid": _UINT64,
    "pidfdid": _UINT64,
    "cmdline": lambda value: True,  # the one that may be empty
    **dict.fromkeys(
        ("user", "hostname", "comm", "cwd", "vm", "container", "targetuser", "targethost", "sessionid"), bool
    ),
}
_CONTEXT_END_FIELDS = {
    "exit": frozenset({"success", "failure", "crash", "interrupt"}).__contains__,
    "status": _UINT64,
    "signal": re.compile(r"SIG[A-Z0-9+-]+").fullmatch,  # the spec lists four and "…"; kill -l has RTMIN+3
}
_CONTEXT_ESCAPE = re.compile(r"\\x([0-9a-fA-F]{2})")


def _systemd_text(text: str) -> str | None:
    """UAPI.15's escaping undone. The spec escapes ; and \\ as \\x3b and \\x5c; systemd's xescape writes
    every byte outside printable ASCII so too, a UTF-8 name as its bytes. None if a backslash is
    left bare, the bytes are not UTF-8, or a control character is in it (the spec allows none)."""
    pieces = _CONTEXT_ESCAPE.split(text)
    if any("\\" in piece for piece in pieces[::2]):
        return None
    data = b"".join(
        bytes([int(piece, 16)]) if index % 2 else piece.encode("utf-8", "surrogateescape")
        for index, piece in enumerate(pieces)
    )
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if any(char < " " or char == "\x7f" for char in decoded) else decoded


def osc_3008(data: str) -> tuple[str, tuple] | None:
    """systemd's hierarchical contexts: start=ID or end=ID, then fields. The ID is 1 to 64 printable
    ASCII characters. A field the spec defines is kept when valid, and dropped when it is the other
    command's; one it does not define (systemd's own servicename= and invocationid=) is kept as
    sent, unescaped, for the terminal (chrome) to show."""
    head, *fields = data.split(";")
    command, _, identifier = head.partition("=")
    identifier = _systemd_text(identifier)
    if command not in ("start", "end") or not identifier or len(identifier) > 64 or not identifier.isascii():
        return None
    known, other = (
        (_CONTEXT_START_FIELDS, _CONTEXT_END_FIELDS)
        if command == "start"
        else (_CONTEXT_END_FIELDS, _CONTEXT_START_FIELDS)
    )
    kept = []
    for field in fields:
        name, equals, value = field.partition("=")
        value = _systemd_text(value)
        if not equals or not name or name in other or value is None or len(value) > 255:
            continue
        if name not in known or known[name](value):
            kept.append((name, value))
    return ("OSC_CONTEXT", (command, identifier, tuple(kept)))


_TEXT_SIZE_KEYS = frozenset("wsndvhxycr")


def osc_66(data: str) -> tuple[str, tuple] | None:
    """kitty's text sizing: metadata ; text. The metadata is key=number pairs split by colons, each key
    one of kitty's letters; anything else and kitty drops the whole command. Passed on as
    ((key, number), ...), text."""
    metadata, separator, text = data.partition(";")
    if not separator:
        return None
    fields = []
    for field in metadata.split(":") if metadata else ():
        key, equals, value = field.partition("=")
        if key not in _TEXT_SIZE_KEYS or not equals or not (value.isascii() and value.isdigit()):
            return None
        fields.append((key, int(value)))
    return ("OSC_TEXT_SIZE", (tuple(fields), text))


def _numbered(number: int):
    return lambda data: (number, data)


# xterm's dynamic colours: OSC n ; spec sets (or, with ?, queries) colour n, and each
# further spec in the same control the next colour up; OSC n+100 resets colour n.
# number -> the palette's role. The text colours are never unset: resetting them restores
# the model's colour.
DYNAMIC_COLORS = {  # xterm's dynamic colours: the palette's roles (bittty.colour.palette.ROLES)
    10: "foreground",  # text foreground
    11: "background",  # text background
    12: "cursor",  # text cursor
    13: "mouse_foreground",  # mouse pointer foreground
    14: "mouse_background",  # mouse pointer background
    15: "tek_foreground",  # Tektronix foreground
    16: "tek_background",  # Tektronix background
    17: "highlight_background",  # selection background
    18: "tek_cursor",  # Tektronix cursor
    19: "highlight_foreground",  # selection foreground
}

# number -> (operation name, text decoder).
OSC_COMMANDS = {
    0: ("SET_ICON_AND_WINDOW_TITLE", text),
    1: ("SET_ICON_TITLE", text),
    2: ("SET_WINDOW_TITLE", text),
    3: ("OSC_X_PROPERTY", text),  # name=value, or name to delete it: an X property of the window
    4: ("OSC_SET_PALETTE", text),  # n ; spec [; n ; spec ...] — set or query palette entries
    5: ("OSC_SPECIAL_COLOR", text),  # n ; spec — set or query a special colour (bold, underline, ...)
    # n ; 0|1 — enable or disable a special colour; VTE's OSC 6 is the current file's URI
    **{number: ("OSC_SPECIAL_COLOR_ENABLE", _numbered(number)) for number in (6, 106)},
    7: ("OSC_CWD", text),  # the working directory, as a file:// URI
    8: ("OSC_HYPERLINK", hyperlink),
    **{number: ("OSC_DYNAMIC_COLOR", _numbered(number)) for number in DYNAMIC_COLORS},
    22: ("OSC_POINTER_SHAPE", text),  # the mouse pointer's shape
    50: ("OSC_FONT", text),  # set or query the font
    52: ("OSC_CLIPBOARD", clipboard),
    60: ("XTQALLOWED", text),  # which categories of op are allowed
    61: ("XTQDISALLOWED", text),  # category: which of its ops are disallowed
    62: ("XTQALLOWABLE", text),  # category: which ops it has
    99: ("OSC_KITTY_NOTIFY", text),  # metadata ; payload: kitty's notifications
    176: ("OSC_APP_ID", text),  # foot: the window's Wayland app-id
    555: ("OSC_FLASH", text),  # foot: flash the window
    666: ("VTE_TERMPROP", text),  # name=value ; name! ; name ; prefix. ; name? — VTE's termprops
    701: ("URXVT_LOCALE", text),  # locale, or ? — urxvt's locale, which its characters are read in
    702: ("URXVT_VERSION", text),  # ? — urxvt's name and version
    # urxvt's: the old text colours, and the italic, bold, underline and border colours; the fonts,
    # 710 being OSC 50; the view; the cell's size
    **{number: ("URXVT_COLOR", _numbered(number)) for number in (39, 49, 704, 706, 707, 708)},
    **{number: ("URXVT_FONT", _numbered(number)) for number in (710, 711, 712, 713)},
    **{number: ("URXVT_VIEW", _numbered(number)) for number in (720, 721)},
    776: ("URXVT_CELL_INFO", text),
    104: ("OSC_RESET_PALETTE", text),  # [n ; ...] — reset the listed palette entries, or all
    105: ("OSC_RESET_SPECIAL_COLOR", text),
    21: ("OSC_KITTY_COLOURS", text),  # key=value ; ...: kitty's colour control
    **{number + 100: ("OSC_RESET_DYNAMIC_COLOR", _numbered(number)) for number in DYNAMIC_COLORS},
}

# Commands whose operation depends on their text: number -> chooser of (name, arguments), or None.
OSC_CHOSEN = {9: osc_9, 66: osc_66, 133: osc_133, 633: osc_633, 777: osc_777, 3008: osc_3008}


# xterm 407's do_osc: ASCII digits (none is 0), then a semicolon and the data, or one of Sun's
# letters and its text. Anything else, or a number past 65535, is nothing.
_OSC_NUMBER = re.compile(r"([0-9]*)([;lL]?)")
_SUN = {"l": "SUN_WINDOW_TITLE", "L": "SUN_ICON_TITLE"}


def parse_osc_operation(content: str, raw: str) -> Operation:
    """The operation an OSC's content (between introducer and terminator) names."""
    match = _OSC_NUMBER.match(content)
    number, separator, data = match[1], match[2], content[match.end() :]
    if (data and not separator) or not (number or separator) or len(number.lstrip("0")) > 5 or int(number or 0) > 65535:
        return Operation("OSC_INVALID", (content,), raw)
    if separator in _SUN:
        return Operation(_SUN[separator], (data,), raw)
    command = int(number or 0)
    chooser = OSC_CHOSEN.get(command)
    if chooser is not None:
        row = chooser(data)
    else:
        name, decode = OSC_COMMANDS.get(command, (None, None))
        row = (name, decode(data)) if decode is not None else None
    if row is None:
        return Operation("OSC_UNHANDLED", (command, data), raw)
    return Operation(*row, raw)
