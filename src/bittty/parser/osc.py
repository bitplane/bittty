"""OSC (Operating System Command) controls: the table from command number to operation.

An OSC is OSC, a decimal command number, ``;``, the command's text, and ST (or BEL).
The number names the control; each control decodes the text into its operation's
arguments.
"""

from __future__ import annotations

import re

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


# ConEmu numbers its OSC 9 commands 1 to 12 (progress is 4, the working directory 9), and
# Windows Terminal takes them from it; iTerm2's OSC 9 is a notification's text.
_CONEMU = re.compile(r"(?:[1-9]|1[0-2])(?:;|$)")


def iterm2_notification(data: str) -> tuple | None:
    """OSC 9 ; text — unless it is one of ConEmu's commands, which are not notifications."""
    return None if _CONEMU.match(data) else (data,)


def kitty_notification(data: str) -> tuple:
    """OSC 99 ; metadata ; payload."""
    _, _, body = data.partition(";")
    return (body or data,)


def rxvt_notification(data: str) -> tuple | None:
    """OSC 777 ; notify ; title ; body. Its other commands (VTE's precmd, preexec, container) are not notifications."""
    parts = data.split(";")
    return ("; ".join(parts[1:]),) if len(parts) >= 3 and parts[0] == "notify" else None


def _numbered(number: int):
    return lambda data: (number, data)


# xterm's dynamic colours: OSC n ; spec sets (or, with ?, queries) colour n, and each
# further spec in the same control the next colour up; OSC n+100 resets colour n.
# number -> (palette slot, what an unset colour reports instead). The text colours are
# never unset: resetting them restores the model's colour.
DYNAMIC_COLORS = {  # xterm's dynamic colours: the palette's roles (bittty.palette.ROLES)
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

# number -> (operation name, text decoder). A decoder returns None for text its command does not take.
OSC_COMMANDS = {
    0: ("SET_ICON_AND_WINDOW_TITLE", text),
    1: ("SET_ICON_TITLE", text),
    2: ("SET_WINDOW_TITLE", text),
    4: ("OSC_SET_PALETTE", text),  # n ; spec [; n ; spec ...] — set or query palette entries
    5: ("OSC_SPECIAL_COLOR", text),  # n ; spec — set or query a special colour (bold, underline, ...)
    6: ("OSC_SPECIAL_COLOR_ENABLE", text),  # n ; 0|1 — enable or disable a special colour
    7: ("OSC_CWD", text),  # the working directory, as a file:// URI
    8: ("OSC_HYPERLINK", hyperlink),
    9: ("OSC_NOTIFY", iterm2_notification),  # iTerm2 desktop notification
    **{number: ("OSC_DYNAMIC_COLOR", _numbered(number)) for number in DYNAMIC_COLORS},
    22: ("OSC_POINTER_SHAPE", text),  # the mouse pointer's shape
    50: ("OSC_FONT", text),  # set or query the font
    52: ("OSC_CLIPBOARD", clipboard),
    99: ("OSC_NOTIFY", kitty_notification),
    104: ("OSC_RESET_PALETTE", text),  # [n ; ...] — reset the listed palette entries, or all
    105: ("OSC_RESET_SPECIAL_COLOR", text),
    **{number + 100: ("OSC_RESET_DYNAMIC_COLOR", _numbered(number)) for number in DYNAMIC_COLORS},
    133: ("OSC_SHELL_MARK", text),  # FinalTerm shell integration: prompt and command marks
    777: ("OSC_NOTIFY", rxvt_notification),
}


def parse_osc_operation(content: str, raw: str) -> Operation:
    """The operation an OSC's content (between introducer and terminator) names."""
    number, _, data = content.partition(";")
    try:
        command = int(number)
    except ValueError:
        return Operation("OSC_INVALID", (content,), raw)
    name, decode = OSC_COMMANDS.get(command, (None, None))
    args = decode(data) if decode is not None else None
    if args is None:
        return Operation("OSC_UNHANDLED", (command, data), raw)
    return Operation(name, args, raw)
