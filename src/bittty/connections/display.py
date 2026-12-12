"""The display port: the board's jack toward the terminal (chrome).

Three things cross it. Present events go down, pushed: what would otherwise be lost.
Input goes up. And the screen is read across it, pulled: what is still there, read on
the terminal's own cadence. A terminal needs nothing from the board but this jack and
the board's power switch (start_process/stop_process).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from ..text.linux_attributes import CUR_SW, complemented, soft_cursor

if TYPE_CHECKING:
    from ..caps import TerminalCaps
    from ..devices.board import Board
    from ..devices.palette import PaletteDevice
    from ..graphics.image import Band
    from ..keyboard.keys import KeyEvent
    from ..marks import Mark
    from ..mouse import MouseEvent
    from ..present import Notification, PresentEvent
    from ..graphics.soft_fonts import Glyph
    from ..style import Style
    from ..graphics.tek import Lettering, Vector
    from ..video import Line, Video


@runtime_checkable
class Presentable(Protocol):
    """A terminal (chrome) that receives discrete present events from the board."""

    # Whether it wants RowsScrolledOff. Copying each row as it leaves costs the board
    # time on every line feed, so a terminal with no scrollback to fill says no.
    keeps_scrollback: bool

    def present(self, event: PresentEvent) -> None:
        """Handle one present event."""

    def recall_rows(self, count: int, columns: int) -> Sequence[Line]:
        """Asked only of one that keeps scrollback, as the screen grows: the newest rows it kept, up to
        `count` of them `columns` wide, oldest first, whole lines only; it forgets them."""


@runtime_checkable
class Screen(Protocol):
    """What a terminal reads to paint: the displayed page and where to draw the cursor.

    The board's DisplayPort is one; anything else that can answer these (a recording
    played back without a board, say) can stand in for it.
    """

    @property
    def width(self) -> int:
        """Columns on the page."""

    @property
    def height(self) -> int:
        """Rows on the page."""

    @property
    def page(self) -> Video:
        """The page on display: read it, never write it. Its generations say which rows changed."""

    @property
    def cursor(self) -> tuple[int, int] | None:
        """The cursor's (column, row) on the displayed page, or None when none should be drawn."""

    @property
    def palette(self) -> PaletteDevice:
        """The colours the page is drawn in: read it, never write it."""

    def glyph(self, char: str) -> Glyph | None:
        """A soft character's pixels (see `bittty.graphics.soft_fonts`), or None for one undefined or not
        soft: draw an undefined one (`soft_fonts.is_soft`) as `soft_fonts.ERROR`."""

    def bands(self, lines: Sequence[Line]) -> list[tuple[Band, ...]]:
        """The bands to draw on lines shown one above the other, from the page or history: each
        line's own, and what the board works out from the lines as they are drawn, as kitty
        does: the images Unicode placeholders show, and placements relative to others. A cell
        that is a placeholder (`kitty_graphics.PLACEHOLDER`) is drawn blank, its image over it."""


class DisplayPort:
    """The board's jack toward the terminal (chrome); mirrors HostPort.

    The name is the video-connector pun, kept on purpose: the one place
    "display" survives in board vocabulary. Full duplex: the board pushes
    discrete present events down; the terminal sends input events, focus
    changes, and capability reports up. When no terminal is attached
    present() is a no-op, so the board runs headless exactly as before.
    """

    def __init__(self, board: Board, terminal: Presentable | None = None) -> None:
        self.board = board
        self.terminal = terminal

    def attach(self, terminal: Presentable) -> None:
        """Attach a terminal (chrome) to receive present events."""
        self.terminal = terminal

    def detach(self) -> None:
        """Detach the current terminal."""
        self.terminal = None

    @property
    def connected(self) -> bool:
        """Whether a terminal (chrome) is attached."""
        return self.terminal is not None

    @property
    def keeps_scrollback(self) -> bool:
        """Whether the attached terminal wants the rows that scroll off the top."""
        return self.terminal is not None and self.terminal.keeps_scrollback

    def present(self, event: PresentEvent) -> None:
        """Forward a present event to the attached terminal, if any."""
        if self.terminal is not None:
            self.terminal.present(event)

    def recall_rows(self, count: int) -> Sequence[Line]:
        """Up to `count` of the newest rows the terminal kept, to show again as the screen grows; none
        from one that keeps none."""
        return self.terminal.recall_rows(count, self.board.width) if self.keeps_scrollback else ()

    # --- the screen, read by the terminal (chrome) --- #

    @property
    def width(self) -> int:
        return self.board.width

    @property
    def height(self) -> int:
        return self.board.height

    @property
    def page(self) -> Video:
        return self.board.blitter.main_page  # never the status line: board.capture_status_line() reads that

    def glyph(self, char: str) -> Glyph | None:
        return self.board.fonts.glyph(char)

    def bands(self, lines: Sequence[Line]) -> list[tuple[Band, ...]]:
        return self.board.kitty_graphics.bands(lines)

    @property
    def tube(self) -> list[Vector | Lettering] | None:
        """What is drawn on the Tektronix 4014's tube while it has the child's output (mode 38),
        oldest first; None while the VT grammar has it."""
        tek = self.board.tek
        return tek.drawn if tek.active else None

    @property
    def cursor(self) -> tuple[int, int] | None:
        """Where the cursor is drawn, or None while nothing is: DECTCEM, or linux's size 1 without
        its software cursor."""
        board = self.board
        cursor = board.cursor
        if not (board.modes.cursor_visible and board.blitter.cursor_on_display):
            return None
        if cursor.shape is None and not cursor.cursor_type & CUR_SW:
            return None
        return cursor.display_x, cursor.y

    @property
    def cursor_shape(self) -> str | None:
        """What to draw at the cursor: a block, underline or bar (DECSCUSR), or the linux console's
        lower third, lower half or two thirds of the cell; None, nothing but the soft cursor."""
        return self.board.cursor.shape

    @property
    def soft_cursor(self) -> Style | None:
        """The linux console's software cursor (CSI ? 16 c): the style to draw the cell under the
        cursor in, as well as the shape; None without one."""
        cursor_type = self.board.cursor.cursor_type
        position = self.cursor
        if not cursor_type & CUR_SW or position is None:
            return None
        style, _ = self.page.get_cell(*position)
        return soft_cursor(style, cursor_type)

    def pointer(self, x: int, y: int) -> tuple[str, Style] | None:
        """How the linux console draws gpm's mouse pointer on cell x, y: its character and style with
        the cell's screen word XORed with the pointer's mask (CSI ? Ps ; Ps m). None on a terminal
        that leaves the pointer to the chrome."""
        mask = self.board.mouse.pointer_mask
        if mask is None:
            return None
        style, char = self.page.get_cell(x, y)
        return complemented(char, style, mask)

    @property
    def contexts(self) -> tuple[Mark, ...]:
        """The open OSC 3008 contexts, outermost first: the mark of each one's start (bittty.marks).
        The marks on the rows say who wrote them; this says who is writing now, even after a reset
        has cleared the page."""
        return tuple(self.board.contexts.open)

    # --- the console's timings, read by the terminal (chrome) when it arms its timers --- #

    @property
    def blank_timeout(self) -> int:
        """Minutes without a key before the screen blanks (linux setterm 9, DECCRTSM); 0 never."""
        return self.board.console.blank_timeout

    @property
    def powerdown_timeout(self) -> int:
        """Minutes more, once blanked, before the monitor powers down (linux setterm 14); 0 never."""
        return self.board.console.vesa_powerdown

    @property
    def palette(self) -> PaletteDevice:
        return self.board.palette

    @property
    def cursor_blinking(self) -> bool:
        """Whether the cursor blinks (xterm mode 12, DECSCUSR's odd shapes)."""
        return self.board.modes.cursor_blinking

    # --- what the terminal needs to decode its venue's input --- #

    @property
    def kitty_flags(self) -> int:
        """The Kitty keyboard enhancements the child has asked for, on the active screen."""
        return self.board.keyboard.kitty_flags

    @property
    def keyboard_selected(self) -> bool:
        """Whether an xterm keyboard (Sun/HP/SCO/legacy/VT220) replaces the model's keymap."""
        return self.board.keyboard.keyboard_selected

    @property
    def escape_is_key(self) -> bool:
        """Whether a lone ESC is a key press rather than a sequence's start (mintty 7727/7728)."""
        modes = self.board.modes
        return modes.application_escape or modes.escape_sends_fs

    # --- receive side: events from the terminal (chrome), straight to the devices --- #

    def input_key(self, event: KeyEvent) -> None:
        """A key the chrome saw pressed, repeated or released."""
        self.board.keyboard.input_key(event)

    def input_text(self, text: str) -> None:
        """Committed text supplied by the chrome."""
        self.board.keyboard.input_text(text)

    def input(self, data: str) -> None:
        """Keystrokes from the terminal, translated per keyboard modes."""
        self.board.keyboard.input(data)

    def input_crosshair(self, x: int, y: int) -> None:
        """Where the user has the Tektronix 4014's crosshair (GIN), in its units: 0-4095 across from
        the left, 0-3071 up from the bottom."""
        self.board.tek.point_crosshair(x, y)

    def input_paste(self, text: str, *, phase: str = "complete") -> None:
        """Pasted text from the terminal, bracketed per mode 2004."""
        self.board.keyboard.input_paste(text, phase)

    def input_mouse(self, event: MouseEvent) -> None:
        """What the pointer did: pressed, released or moved, where, with which modifiers held."""
        self.board.mouse.input_mouse(event)

    def notification_activated(self, notification: Notification, button: int = 0) -> None:
        """The user activated a notification the board presented, or its button (from 1)."""
        self.board.notifications.activated(notification, button)

    def notification_closed(self, notification: Notification) -> None:
        """A notification the board presented closed, however it came to (TerminalCaps.notification_closes)."""
        self.board.notifications.closed(notification)

    def set_focus(self, focused: bool) -> None:
        """The box gained or lost focus."""
        self.board.set_focus(focused)

    def set_caps(self, caps: TerminalCaps) -> None:
        """The terminal reports what its venue can do."""
        self.board.set_caps(caps)

    def resize(self, width: int, height: int) -> None:
        """Report a completed outer-terminal resize to the board."""
        self.board.chrome_resized(width, height)
