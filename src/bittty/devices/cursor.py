"""Cursor operation handler for the current board state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..options import LINUX_CONTROLS, URXVT_CONTROLS
from ..style import Style
from .base import Device
from .charset import POWER_ON_CHARSETS

if TYPE_CHECKING:
    from .board import Board


# vt.c's cursor sizes (CUR_SIZE in a cursor type) and the shapes they draw, size 1 none at all.
# Size 0, and any not here, is cur_default's: an underline.
_LINUX_SIZES = {1: None, 2: "underline", 3: "lower third", 4: "lower half", 5: "two thirds", 6: "block"}
_CUR_DEFAULT = 2  # vt.c cur_default, CUR_UNDERLINE, a boot parameter


@dataclass(frozen=True, slots=True)
class SavedCursor:
    """What DECSC saves and DECRC restores; the defaults are what DECRC restores unsaved."""

    x: int = 0
    y: int = 0
    wrap_pending: bool = False
    style: Style = Style()  # the rendition, with DECSCA protection
    origin_mode: bool = False
    charsets: tuple = POWER_ON_CHARSETS  # GL, GR and the G0-G3 designations


class CursorDevice(Device):
    """Owns cursor state and applies cursor operations."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.x = 0
        self.y = 0
        unsaved = SavedCursor(charsets=board.charset.power_on)
        self.saved = {False: unsaved, True: unsaved}  # per screen: alternate?
        # What the chrome draws: block, underline or bar (DECSCUSR), or one of linux's sizes; None, nothing.
        self.shape: str | None = "block"
        self.cursor_type = 0  # linux's (CSI ? c), whose low byte turns on and qualifies the software cursor
        self.tab_stops = set(range(8, board.width, 8))
        self._wrap_pending = False
        self._wrap_left = 0
        self._wrap_right = board.width
        self._wrap_y = 0
        self.handlers = {
            "CUP": lambda op: self.move_to(*op.args),
            "HVP": lambda op: self.move_to(*op.args),
            "CUU": lambda op: self.move_up(op.args[0]),
            "CUD": lambda op: self.move_down(op.args[0]),
            "CUF": lambda op: self.move_forward(op.args[0]),
            "CUB": lambda op: self.move_back(op.args[0]),
            "CHA": lambda op: self.move_to(op.args[0], None),
            "HPA": lambda op: self.move_to(op.args[0], None),
            "HPR": lambda op: self.move_by(op.args[0], 0),
            "VPA": lambda op: self.move_to(None, op.args[0]),
            "VPR": lambda op: self.move_by(0, op.args[0]),
            "CNL": lambda op: self.next_line(op.args[0]),
            "CPL": lambda op: self.previous_line(op.args[0]),
            "HPB": lambda op: self.move_back(op.args[0]),
            "VPB": lambda op: self.move_up(op.args[0]),
            "CHT": lambda op: self.forward_tab(op.args[0]),
            "CBT": lambda op: self.backward_tab(op.args[0]),
            "TBC": lambda op: self.clear_tab_stop(op.args[0]),
            "CTC": lambda op: self.tab_control(op.args[0]),
            "DECST8C": lambda op: self.reset_tab_stops(),
            "DECSCUSR": lambda op: self.set_cursor_style(op.args[0]),
            "DECBI": lambda op: self.back_index(),
            "DECFI": lambda op: self.forward_index(),
            "SAVE": lambda op: self.save(),
            "RESTORE": lambda op: self.restore(),
        }
        self._saves_modes = board.model.saves_cursor_modes
        self._linux_cursor = LINUX_CONTROLS in board.model.provides
        if self._linux_cursor:
            self.handlers["LINUX_CURSOR"] = lambda op: self.set_cursor_type(*op.args)
            self.set_cursor_type(0)
        if not board.model.moves_stop_at_margins:  # each a CUP to an offset
            self.handlers["CUU"] = lambda op: self.move_by(0, -op.args[0])
            self.handlers["CUD"] = self.handlers["VPR"] = lambda op: self.move_by(0, op.args[0])
            self.handlers["CNL"] = lambda op: self.move_by(-self.display_x, op.args[0])
            self.handlers["CPL"] = lambda op: self.move_by(-self.display_x, -op.args[0])
        if URXVT_CONTROLS in board.model.provides:  # TBC 5 clears every stop, as 3 does
            self.handlers["TBC"] = lambda op: self.clear_tab_stop(3 if op.args[0] == 5 else op.args[0])
            self.handlers["VPR"] = lambda op: self.move_down(op.args[0])  # command.C: CUD, and HPR CUF
            self.handlers["HPR"] = lambda op: self.move_forward(op.args[0])

    def set_position(self, x: int | None, y: int | None) -> None:
        """Move cursor to an absolute, clamped terminal position."""
        self.cancel_pending_wrap()
        if x is not None:
            self.x = max(0, min(x, self.board.width - 1))
        if y is not None:
            self.y = max(0, min(y, self.board.blitter.rows - 1))

    def vt52_position(self, row: int, column: int) -> None:
        """VT52 ESC Y — a row or column off the screen leaves that coordinate alone (xterm 407)."""
        board = self.board
        x = column if 0 <= column < board.width else self.display_x
        self.set_position(x, row if 0 <= row < board.blitter.rows else self.y)

    def move_to(self, x: int | None, y: int | None) -> None:
        """Apply a CUP/HVP/CHA/HPA/VPA move, honouring origin mode (DECOM).

        Under origin mode the row is relative to the scroll region's top and the
        column to the left margin, each clamped within its margins.
        """
        self.cancel_pending_wrap()
        if self.board.modes.origin_mode:
            screen = self.board.blitter
            if y is not None:
                self.y = max(screen.scroll_top, min(screen.scroll_top + y, screen.scroll_bottom))
            if x is not None:
                self.x = max(screen.left_margin, min(screen.left_margin + x, screen.right_margin))
            return
        self.set_position(x, y)

    def clamp_to_terminal(self) -> None:
        """Clamp the current position after terminal dimensions change."""
        self.set_position(self.x, self.y)
        self.tab_stops = {stop for stop in self.tab_stops if stop < self.board.width}

    def move_by(self, columns: int, rows: int) -> None:
        """HPR and VPR: CUP to an offset from the cursor, so only origin mode's margins stop them (xterm 407)."""
        x, y = self.display_x + columns, self.y + rows
        if self.board.modes.origin_mode:
            x -= self.board.blitter.left_margin
            y -= self.board.blitter.scroll_top
        self.move_to(x, y)

    # CUU, CUD, CUF and CUB stop at a margin the cursor starts on or inside of, else at the screen's
    # edge; the other axis's margins don't matter (xterm 407).

    def move_up(self, count: int) -> None:
        self.cancel_pending_wrap()
        top = self.board.blitter.scroll_top
        self.y = max(top if self.y >= top else 0, self.y - count)

    def move_down(self, count: int) -> None:
        self.cancel_pending_wrap()
        bottom = self.board.blitter.scroll_bottom
        self.y = min(bottom if self.y <= bottom else self.board.blitter.rows - 1, self.y + count)

    def move_forward(self, count: int) -> None:
        self.cancel_pending_wrap()
        right = self.board.blitter.right_margin
        self.x = min(right if self.x <= right else self.board.width - 1, self.x + count)

    def move_back(self, count: int) -> None:
        """CUB and BS: left to the left margin, or to the screen's edge from left of it. With
        autowrap and reverse wraparound, on past it to the right margin of the row above: with 45
        only if that row wrapped, with 1045 any row, the top margin's going to the bottom margin.
        As xterm 407's CursorBack does, quirks and all: from a pending wrap two of the count go
        without moving, and a failed reverse wrap from below the bottom margin leaves the cursor
        a row up."""
        screen, modes = self.board.blitter, self.board.modes
        pending = self._pending_wrap_is_valid()
        self.cancel_pending_wrap()
        left = screen.left_margin if self.x >= screen.left_margin else 0
        extended = modes.auto_wrap and modes.extended_reverse_wraparound
        if not (extended or (modes.auto_wrap and modes.reverse_wraparound)):
            self.x = max(left, self.x - count)
            return

        right, top, bottom = screen.right_margin, screen.scroll_top, screen.scroll_bottom
        x, y = self.x, self.y
        if pending:
            count -= 1
        else:
            x -= 1
        while True:
            if x < left:
                if extended and y == top:
                    y = bottom
                elif y == 0:  # no row above: xterm 407 reads past its screen here, and crashes
                    x = left
                    break
                elif extended or screen.current_page.is_line_wrapped(y - 1):
                    y -= 1
                else:
                    if y > bottom:
                        y -= 1
                    x = left
                    break
                x = right
            walk = x - left + 1  # the count it takes to pass the left margin
            if count - 1 < walk:
                x -= max(count - 1, 0)
                break
            x -= walk
            count -= walk
        self.x, self.y = x, y

    def carriage_return(self) -> None:
        """Move to the left margin, or to the screen edge from left of it (xterm 407)."""
        left = self.board.blitter.left_margin
        self.cancel_pending_wrap()
        self.x = left if self.x >= left else 0

    def set_right_to_left(self, enabled: bool) -> None:
        """DECRLM: CR goes to the right-most column and BS moves right."""
        self.cancel_pending_wrap()
        if enabled:
            self.carriage_return = self._carriage_return_right_to_left
            self.backspace = self._backspace_right_to_left
        else:
            self.__dict__.pop("carriage_return", None)
            self.__dict__.pop("backspace", None)

    def _right_most(self) -> int:
        """The right margin, or the screen edge from right of it."""
        right = self.board.blitter.right_margin
        return right if self.x <= right else self.board.width - 1

    def _carriage_return_right_to_left(self) -> None:
        self.cancel_pending_wrap()
        self.x = self._right_most()

    def _backspace_right_to_left(self) -> None:
        self.cancel_pending_wrap()
        self.x = min(self.x + 1, self._right_most())

    def cancel_pending_wrap(self) -> None:
        """Clear delayed wrap without changing the physical cursor column."""
        if self._pending_wrap_is_valid():
            self.x = self._wrap_right - 1
        self._wrap_pending = False

    def mark_pending_wrap(self, bounds: tuple[int, int]) -> None:
        """Record delayed wrap after filling the active right margin."""
        self._wrap_pending = True
        self._wrap_left, self._wrap_right = bounds
        self._wrap_y = self.y

    def arm_pending_wrap(self) -> None:
        """Re-arm delayed wrap if the cursor sits in the last column of its margins (a restored report)."""
        bounds = self.write_bounds()
        if self.x == bounds[1] - 1:
            self.x = bounds[1]
            self.mark_pending_wrap(bounds)

    def _pending_wrap_is_valid(self) -> bool:
        return self._wrap_pending and self.x == self._wrap_right and self.y == self._wrap_y

    @property
    def wrap_pending(self) -> bool:
        """Whether the next printable character wraps first (the last column was just filled)."""
        return self._pending_wrap_is_valid()

    @property
    def display_x(self) -> int:
        """Physical cursor column, hiding the internal delayed-wrap sentinel."""
        if self._pending_wrap_is_valid():
            return self._wrap_right - 1
        return min(self.x, self.board.width - 1)

    def write_bounds(self) -> tuple[int, int]:
        """Return the active printable column interval as ``[left, right)``."""
        if self._pending_wrap_is_valid():
            return self._wrap_left, self._wrap_right
        self._wrap_pending = False
        # On any row (xterm 407): text runs to the right margin from its left, else to the
        # screen edge, and wraps to the left margin either way.
        screen = self.board.blitter
        right = screen.right_margin + 1 if self.x <= screen.right_margin else self.board.width
        return screen.left_margin, right

    def _within_horizontal_margins(self) -> bool:
        """Whether the cursor's physical column lies within the left and right margins."""
        screen = self.board.blitter
        return screen.left_margin <= self.display_x <= screen.right_margin

    def line_feed(self, is_wrapped: bool = False, print_trigger: str | None = None) -> None:
        """Move down one line, scrolling the region from its bottom margin; from outside the left and
        right margins the cursor stops there instead (xterm 407)."""
        if self.board.printer.auto_print and print_trigger is not None:
            self.board.printer.auto_print_line(self.y, print_trigger)
        screen = self.board.blitter
        within_columns = self._within_horizontal_margins()
        if is_wrapped:
            screen.current_page.set_line_wrapped(self.y)
        self.cancel_pending_wrap()
        if self.y == screen.scroll_bottom:
            if within_columns:
                screen.scroll(1)
        elif self.y < self.board.blitter.rows - 1:
            # Below the bottom margin the cursor still advances (bounded by the
            # screen); it only scrolls when sitting on the margin itself.
            self.y += 1

        if self.board.modes.linefeed_newline_mode:
            self.carriage_return()

    def forward_index(self) -> None:
        """DECFI: move right, or at the right margin pan the scroll region's rows within the margins
        one column left, leaving a wrap pending. From outside the region's rows it does nothing.

        At the page's right edge a DEC terminal ignores it (VT510 manual); xterm 407 pans there
        too, and right of the margins moves as CUF does (util.c, xtermColIndex).
        """
        column, screen = self.display_x, self.board.blitter
        if column == self.board.width - 1 and not self.board.model.indexes_pan_at_page_edge:
            return
        if column == screen.right_margin:
            self._pan_index(1)
        else:
            self.move_forward(1)

    def back_index(self) -> None:
        """DECBI: move left, or at the left margin pan the scroll region's rows within the margins
        one column right, as DECFI pans them left, and with the same rule at the page's left edge.
        Left of the margins it moves as CUB does, reverse wraparound and all."""
        column, screen = self.display_x, self.board.blitter
        if column == 0 and not self.board.model.indexes_pan_at_page_edge:
            return
        if column == screen.left_margin:
            self._pan_index(-1)
        else:
            self.move_back(1)

    def _pan_index(self, columns: int) -> None:
        screen = self.board.blitter
        if screen.scroll_top <= self.y <= screen.scroll_bottom:
            screen.pan(columns)

    def reverse_index(self) -> None:
        """Move up one line, scrolling down from the top margin; from outside the left and right
        margins the cursor stops there instead (xterm 407)."""
        screen = self.board.blitter
        within_columns = self._within_horizontal_margins()
        self.cancel_pending_wrap()
        if self.y == screen.scroll_top:
            if within_columns:
                screen.scroll(-1)
        elif self.y > 0:
            self.y -= 1

    def backspace(self) -> None:
        """Move cursor back one position, including enabled reverse wrapping."""
        self.move_back(1)

    def set_tab_stop(self, x: int | None = None) -> None:
        """Set a horizontal tab stop at the given column."""
        if x is None:
            x = self.x
        if 0 <= x < self.board.width:
            self.tab_stops.add(x)

    def next_tab_stop(self, column: int) -> int:
        """Return the next horizontal tab stop after column, but none past the right margin, even
        from right of it, where it is behind the cursor (xterm 407)."""
        right = self.board.blitter.right_margin
        for stop in sorted(self.tab_stops):
            if stop > column:
                return min(stop, right)
        return right

    def horizontal_tab(self) -> None:
        """Advance to the next horizontal tab stop; one with nowhere to go leaves a pending wrap (xterm).

        xterm's more(1) fix (mode 41) wraps a pending wrap first, as TabNext does: index, column 0,
        then tab from there, so a full-width line followed by a tabbed one keeps its leading tab.
        """
        modes = self.board.modes
        if modes.more_fix and modes.auto_wrap and self.wrap_pending:
            self.line_feed()
            self.x = 0
        column = self.display_x
        stop = self.next_tab_stop(column)
        if stop != column:
            self.cancel_pending_wrap()
            self.x = stop

    def previous_tab_stop(self) -> int:
        """Return the nearest tab stop left of the cursor, or column 0."""
        for stop in sorted(self.tab_stops, reverse=True):
            if stop < self.x:
                return stop
        return 0

    def forward_tab(self, count: int) -> None:
        """CHT — advance `count` tab stops.

        A line holds at most one tab stop per column, and advancing past the
        last one leaves the cursor on it, so any count beyond the width is
        indistinguishable from the width. Clamping says so rather than looping
        a billion times on a count that came off the wire.
        """
        for _ in range(min(count, self.board.width)):
            self.horizontal_tab()

    def backward_tab(self, count: int) -> None:
        """CBT — retreat `count` tab stops, past the left margin unless origin mode holds it (xterm 407)."""
        self.cancel_pending_wrap()
        left = self.board.blitter.left_margin if self.board.modes.origin_mode else 0
        # Bounded for the same reason as CHT: retreating past the first tab
        # stop parks the cursor at `left` and it stays there.
        for _ in range(min(count, self.board.width)):
            self.x = max(left, self.previous_tab_stop())

    def clear_tab_stop(self, mode: int) -> None:
        """TBC — clear the tab stop at the cursor (0) or all tab stops (3); xterm 407 does nothing for others."""
        if mode == 3:
            self.tab_stops.clear()
        elif mode == 0:
            self.tab_stops.discard(self.x)

    def tab_control(self, mode: int) -> None:
        """CTC — set (0) or clear (2) a tab stop at the cursor, or clear all (5)."""
        if mode == 0:
            self.set_tab_stop()
        elif mode == 2:
            self.tab_stops.discard(self.x)
        elif mode == 5:
            self.tab_stops.clear()

    def reset_tab_stops(self) -> None:
        """DECST8C — reset to a tab stop every 8 columns."""
        self.tab_stops = set(range(8, self.board.width, 8))

    def next_line(self, count: int) -> None:
        """CNL — move to the first column, `count` lines down (no scroll)."""
        self.move_down(count)
        self.carriage_return()

    def previous_line(self, count: int) -> None:
        """CPL — move to the first column, `count` lines up (no scroll)."""
        self.move_up(count)
        self.carriage_return()

    def set_cursor_style(self, style: int) -> None:
        """DECSCUSR — set cursor shape and blink from the style parameter."""
        shapes = {0: "block", 1: "block", 2: "block", 3: "underline", 4: "underline", 5: "bar", 6: "bar"}
        self.shape = shapes.get(style, "block")
        self.board.modes.set_cursor_blinking(style in (0, 1, 3, 5))

    def set_cursor_type(self, size: int, change: int = 0, set_bits: int = 0) -> None:
        """CSI ? Ps ; Ps ; Ps c, linux's (vt.c csi_DEC): the cursor type, CUR_MAKE of the three; 0
        is cur_default. Its size is the shape (_LINUX_SIZES), and 16 in it (CUR_SW) turns on the software
        cursor, which draws the cell under it in other colours (linux_attributes.soft_cursor)."""
        self.cursor_type = (size | change << 8 | set_bits << 16) & 0xFFFFFFFF if size else _CUR_DEFAULT
        self.shape = _LINUX_SIZES.get(self.cursor_type & 15, "underline")

    def prepare_for_text_write(self) -> tuple[int, int]:
        """Apply delayed wrapping or clipping and return active ``[left, right)`` bounds."""
        screen = self.board.blitter
        if (
            not self._wrap_pending
            and screen.left_margin == 0
            and screen.right_margin == self.board.width - 1
            and self.x < self.board.width
        ):
            # Ordinary full-width output stays on the shortest path.
            return 0, self.board.width
        left, right = self.write_bounds()
        pending = self._pending_wrap_is_valid()
        if not pending and self.x < right:
            return left, right
        if self.board.modes.auto_wrap:
            self.line_feed(is_wrapped=True, print_trigger="\n")
            self.x = left
        else:
            self.cancel_pending_wrap()
            self.x = right - 1
        return left, right

    def advance_after_text_write(self, character_count: int, bounds: tuple[int, int] | None = None) -> None:
        """Advance by terminal columns after printable text."""
        if character_count <= 0:
            return
        left, right = bounds if bounds is not None else (0, self.board.width)
        self.x += character_count
        if self.x >= right:  # armed even under DECAWM reset, as in xterm; the next write decides
            self.mark_pending_wrap((left, right))

    def save(self) -> None:
        """DECSC — save the cursor state for this screen."""
        board = self.board
        self.saved[board.blitter.in_alt_screen] = SavedCursor(
            self.display_x,
            self.y,
            self.wrap_pending,
            board.style.current,
            board.modes.origin_mode,
            board.charset.save(),
        )

    def restore(self) -> None:
        """DECRC — restore this screen's saved cursor state, or the defaults if none was saved."""
        board = self.board
        saved = self.saved[board.blitter.in_alt_screen]
        if self._saves_modes:
            board.modes.set_mode(6, saved.origin_mode, private=True)  # first: setting DECOM homes the cursor
        self.set_position(saved.x, saved.y)
        if saved.wrap_pending and self._saves_modes:
            self.arm_pending_wrap()
        board.style.current = saved.style
        board.charset.restore(saved.charsets)

    def reset(self, hard: bool = True) -> None:
        """Clear saved state; a hard reset also homes the cursor and restores default tab stops.

        DECSTR leaves the cursor, and any pending wrap, where it is (xterm 407).
        """
        unsaved = SavedCursor(charsets=self.board.charset.power_on)
        self.saved = {False: unsaved, True: unsaved}
        if hard:
            self.set_position(0, 0)
            self.tab_stops = set(range(8, self.board.width, 8))
            if self._linux_cursor:  # reset_terminal: cur_default
                self.set_cursor_type(0)
