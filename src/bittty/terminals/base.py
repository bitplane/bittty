"""The Terminal abstract base: the chrome a human looks at.

A concrete terminal *is-a* Terminal and *has-a* Board (composition), which it is
given or builds. It plugs itself into the board's display port and talks to the
board only through it (`self.port`): present events arrive at typed hooks, input
and TerminalCaps go up, and the screen is read from it, with `damaged_rows()`
saying what to repaint. Given a scrollback store, it keeps the rows that scroll
off the board there and can show history above the screen. It keeps the selection a human
makes over history and the screen (`selection`), and moves it as history is forgotten. Every hook defaults to a no-op, so
adding a new event type can never break an existing terminal — it just grows
the surface with another optional override.

The board never imports this module: the boundary only ever runs
terminal -> board, never the reverse.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..caps import TerminalCaps
from ..present import (
    AmbiguousWidthChanged,
    Bell,
    ChildExited,
    Fault,
    ChromeResourcesChanged,
    ClipboardChanged,
    FileReceived,
    ConsoleRequest,
    CrtChanged,
    CursorBlinkChanged,
    CursorVisibilityChanged,
    CwdChanged,
    TermpropChanged,
    UserVarChanged,
    ViewScrollRequest,
    FontChanged,
    GraphemeClusteringChanged,
    AppIdChanged,
    KeyboardIndicatorChanged,
    ProgrammableLedsChanged,
    TekModeChanged,
    KeyboardLockChanged,
    MouseCaptureChanged,
    MarkPlaced,
    Notification,
    NotificationClosed,
    PointerModeChanged,
    PointerShapeChanged,
    PresentEvent,
    ProgressChanged,
    ReverseScreenChanged,
    RowsScrolledOff,
    ScreenChanged,
    ScrollbackCleared,
    SmoothScrollChanged,
    StatusLineChanged,
    TimeOfDayLoaded,
    SyncOutputChanged,
    TitleChanged,
    WindowRequest,
    WindowStateChanged,
    XPropertyChanged,
)
from ..video import Cell
from .scrollback import Scrollback, ScrollbackLine, rows_of
from .selection import CELL, WORD_CHARACTERS, Document, Point, Selection

if TYPE_CHECKING:
    from ..connections import DisplayPort
    from ..devices.board import Board
    from ..marks import Mark
    from ..video import Line, Video


class Terminal:
    """Abstract base for terminals (chrome). Compose a Board; override the hooks you need."""

    # True to be sent RowsScrolledOff and ScrollbackCleared: set when given a store.
    keeps_scrollback = False
    word_characters = WORD_CHARACTERS  # the punctuation a double click takes in as part of a word

    def __init__(self, board: Board, scrollback: Scrollback | None = None) -> None:
        self.board = board
        self.scrollback = scrollback
        self.caps = TerminalCaps.unknown()  # what the venue can do, as last pushed
        self.keeps_scrollback = scrollback is not None
        # Scrolled back, the top row shown, as (line, row within it) so it holds still
        # as output arrives and as the width changes; None shows the live screen.
        self.view_top: tuple[int, int] | None = None
        self._seen_page: Video | None = None  # the page painted last
        self._seen_gen = -1  # its generation when painted
        self._seen_scrolled = 0  # and how far it had scrolled
        self._selection: Selection | None = None

    @property
    def port(self) -> DisplayPort:
        """The jack to the board: input goes up it, and the screen (a connections.Screen) is read from it."""
        return self.board.display

    def damaged_rows(self) -> Sequence[int]:
        """The rows of the displayed page changed since the last call; all of them after a page flip or a scroll.

        Call it once per paint (or `damage()` instead): asking is what marks the rows seen.
        """
        scrolled, rows = self.damage()
        return range(self.port.page.height) if scrolled else rows

    def damage(self) -> tuple[int, Sequence[int]]:
        """How far the displayed page scrolled up since the last call (down is negative), and the rows
        changed once the shown screen is scrolled to match; every row, unscrolled, after a page flip.

        A terminal that can scroll what it shows does, then paints only these rows.
        Call it once per paint (or `damaged_rows()` instead): asking is what marks the rows seen.
        """
        page = self.port.page
        scrolled = page.scrolled - self._seen_scrolled
        if page is not self._seen_page or abs(scrolled) >= page.height:
            scrolled, rows = 0, range(page.height)
        else:
            rows = page.changed_rows(self._seen_gen)
        self._seen_page, self._seen_gen, self._seen_scrolled = page, page.observe(), page.scrolled
        return scrolled, rows

    # --- the view: history above the screen --- #

    def view_offset(self) -> int:
        """How many rows the view sits above the live screen."""
        if self.view_top is None:
            return 0
        history = self.scrollback.width(self.port.width)
        line, within = self.view_top
        top = history.row_for(max(line, self.scrollback.first)) + within
        return max(0, len(history) - top)

    def scroll_view(self, rows: int) -> None:
        """Move the view `rows` down (negative: back into history), no further than either end."""
        history = self.scrollback.width(self.port.width)
        top = max(0, len(history) - self.view_offset() + rows)
        self.view_top = history.line_at(top) if top < len(history) else None
        self._seen_page = None  # everything shown moves

    def scroll_to_bottom(self) -> None:
        """Show the live screen."""
        if self.view_top is not None:
            self.view_top, self._seen_page = None, None

    def view_rows(self) -> list[Sequence[Cell]]:
        """The rows to show, top to bottom: history the view is scrolled over, then the screen."""
        port = self.port
        offset = self.view_offset()
        history = self.scrollback.width(port.width) if offset else ()
        shown = min(offset, port.height)
        top = len(history) - offset
        above = [history[row] for row in range(top, top + shown)]
        return above + [port.page.line(y).cells for y in range(port.height - shown)]

    # --- the selection: what a human marks to copy --- #

    def document(self) -> Document:
        """The rows a selection is made over, numbered as a venue showing history numbers its rows."""
        port = self.port
        return Document(self.scrollback, port.page, port.width, self.word_characters)

    @property
    def selection(self) -> Selection | None:
        """The selection; gone once the width changes, as history re-wraps under it."""
        if self._selection is not None and self._selection.columns != self.port.width:
            self._selection = None
        return self._selection

    def select(self, anchor: Point, head: Point | None = None, unit: str = CELL, block: bool = False) -> None:
        """Select from anchor to head (anchor alone: a click), snapping to `unit` (selection.CELL, WORD or LINE)."""
        self._selection = Selection.of(self.document(), anchor, anchor if head is None else head, unit, block)

    def clear_selection(self) -> None:
        self._selection = None

    def selected_text(self) -> str:
        """The text selected, as xterm copies it; empty with nothing selected."""
        selection = self.selection
        return "" if selection is None else selection.text(self.document())

    # --- wiring --- #

    def attach(self) -> None:
        """Plug this terminal into its board's display port."""
        self.board.display.attach(self)

    def detach(self) -> None:
        """Unplug from the board's display port."""
        self.board.display.detach()

    def set_caps(self, caps: TerminalCaps) -> None:
        """Push the real terminal's capabilities down to the board."""
        self.caps = caps
        self.board.display.set_caps(caps)

    # --- present dispatch --- #

    def present(self, event: PresentEvent) -> None:
        """Route a present event to its typed hook (unknown types are ignored)."""
        handler = _DISPATCH.get(type(event))
        if handler is not None:
            handler(self, event)

    # --- hooks (all default no-op; override what you care about) --- #

    def on_screen_changed(self) -> None: ...

    def on_rows_scrolled_off(self, lines: tuple[Line, ...]) -> None:
        """Keep the rows in the scrollback, a line's end without its trailing blanks, and keep the selection
        on its text as the oldest history is forgotten."""
        selection = self.selection
        held = len(self.scrollback.width(self.port.width)) if selection is not None else 0
        for line in lines:
            row = ScrollbackLine.of(line.cells, not line.wrapped, line.attribute, line.bands, line.marks)
            self.scrollback.append(row, line.wrapped)
        if selection is not None:
            forgotten = held + len(lines) - len(self.scrollback.width(self.port.width))
            self._selection = selection.moved(-forgotten)

    def on_scrollback_cleared(self) -> None:
        self.scrollback.clear()
        self.view_top, self._seen_page = None, None
        self._selection = None

    def recall_rows(self, count: int, columns: int) -> list[Line]:
        """The screen grew: give back the newest lines of history that fit in `count` rows `columns`
        wide, whole, as rows oldest first, and forget them. A view on them returns to the screen."""
        store = self.scrollback
        taken: list[list[Line]] = []
        while store.end > store.first and (needed := rows_of(store.line(store.end - 1).width, columns)) <= count:
            goes_on = store.open  # the head of the line the screen starts with: its rows wrap on to it
            taken.append(store.pop().rows(columns, goes_on))
            count -= needed
        if self.view_top is not None and self.view_top[0] >= store.end:
            self.view_top = None
        self._seen_page = None
        return [row for rows in reversed(taken) for row in rows]

    def on_view_scroll(self, rows: int) -> None:
        """The child moves the view: this terminal's own, over its scrollback."""
        self.scroll_view(rows)

    def on_child_exited(self, returncode: int | None) -> None: ...
    def on_fault(self, error: Exception) -> None: ...
    def on_bell(self) -> None: ...
    def on_title(self, title: str, icon_title: str) -> None: ...
    def on_notify(self, notification: Notification) -> None:
        """Show a desktop notification; hand it back to display.notification_activated and
        notification_closed when the user activates it or it closes."""

    def on_notification_closed(self, id: str) -> None:
        """The child closed the notification with this id."""

    def on_progress(self, state: str, percent: int) -> None: ...
    def on_clipboard(self, selection: str, text: str) -> None: ...
    def on_file(self, name: str, data: bytes) -> None: ...
    def on_mark(self, mark: Mark, row: int, column: int) -> None:
        """A shell marked a cell; video keeps the mark (Video.marks), so this is for acting at once."""

    def on_pointer(self, shape: str) -> None: ...
    def on_font(self, font: str, style: str) -> None: ...
    def on_cwd(self, cwd: str) -> None: ...
    def on_user_var(self, name: str, value: str) -> None: ...
    def on_termprop(self, name: str, value: str | int | tuple[int, int, int] | None) -> None: ...
    def on_x_property(self, name: str, value: str | None) -> None: ...
    def on_window_request(self, kind: str) -> None: ...
    def on_keyboard_lock(self, locked: bool) -> None: ...
    def on_keyboard_indicator(self, num_lock: bool, caps_lock: bool, scroll_lock: bool) -> None: ...
    def on_programmable_leds(self, leds: tuple[bool, ...]) -> None: ...
    def on_tek(self, active: bool, crosshair: bool) -> None: ...
    def on_app_id(self, app_id: str | None) -> None: ...
    def on_window_state(self, event: WindowStateChanged) -> None: ...
    def on_console_request(self, kind: str, index: int) -> None: ...
    def on_mouse_capture(self, mode: str) -> None: ...
    def on_cursor_visible(self, visible: bool) -> None: ...
    def on_cursor_blink(self, enabled: bool) -> None: ...
    def on_reverse_screen(self, enabled: bool) -> None: ...
    def on_sync_output(self, enabled: bool) -> None: ...
    def on_ambiguous_width(self, width: int) -> None: ...
    def on_grapheme_clustering(self, enabled: bool) -> None: ...
    def on_status_line(self, kind: str) -> None: ...
    def on_time_of_day(self, hour: int, minute: int) -> None: ...
    def on_pointer_mode(self, mode: int) -> None: ...
    def on_chrome_resources(self, enabled: frozenset[str]) -> None: ...
    def on_smooth_scroll(self, enabled: bool, lines_per_second: int) -> None: ...
    def on_crt(self, interlace: bool, overscan: bool, blank_timeout: int) -> None: ...


# Event type -> adapter unpacking its fields into the corresponding hook.
_DISPATCH = {
    ScreenChanged: lambda d, e: d.on_screen_changed(),
    RowsScrolledOff: lambda d, e: d.on_rows_scrolled_off(e.lines),
    ScrollbackCleared: lambda d, e: d.on_scrollback_cleared(),
    ViewScrollRequest: lambda d, e: d.on_view_scroll(e.rows),
    ChildExited: lambda d, e: d.on_child_exited(e.returncode),
    Fault: lambda d, e: d.on_fault(e.error),
    Bell: lambda d, e: d.on_bell(),
    TitleChanged: lambda d, e: d.on_title(e.title, e.icon_title),
    Notification: lambda d, e: d.on_notify(e),
    NotificationClosed: lambda d, e: d.on_notification_closed(e.id),
    ProgressChanged: lambda d, e: d.on_progress(e.state, e.percent),
    ClipboardChanged: lambda d, e: d.on_clipboard(e.selection, e.text),
    FileReceived: lambda d, e: d.on_file(e.name, e.data),
    MarkPlaced: lambda d, e: d.on_mark(e.mark, e.row, e.column),
    PointerShapeChanged: lambda d, e: d.on_pointer(e.shape),
    FontChanged: lambda d, e: d.on_font(e.font, e.style),
    CwdChanged: lambda d, e: d.on_cwd(e.cwd),
    UserVarChanged: lambda d, e: d.on_user_var(e.name, e.value),
    TermpropChanged: lambda d, e: d.on_termprop(e.name, e.value),
    XPropertyChanged: lambda d, e: d.on_x_property(e.name, e.value),
    WindowRequest: lambda d, e: d.on_window_request(e.kind),
    KeyboardLockChanged: lambda d, e: d.on_keyboard_lock(e.locked),
    KeyboardIndicatorChanged: lambda d, e: d.on_keyboard_indicator(e.num_lock, e.caps_lock, e.scroll_lock),
    ProgrammableLedsChanged: lambda d, e: d.on_programmable_leds(e.leds),
    TekModeChanged: lambda d, e: d.on_tek(e.active, e.crosshair),
    AppIdChanged: lambda d, e: d.on_app_id(e.app_id),
    WindowStateChanged: lambda d, e: d.on_window_state(e),
    ConsoleRequest: lambda d, e: d.on_console_request(e.kind, e.index),
    MouseCaptureChanged: lambda d, e: d.on_mouse_capture(e.mode),
    CursorVisibilityChanged: lambda d, e: d.on_cursor_visible(e.visible),
    CursorBlinkChanged: lambda d, e: d.on_cursor_blink(e.enabled),
    ReverseScreenChanged: lambda d, e: d.on_reverse_screen(e.enabled),
    SyncOutputChanged: lambda d, e: d.on_sync_output(e.enabled),
    AmbiguousWidthChanged: lambda d, e: d.on_ambiguous_width(e.width),
    GraphemeClusteringChanged: lambda d, e: d.on_grapheme_clustering(e.enabled),
    StatusLineChanged: lambda d, e: d.on_status_line(e.kind),
    TimeOfDayLoaded: lambda d, e: d.on_time_of_day(e.hour, e.minute),
    PointerModeChanged: lambda d, e: d.on_pointer_mode(e.mode),
    ChromeResourcesChanged: lambda d, e: d.on_chrome_resources(e.enabled),
    SmoothScrollChanged: lambda d, e: d.on_smooth_scroll(e.enabled, e.lines_per_second),
    CrtChanged: lambda d, e: d.on_crt(e.interlace, e.overscan, e.blank_timeout),
}
