"""Query operation handler for the current board state."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..keyboard.keys import KeyEvent
from ..keyboard.termcap import TERMCAP_KEYS
from ..operations import Operation, param
from ..options import (
    DEC_CONFORMANCE,
    DEC_CURSOR_STYLE,
    DEC_DISPLAYED_EXTENT,
    DEC_EXTENDED_CPR,
    DEC_LOCK_KEY_STYLE,
    DEC_PAGE_WIDTH,
    DEC_PROTECTION,
    DEC_RECTANGLE_ATTRIBUTES,
    DEC_SCREEN_LINES,
    DEC_SCROLL_SPEED,
    DEC_STATUS_LINE,
    DEC_TERMINAL_STATE,
    DEC_UPSS,
    KITTY_TERMINFO,
    LINUX_CONTROLS,
    TMUX_CONTROLS,
    URXVT_CONTROLS,
    VTE_CONTROLS,
    VTE_TERMCAP,
    XTERM_EXTRAS,
    XTERM_MODIFY_KEYS,
    XTERM_TERMCAP,
)
from ..parser import Parser
from ..style import common_style, style_to_ansi
from ..terminfo import TERMCAP, Entry, lookup
from .base import Device
from .modes import DECLRMM

if TYPE_CHECKING:
    from .board import Board


# DECRQSS > Pm m and > Pm f: a key resource or its format, named by the first number and answered
# with m (xterm 407's misc.c). Not modifyStringKeys.
_KEY_RESOURCE = re.compile(r">0*([0-9]{1,4})[0-9;]*([mf])")
_REPORTED_RESOURCES = (0, 1, 2, 3, 4, 6, 7)

# kitty's termcap names that ncurses has not, for the strikeout (terminfo.py, termcap_aliases).
_KITTY_TERMCAP = {"Ts": "smxx", "Te": "rmxx"}
_KITTY_ESCAPES = (re.compile(r"\\([0-7]{3})"), re.compile(r"\\[eE]"))


def _kitty_capability(entry: Entry, name: str) -> str | None:
    """A number or string of kitty's entry by its terminfo name, else its termcap name; a string
    without parameters decoded as kitty decodes it, octal escapes then \\E."""
    if name not in entry.numbers and name not in entry.strings:
        name = _KITTY_TERMCAP.get(name) or TERMCAP.get(name, name)
    if name in entry.numbers:
        return str(entry.numbers[name])
    value = entry.strings.get(name)
    if value is None or "%" in value:
        return value
    octal, escape = _KITTY_ESCAPES
    return escape.sub("\x1b", octal.sub(lambda match: chr(int(match[1], 8)), value))


def _capability_name(token: str) -> str | None:
    """An XTGETTCAP name from its hex, or None if it is not ASCII in hex."""
    try:
        return bytes.fromhex(token).decode("ascii")
    except ValueError:
        return None


# VTE's keymap has no F36 to F63, though its table names them (xtermcap.cc).
_VTE_SILENT_KEYS = frozenset(f"f{n}" for n in range(36, 64))


# style_to_ansi writes extended colours in their semicolon forms.
_INDEXED_COLOR = re.compile(r"\b([345]8);5;(\d+)")
_DIRECT_COLOR = re.compile(r"\b([345]8);2;(\d+);(\d+);(\d+)")


# xterm's OSC 60: its categories of op that are allowed. bittty does all but pass a paste's
# controls through, which it changes to spaces (InputDevice.input_paste).
_ALLOWED = "allowColorOps,allowFontOps,allowMouseOps,allowTcapOps,allowTitleOps,allowWindowOps"
_WINDOW_OPS = (
    "RestoreWin,MinimizeWin,SetWinPosition,SetWinSizePixels,RaiseWin,LowerWin,RefreshWin,SetWinSizeChars,"
    "MaximizeWin,FullscreenWin,GetWinState,GetWinPosition,GetWinSizePixels,GetWinSizeChars,GetScreenSizeChars,"
    "GetIconTitle,GetWinTitle,PushTitle,PopTitle,SetWinLines,ColumnMode"
)
_WINDOW = (
    f"{_WINDOW_OPS},SetXprop,GetSelection,SetSelection,GetChecksum,SetChecksum",
    f"{_WINDOW_OPS},GetChecksum,SetChecksum,GetSelection,SetSelection,SetXprop",
)
_MOUSE = "X10,Locator,VT200Click,VT200Hilite,AnyButton,AnyEvent,FocusEvent,Extended,SGR,URXVT,AlternateScroll"
_CONTROLS = (
    "NUL,SOH,STX,ETX,EOT,ENQ,ACK,BEL,BS,HT,LF,VT,FF,CR,SO,SI,DLE,DC1,DC2,DC3,DC4,NAK,SYN,ETB,CAN,EM,SUB,ESC,FS,GS,"
    "RS,US,NL,C0,DEL,STTY"
)
# OSC 61 and 62, by category (named in any case): the ops xterm 407's resources disallow, which an
# allowed category overrides, and every op the category has. Its answers, captured.
_NO_OPS = ("", "")
_OPS = {
    "allowcolorops": ("SetColor,GetColor,GetAnsiColor",) * 2,
    "allowfontops": ("SetFont,GetFont",) * 2,
    "allowmouseops": (_MOUSE, _MOUSE),
    "allowpastecontrols": ("NUL,EOT,ENQ,BS,ESC,DEL,STTY", _CONTROLS),
    "allowtcapops": ("SetTcap,GetTcap",) * 2,
    "allowwinops": _WINDOW,
    "allowwindowops": _WINDOW,
}


def _bit_field(*flags) -> str:
    """A DEC report's flag character: 0x40 plus bit n for each set flag n."""
    return chr(0x40 | sum(1 << bit for bit, on in enumerate(flags) if on))


def _flags_of(field: int, count: int) -> tuple[bool | None, ...]:
    """The first count flags of a report's bit field, as style flags (True or None)."""
    return tuple(True if field >> bit & 1 else None for bit in range(count))


class QueryDevice(Device):
    """Applies terminal query operations to the current board implementation."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.modes = board.modes
        self.da1 = board.model.da1_response  # the Terminal ID's, which DECTID chooses
        self.handlers = {
            "CPR": self.report_cursor_position,
            "DSR": self.report_device_status,
            "DA1": self.report_primary_device_attributes,
            "DECID": self.report_primary_device_attributes,
            "DA2": self.report_secondary_device_attributes,
            "DA3": self.report_tertiary_device_attributes,
            "DECRQM": self.report_mode_status,
            "DECRQM_ANSI": self.report_mode_status,
            "DECRQSS": self.report_status_string,
            "DECRQPSR": self.report_presentation_state,
            "DECRSPS_CIR": self.restore_cursor_information,
            "DECRSPS_TABS": lambda op: setattr(
                board.cursor, "tab_stops", {stop - 1 for stop in op.args[0] if 0 < stop <= board.width}
            ),
            "DECSCL": self.set_conformance_level,
            "DECRQCRA": self.request_checksum,
        }
        provides = board.model.provides
        if board.model.terminal_ids:
            self.handlers["DECTID"] = self.select_terminal_id
        if board.model.version is not None:
            self.handlers["XTVERSION"] = self.report_version
        if TMUX_CONTROLS in provides:
            self.handlers["DECRQM"] = self.report_tmux_mode
        if VTE_CONTROLS in provides:
            self.handlers["DECRQCRA"] = lambda op: board.reply(f"\x1bP{param(op.args[0], 0, 0)}!~0000\x1b\\")
            self.handlers["DECRQPSR"] = lambda op: op.args[0] in (1, 2) and board.reply("\x1bP0$u\x1b\\")
        if LINUX_CONTROLS in board.model.provides:  # vt.c csi_DEC: the ? forms answer as the others
            self.handlers["DSR_DEC_STATUS"] = self.report_device_status
            self.handlers["DECXCPR"] = self.report_cursor_position
        if URXVT_CONTROLS in board.model.provides:
            self.handlers["CPR"] = self.report_screen_position
            self.handlers["URXVT_VERSION"] = self.report_urxvt_version
        # XTGETTCAP, in whichever form the terminal answers it; the others never had it.
        for capability, handler in (
            (XTERM_TERMCAP, self.request_termcap),
            (VTE_TERMCAP, self.request_vte_termcap),
            (KITTY_TERMINFO, self.request_terminfo),
        ):
            if capability in board.model.provides:
                self.handlers["XTGETTCAP"] = handler
        # DECRQSS: each setting's current parameters, answered with the request as final, for the
        # settings of the controls the model has.
        blitter = board.blitter
        self._status_reporters = {
            "m": self._sgr_status,
            "r": lambda: f"{blitter.scroll_top + 1};{blitter.scroll_bottom + 1}",
        }
        for has, request, reporter in (
            (
                DECLRMM in board.model.settable_modes,
                "s",
                lambda: f"{blitter.left_margin + 1};{blitter.right_margin + 1}",
            ),
            (24 in board.model.window_ops, "t", lambda: str(self.board.height)),  # DECSLPP
            (DEC_SCREEN_LINES in provides, "*|", lambda: str(self.board.height)),  # DECSNLS
            (DEC_SCROLL_SPEED in provides, " p", lambda: board.console.scroll_speed_status()),  # DECSSCLS
            (DEC_PAGE_WIDTH in provides, "$|", lambda: str(self.board.width)),  # DECSCPP
            (DEC_CURSOR_STYLE in provides, " q", self._cursor_style_status),
            (DEC_LOCK_KEY_STYLE in provides, " v", lambda: str(board.keyboard.lock_style)),  # DECSLCK
            (DEC_PROTECTION in provides, '"q', lambda: "1" if self.board.style.current.protected else "0"),
            (DEC_CONFORMANCE in provides, '"p', lambda: f"{board.conformance_level};{0 if board.c1_eightbit else 1}"),
            (
                DEC_RECTANGLE_ATTRIBUTES in provides,
                "*x",
                lambda: "2" if blitter.attr_change_extent == "rectangle" else "0",
            ),
        ):
            if has:
                self._status_reporters[request] = reporter
        if TMUX_CONTROLS in provides:
            self._status_reporters = {" q": self._cursor_style_status}
        if board.model.bell_volumes:
            self._status_reporters[" t"] = lambda: str(board.console.speaker.warning_volume)  # DECSWBV
            self._status_reporters[" u"] = lambda: str(board.console.speaker.margin_volume)  # DECSMBV
        if XTERM_EXTRAS in board.model.provides:
            self.handlers["XTREPORTSGR"] = self.report_rendition
            self.handlers["XTQALLOWED"] = lambda op: self._report_ops(op, 60, _ALLOWED)
            self.handlers["XTQDISALLOWED"] = lambda op: self._report_ops(
                op, 61, _OPS.get(op.args[0].lower(), _NO_OPS)[0]
            )
            self.handlers["XTQALLOWABLE"] = lambda op: self._report_ops(
                op, 62, _OPS.get(op.args[0].lower(), _NO_OPS)[1]
            )
            self._status_reporters[">t"] = lambda: ";".join(str(int(mode)) for mode in board.title.modes)
        if DEC_DISPLAYED_EXTENT in board.model.provides:
            self.handlers["DECRQDE"] = self.report_displayed_extent
        if DEC_EXTENDED_CPR in board.model.provides:
            self.handlers["DECXCPR"] = self.report_extended_cursor_position
        if DEC_TERMINAL_STATE in board.model.provides:
            self.handlers["DECRQTSR"] = self.report_terminal_state
            self.handlers["DECRSTS"] = self.restore_terminal_state
        if DEC_STATUS_LINE in board.model.provides:
            self._status_reporters["$~"] = lambda: str(blitter.status_type)  # DECSSDT
            self._status_reporters["$}"] = lambda: str(int(blitter.status_active))  # DECSASD

    def _report_ops(self, operation: Operation, number: int, ops: str) -> None:
        """XTQALLOWED, XTQDISALLOWED, XTQALLOWABLE: OSC 60 takes no category, 61 and 62 need one.
        Ended as the request was."""
        if bool(operation.args[0]) == (number == 60):
            return
        self.board.answer_osc(operation, f"{number};{ops}" if ops else str(number))

    def report_version(self, operation: Operation) -> None:
        """XTVERSION (CSI > q) — reply DCS > | name version ST."""
        self.board.reply(f"\x1bP>|{self.board.model.version}\x1b\\")

    def _cursor_report(self) -> str:
        """The cursor's row and column, 1-based, from the margins under origin mode (xterm 407)."""
        board, cursor, blitter = self.board, self.board.cursor, self.board.blitter
        row, column = cursor.y + 1, cursor.display_x + 1
        if board.modes.origin_mode:
            row, column = row - blitter.scroll_top, column - blitter.left_margin
        return f"{row};{column}"

    def report_cursor_position(self, operation: Operation) -> None:
        self.board.reply(f"\033[{self._cursor_report()}R")

    def report_screen_position(self, operation: Operation) -> None:
        """urxvt's CPR: the row and column on the screen, whatever DECOM says (scr_report_position)."""
        cursor = self.board.cursor
        self.board.reply(f"\033[{cursor.y + 1};{cursor.display_x + 1}R")

    def report_urxvt_version(self, operation: Operation) -> None:
        """OSC 702 ; ? — urxvt's name, argv[0]'s (urxvt), and its version's major and first minor
        digit. The answer ends with the request's last character: BEL, 0x9C, or the ESC of ESC \
        alone (command.C, get_to_st and process_xterm_seq)."""
        if operation.args[0] == "?":
            self.board.answer_osc(operation, "702;rxvt-unicode;urxvt;9;3")

    def report_extended_cursor_position(self, operation: Operation) -> None:
        """DECXCPR — the cursor position and the page it is on."""
        page = f";{self.board.blitter.page_number}" if self.board.has_feature("DECXCPR_PAGE") else ""
        self.board.reply(f"\033[?{self._cursor_report()}{page}R")

    def report_device_status(self, operation: Operation) -> None:
        self.board.reply("\033[0n")

    def reset(self, hard: bool = True) -> None:
        """RIS recalls Set-Up, and the Terminal ID with it (VT510 RM); DECSTR leaves it."""
        if hard:
            self.da1 = self.board.model.da1_response

    def select_terminal_id(self, operation: Operation) -> None:
        """DECTID: the primary DA of the terminal it names. An ID the model does not list changes nothing."""
        self.da1 = self.board.model.terminal_ids.get(operation.args[0], self.da1)

    def report_primary_device_attributes(self, operation: Operation) -> None:
        """DA1 and DECID. In VT100 mode a VT220's Set-Up Terminal ID other than its own answers instead."""
        model = self.board.model
        vt100_mode = model.vt100_mode_da1 is not None and self.board.conformance_level == 61
        self.board.reply(model.vt100_mode_da1 if vt100_mode else self.da1)

    def report_secondary_device_attributes(self, operation: Operation) -> None:
        response = self.board.model.da2_response
        if response is not None:
            self.board.reply(response)

    def report_tertiary_device_attributes(self, operation: Operation) -> None:
        response = self.board.model.da3_response
        if response is not None:
            self.board.reply(response)

    def report_tmux_mode(self, operation: Operation) -> None:
        """DECRQM as tmux 3.6a answers it: for five modes only, and for no others at all."""
        if operation.args[0] in (12, 1004, 1006, 2004, 2031):
            self.report_mode_status(operation)

    def report_mode_status(self, operation: Operation) -> None:
        mode, private = operation.args
        status = self.modes.mode_status(private, mode)
        prefix = "?" if private else ""
        self.board.reply(f"\033[{prefix}{mode};{status}$y")

    def report_status_string(self, operation: Operation) -> None:
        """DECRQSS — answer a request for the current value of a setting."""
        request = operation.args[0]
        if request == '"p' and not self.board.has_feature("DECRQSS_DECSCL"):
            return
        setting = self._status_string(request)
        board = self.board
        settings = (
            (setting,)
            if setting is not None
            else board.comm.status_strings(request) or board.printer.status_strings(request)
        )
        modern = self.board.model.decrqss_valid_is_one
        if settings is not None:
            for value in settings:
                self.board.reply(f"\x1bP{int(modern)}$r{value}\x1b\\")
            return
        self.board.reply(f"\x1bP{int(not modern)}$r\x1b\\")  # no setting, as xterm 407, kitty and DEC send

    def _status_string(self, request: str) -> str | None:
        """A setting's parameters between the request's private marker and its final characters."""
        reporter = self._status_reporters.get(request)
        if reporter is None:
            return self._key_resource_status(request)
        marker = request[0] if request[0] in "<=>?" else ""
        return marker + reporter() + request[len(marker) :]

    def _key_resource_status(self, request: str) -> str | None:
        match = _KEY_RESOURCE.fullmatch(request)
        if match is None or XTERM_MODIFY_KEYS not in self.board.model.provides:
            return None
        resource, keyboard = int(match[1]), self.board.keyboard
        if resource not in _REPORTED_RESOURCES:
            return None
        resources = keyboard.modify_keys if match[2] == "m" else keyboard.format_keys
        return f">{resource};{resources[resource]}m"

    def _sgr_status(self) -> str:
        return self._rendition(self.board.style.ink)

    def report_rendition(self, operation: Operation) -> None:
        """XTREPORTSGR — the rendition every cell of a rectangle shares, as an SGR."""
        styles = self.board.blitter.rectangle_styles(operation.args[0])
        self.board.reply(f"\x1b[{self._rendition(common_style(styles)) if styles else '0'}m")

    @staticmethod
    def _rendition(style) -> str:
        """A rendition as xterm reports it: reset first, colours from 16 up in their colon forms."""
        ansi = style_to_ansi(style)
        params = _INDEXED_COLOR.sub(r"\1:5:\2", _DIRECT_COLOR.sub(r"\1:2::\2:\3:\4", ansi[2:-1]))
        return f"0;{params}" if params else "0"

    def _cursor_style_status(self) -> str:
        base = {"block": 1, "underline": 3, "bar": 5}.get(self.board.cursor.shape, 1)
        return str(base if self.board.modes.cursor_blinking else base + 1)

    def report_displayed_extent(self, operation: Operation) -> None:
        """DECRQDE — the display's size, its top-left in page memory (always 1;1: no panning) and page."""
        board = self.board
        page = 1 if board.blitter.in_alt_screen else board.blitter.shown_page + 1
        board.reply(f'\x1b[{board.height};{board.width};1;1;{page}"w')

    def report_terminal_state(self, operation: Operation) -> None:
        """DECRQTSR 1 — DECTSR: the hex of the control functions that re-establish this state.
        DECRQTSR 2 — DECCTR: the colour map, on a model whose text and images share one (VT340)."""
        report, space = operation.args
        if report == 1:
            data = self._terminal_state().encode().hex().upper()
            self.board.reply(f"\x1bP1$s{data}\x1b\\")
        elif report == 2 and self.board.graphics.colour_map:
            self.board.graphics.report_colour_table(space)

    def _terminal_state(self) -> str:
        """Modes, margins, renditions and settings, then the cursor and tab stops (restored last:
        setting origin mode or a margin homes the cursor)."""
        board, blitter = self.board, self.board.blitter
        modes = board.modes.restorable_states()
        parts = [f"\x1b[{'?' * private}{number}{'hl'[not on]}" for private, number, on in modes]
        parts.append(f"\x1b[{blitter.scroll_top + 1};{blitter.scroll_bottom + 1}r")
        if board.modes.left_right_margin_mode:
            parts.append(f"\x1b[{blitter.left_margin + 1};{blitter.right_margin + 1}s")
        parts.append(f"\x1b[{2 if blitter.attr_change_extent == 'rectangle' else 0}*x")
        parts.append(f"\x1b[{self._cursor_style_status()} q\x1b[{self._sgr_status()}m")
        if DEC_STATUS_LINE in board.model.provides:
            parts.append(f"\x1b[{blitter.status_type}$~")
        if DEC_UPSS in board.model.provides:
            parts.append(board.charset.preferred_assignment())
        parts.append(f"\x1bP1$t{self._cursor_information()}\x1b\\\x1bP2$t{self._tab_stops()}\x1b\\")
        return "".join(parts)

    def restore_terminal_state(self, operation: Operation) -> None:
        """DECRSTS 1 — replay a DECTSR; one that is not hex is ignored whole."""
        try:
            data = bytes.fromhex(operation.args[0]).decode()
        except ValueError:
            return
        Parser(self.board).feed(data)

    def report_presentation_state(self, operation: Operation) -> None:
        """DECRQPSR — cursor information (1, DECCIR) or tab stops (2, DECTABSR); anything else is ignored."""
        ps = operation.args[0]
        reporter = {1: self._cursor_information, 2: self._tab_stops}.get(ps)
        if reporter:
            self.board.reply(f"\x1bP{ps}$u{reporter()}\x1b\\")

    def _cursor_information(self) -> str:
        """DECCIR: position, page, rendition, protection, flags, invoked and designated G-sets."""
        board, cursor, charset = self.board, self.board.cursor, self.board.charset
        style = board.style.current
        srend = _bit_field(style.bold, style.underline, style.blink, style.reverse)
        satt = _bit_field(style.protected)
        sflag = _bit_field(
            board.modes.origin_mode, charset.single_shift == 2, charset.single_shift == 3, cursor.wrap_pending
        )
        scss = _bit_field(*(designation.startswith("96") for designation in charset.g_sets))
        designations = "".join(designation.removeprefix("96") for designation in charset.g_sets)
        position = f"{cursor.y + 1};{cursor.display_x + 1};{board.blitter.page_number}"
        shifts = f"{charset.gl};{charset.gr}"
        return f"{position};{srend};{satt};{sflag};{shifts};{scss};{designations}"

    def restore_cursor_information(self, operation: Operation) -> None:
        """DECRSPS 1 — restore a DECCIR report; one placing the cursor off the screen is rejected whole."""
        row, column, page, srend, satt, sflag, gl, gr, scss, designators = operation.args
        board, cursor, charset = self.board, self.board.cursor, self.board.charset
        if not (0 < row <= board.height and 0 < column <= board.width):
            return
        board.blitter.move_to_page(page - 1)
        board.modes.set_mode(6, bool(sflag & 1), private=True)  # DECOM first: setting it homes the cursor
        cursor.set_position(column - 1, row - 1)
        if sflag & 8:
            cursor.arm_pending_wrap()
        bold, underline, blink, reverse = _flags_of(srend, 4)
        board.style.current = board.style.current.replace(
            bold=bold, underline=underline, blink=blink, reverse=reverse, protected=_flags_of(satt, 1)[0]
        )
        charset.single_shift = {2: 2, 4: 3}.get(sflag & 6)
        charset.gl, charset.gr = gl, gr
        for index, (designator, is_96) in enumerate(zip(designators[:4], _flags_of(scss, 4))):
            charset.designate(index, ("96" if is_96 else "") + designator)

    def _tab_stops(self) -> str:
        """DECTABSR: the tab stop columns, one-based and separated by '/'."""
        return "/".join(str(stop + 1) for stop in sorted(self.board.cursor.tab_stops))

    def set_conformance_level(self, operation: Operation) -> None:
        """DECSCL — set the conformance level and C1 transmission. Below VT200 (62), soft sets are not taken.

        As in xterm, a VT200-or-later level selects 8-bit controls unless the second parameter is 1.
        """
        params, board = operation.args[0], self.board
        board.blitter.select_active_display(False)  # DECSCL leaves the status line (VT510)
        if not params or params[0] is None:
            return
        level, levels = params[0], board.model.levels
        if levels is not None:  # none above its own, and no level 2 on a VT300: it selects level 3
            level = next((step for step in levels.steps if step >= level), None) if level >= 61 else None
            if level is None:
                return
            board.reset(hard=levels.hard_reset)
        board.select_level(level)
        board.c1_eightbit = level > 61 and (*params, None)[1] != 1

    def request_checksum(self, operation: Operation) -> None:
        """DECRQCRA — reply DCS Pid ! ~ HHHH ST with a 16-bit checksum of a rectangle.

        This is the DEC character-value form: the negated sum of the codepoints in
        the area, masked to 16 bits. (xterm can fold SGR attributes in too; that is a
        model detail we can add when a terminal needs it.)
        """
        params = operation.args[0]

        pid = param(params, 0, 0)
        page = self.board.blitter.page_at(param(params, 1, 1))
        total = 0
        for x, y in self.board.blitter.rectangle_cells(params, 2):
            char = page.get_cell(x, y)[1]
            total += ord(char) if char else 0x20
        self.board.reply(f"\x1bP{pid}!~{(-total) & 0xFFFF:04X}\x1b\\")

    def request_termcap(self, operation: Operation) -> None:
        """XTGETTCAP — termcap and terminfo capabilities, by their names in hex, as xterm 407
        answers them: in one reply, `DCS 1 + r name=value ; ... ST`, the values in hex, up to the
        first name it does not know; a first name unknown is `DCS 0 + r ST`. The names are the
        terminal's name (TN, name), its colours (Co, colors, RGB), and the keys, each answered
        with what the key sends now (bittty.keyboard.termcap)."""
        tokens, answered = operation.args[0].split(";"), []
        for token in tokens:
            value = self._termcap(token)
            if value is None:
                break
            answered.append(f"{token}={value.hex().upper()}")
        if not answered:
            self.board.reply("\x1bP0+r\x1b\\")
            return
        stopped = ";" if len(answered) < len(tokens) else ""  # xterm leaves the separator before the unknown name
        self.board.reply(f"\x1bP1+r{';'.join(answered)}{stopped}\x1b\\")

    def request_vte_termcap(self, operation: Operation) -> None:
        """XTGETTCAP as VTE answers it (vteseq.cc, XTERM_RQTCAP): xterm's names and reply, but every
        name is tried, and those it has no value for are left out: a name it does not know, one not
        in hex or naming a byte above 0x7F, and a key that sends nothing. Each name goes back as it
        was sent; with none answered, `DCS 0 + r ST`. The colours are always 256 and RGB 8, and TN is TERM."""
        answered = []
        for token in operation.args[0].split(";"):
            value = self._vte_termcap(token)
            if value:
                answered.append(f"{token}={value.hex().upper()}")
        self.board.reply(f"\x1bP1+r{';'.join(answered)}\x1b\\" if answered else "\x1bP0+r\x1b\\")

    def _vte_termcap(self, token: str) -> bytes | None:
        name = _capability_name(token)
        if name in ("TN", "name"):
            return self.board.model.term.encode()
        value = {"Co": "256", "colors": "256", "RGB": "8"}.get(name)
        if value is not None:
            return value.encode()
        key = TERMCAP_KEYS.get(name)
        return None if key is None or key[0] in _VTE_SILENT_KEYS else self.board.keyboard.sends(KeyEvent(*key))

    def request_terminfo(self, operation: Operation) -> None:
        """XTGETTCAP as kitty answers it (terminfo.py, get_capabilities): from the model's own terminfo
        entry, a reply for each name, `DCS 1 + r name=value ST` with the value in lower-case hex, a
        flag with no value, a name it has not `DCS 0 + r name ST`, stopping at a name not in hex.

        A termcap name is looked up among the numbers and strings, so a flag answers only to its
        terminfo name. A string with no parameters (no %) has its \\E and octal escapes decoded,
        and nothing else; one with parameters is answered as written. kitty's own queries,
        kitty-query-* and query-os-name, are not answered: the board knows neither."""
        board = self.board
        entry = lookup(board.model.term)
        for token in operation.args[0].split(";"):
            try:
                name = bytes.fromhex(token).decode()
            except ValueError:
                return
            if name in ("TN", "name"):
                value = board.model.term
            elif name in entry.flags:
                board.reply(f"\x1bP1+r{token}\x1b\\")
                continue
            else:
                value = _kitty_capability(entry, name)
            if value is None:
                board.reply(f"\x1bP0+r{token}\x1b\\")
            else:
                board.reply(f"\x1bP1+r{token}={value.encode().hex()}\x1b\\")

    def _termcap(self, token: str) -> bytes | None:
        """A capability's value, by its name in hex; None if the name is not one."""
        name = _capability_name(token)
        if name is None:
            return None
        model = self.board.model
        colours = {"monochrome": "2", "16": "16"}.get(model.color_depth, "256")
        term = model.term_name or model.name
        value = {"TN": term, "name": term, "Co": colours, "colors": colours}.get(name)
        if name == "RGB" and model.color_depth == "truecolor":
            value = "8"  # eight bits for each of red, green and blue; xterm gives one number when they agree
        if value is not None:
            return value.encode()
        key = TERMCAP_KEYS.get(name)
        return None if key is None else self.board.keyboard.sends(KeyEvent(*key))
