"""StdioTerminal: the reference terminal, whose venue is this process's stdio.

Composes a Board (never subclasses it) and drives the real outer terminal:
raw-mode stdin and the framing of what it sends, ANSI rendering to stdout, resize
handling, and mouse, keyboard and Unicode-policy mirroring. Discrete side-effects
arrive through the Terminal hooks.
"""

from __future__ import annotations

import asyncio
import codecs
import logging
import os
import platform
import re
import select
import shutil
import signal
import sys
from collections.abc import Sequence
from dataclasses import replace
from functools import lru_cache

from ..devices.board import Board
from ..graphics.image import Band, Placement
from ..keyboard.keys import KeyEvent, KeyModifiers
from ..keyboard.kitty import ALL_FLAGS, KittyFlags, decode_key
from ..mouse import MouseButton, MouseEvent, button_from_xterm
from ..style import Style
from ..video import Cell, render_cells
from .base import Terminal
from .colors import REDUCED, in_palette, reduce_cells
from .probe import COLOUR_QUERY, REPLIES, REPLY, parse_colours, probe_caps
from .raster import HALF_BLOCKS, Tube, composite, soften
from .scrollback import Scrollback

try:
    import termios
    import tty

    HAS_UNIX_TERMIOS = True
except ImportError:
    HAS_UNIX_TERMIOS = False

try:
    import msvcrt

    HAS_MSVCRT = True
except ImportError:
    HAS_MSVCRT = False

logger = logging.getLogger(__name__)

# DECSCUSR's steady shapes, each one less blinking. The linux console's own are the nearest the venue
# has: its lower third an underline, its lower half and two thirds a block.
_DECSCUSR = {"block": 2, "underline": 4, "bar": 6, "lower third": 4, "lower half": 2, "two thirds": 2}

# Host mouse-tracking enable strings (always paired with SGR 1006 so the reports
# we intercept are in the SGR form handle_sgr_mouse_sequence parses).
_HOST_MOUSE_ENABLE = {
    "any": "\033[?1003h\033[?1006h",
    "button": "\033[?1002h\033[?1006h",
    "basic": "\033[?1000h\033[?1006h",
}


# The rows a wheel notch moves the view through history.
_WHEEL = {MouseButton.WHEEL_UP: -3, MouseButton.WHEEL_DOWN: 3}

# The modifier bits of an SGR report's button field; xterm's "meta" is X's Mod1, Alt.
_SGR_MODIFIERS = ((4, KeyModifiers.SHIFT), (8, KeyModifiers.ALT), (16, KeyModifiers.CTRL))

# Framing the outer terminal's input.
MAX_SEQUENCE = 4096  # the longest sequence held while it arrives; longer ones are discarded
_CSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_ESCAPE = re.compile(r"\x1b[ -/]*[0-~]")
_PASTE_END = "\x1b[201~"
_PAGE_VIEW = re.compile(r"\x1b\[([56]);2(?::([123]))?~")  # Shift+PageUp/PageDown; :3 is a release
_TEXT_RUN = re.compile(r"[^\x00-\x1f\x7f-\x9f]+|[\x00-\x1f\x7f-\x9f]+")
_KEYBOARD_REPLY = re.compile(REPLIES["keyboard"])
_SCHEME_REPLY, _COLOUR_REPLY, _DA1_REPLY = (re.compile(REPLIES[name]) for name in ("scheme", "colour", "da1"))


class StdioTerminal(Terminal):
    """Render a bittty Board to the real terminal this program is running in.

    Uses the whole venue. A subclass that wants chrome of its own — a status
    bar, a border — sets ``reserved_rows`` to keep rows off the emulated screen
    and overrides ``draw_chrome()`` to paint them.

    Pass a board to show one already built (and perhaps already connected to its
    host); it is fitted to the venue. Without one, a board running the user's
    shell is made. Given a scrollback store, Shift+PageUp and Shift+PageDown page
    through history, as does the mouse wheel while the child is not using the
    mouse (the outer terminal then selects text with Shift held), and typing
    returns to the live screen.
    """

    # Rows at the bottom of the venue that are the terminal's own, not the board's.
    reserved_rows = 0
    # Paints a second at most: a flooding child scrolls the whole screen between frames,
    # so each is a full repaint, and fewer of them leave its output more of the time.
    frame_rate = 30
    glyphs = HALF_BLOCKS  # what images are drawn in
    # Each phase of what the terminal blinks itself, where the palette has partners: its own pace.
    blink_ms = 500

    def __init__(self, board: Board | None = None, scrollback: Scrollback | None = None) -> None:
        self.measure_venue()
        self.is_windows = platform.system() == "Windows"
        if board is None:
            board = Board(command=self.get_default_shell(), width=self.width, height=self.height)
        elif (board.width, board.height) != (self.width, self.height):
            board.display.resize(self.width, self.height)
        super().__init__(board, scrollback)
        self.attach()

        self.running = True
        self.old_termios = None
        self.host_mouse_mode: str | None = None
        self.child_mouse_mode = "off"  # what the board wants captured; the wheel is ours while it wants nothing
        self.initial_ambiguous_width: int | None = None
        self.host_ambiguous_width: int | None = None
        self.host_grapheme_mutable = False
        self.initial_grapheme_clustering: bool | None = None
        self.host_grapheme_clustering: bool | None = None
        self.host_keyboard_flags: int | None = None
        self.host_keyboard_pushed = False
        self.startup_input = b""
        self.input_pending = ""  # a sequence still arriving
        self.input_utf8 = codecs.getincrementaldecoder("utf-8")("replace")
        self.input_discard: str | None = None  # an oversized sequence ("csi" or "string") skipped to its end
        self.pasting = False
        self.dirty = False  # the screen changed; the run loop repaints on its tick
        self.next_frame = 0.0  # the loop's clock when it may paint again
        self.reverse_screen = False  # DECSCNM, drawn here when the palette is
        self.recolouring: list[str] | None = None  # the venue's colours being asked again, as they come
        self.phase = 0  # of blinking: 0 as the text is, 1 its other phase
        self._repaint: set[int] = set()  # rows to paint though unchanged: blinking, or the cursor's
        self._palette_seen: int | None = None  # the palette's generation last drawn in
        self._cursor_row: int | None = None  # the row the cursor was last drawn on, by this terminal
        self._host_cursor: int | None = None  # the DECSCUSR the venue's own cursor was last given
        self._inks: dict = {}  # in_palette's styles, for this generation
        self._partnered: dict[Placement, Placement] = {}  # images in their partners' colours, for the cursor
        self.clock = 0.0  # the loop's clock at the last tick
        self._bands: list[tuple[Band, ...]] = []  # the bands each row was last drawn with
        self._runs: dict[tuple, float] = {}  # (name, run) of each animation playing -> when it was first seen
        self._playing: dict[int, tuple[list[Placement], tuple[int, ...]]] = {}  # row -> animations, frames drawn
        self._tube: Tube | None = None  # the Tektronix 4014's tube, drawn over the whole venue while it is up

    def measure_venue(self) -> None:
        """Take the board's size from the outer terminal's, less the rows this terminal keeps.

        shutil reports a size even off a tty (its fallback), and never zero columns.
        """
        size = shutil.get_terminal_size()
        self.width = size.columns
        self.height = max(1, size.lines - self.reserved_rows)

    def get_default_shell(self) -> str:
        """Get the default shell command for the current platform."""
        if self.is_windows:
            if shutil.which("pwsh"):
                return "pwsh"
            if shutil.which("powershell"):
                return "powershell"
            return "cmd"
        shell = os.environ.get("SHELL")
        if shell and shutil.which(shell):
            return shell
        for shell in ["/bin/bash", "/bin/sh", "/usr/bin/bash"]:
            if os.path.exists(shell):
                return shell
        return "sh"

    # --- Display hooks (present events) --- #

    def on_screen_changed(self) -> None:
        """Mark the screen for the run loop's next tick.

        Painting per chunk of output would backpressure a flooding child (it blocks
        writing to the PTY while we paint), turning a 66ms `find` into a 750ms one.
        """
        self.dirty = True

    def on_child_exited(self, returncode: int | None) -> None:
        """The child is gone: finish painting and stop."""
        self.running = False

    def on_bell(self) -> None:
        """Ring the outer terminal's bell."""
        print("\a", end="", flush=True)

    def on_title(self, title: str, icon_title: str) -> None:
        """Mirror the window title onto the outer terminal."""
        print(f"\033]2;{title}\007", end="", flush=True)

    def on_tek(self, active: bool, crosshair: bool) -> None:
        """The 4014's tube goes up over the text, or comes down and the text is drawn again."""
        if active != (self._tube is not None):
            self._tube = Tube(self.width, self.height, self.glyphs) if active else None
            self._repaint = set(range(self.height))
            self.dirty = True

    def on_reverse_screen(self, enabled: bool) -> None:
        """Draw the child's normal/reverse screen selection, or mirror it while the venue's colours are used."""
        self.reverse_screen = enabled
        self._palette_seen = None  # every row's colours change
        self.dirty = True
        if not self.draws_palette:
            print(f"\033[?5{'h' if enabled else 'l'}", end="", flush=True)

    def on_cursor_blink(self, enabled: bool) -> None:
        """Mirror the child's cursor-blink selection."""
        print(f"\033[?12{'h' if enabled else 'l'}", end="", flush=True)

    def on_keyboard_indicator(self, num_lock: bool, caps_lock: bool, scroll_lock: bool) -> None:
        """Mirror the keyboard LEDs onto the outer terminal via DECLL."""
        lit = "".join(f"\033[{n}q" for n, on in ((1, num_lock), (2, caps_lock), (3, scroll_lock)) if on)
        print(f"\033[0q{lit}", end="", flush=True)

    def on_ambiguous_width(self, width: int) -> None:
        """Mirror the child's ambiguous-width policy onto the outer terminal."""
        if width == self.host_ambiguous_width:
            return
        suffix = "h" if width == 2 else "l"
        print(f"\033[?8840{suffix}", end="", flush=True)
        self.host_ambiguous_width = width

    def on_grapheme_clustering(self, enabled: bool) -> None:
        """Mirror mutable Unicode Core mode onto the outer terminal."""
        if not self.host_grapheme_mutable or enabled == self.host_grapheme_clustering:
            return
        suffix = "h" if enabled else "l"
        print(f"\033[?2027{suffix}", end="", flush=True)
        self.host_grapheme_clustering = enabled

    def on_mouse_capture(self, mode: str) -> None:
        """Capture the physical mouse events requested by the board, or, with a scrollback, the wheel."""
        self.child_mouse_mode = mode
        self.capture_host_mouse("basic" if self.wheel_scrolls_history else mode)

    @property
    def wheel_scrolls_history(self) -> bool:
        """Whether the mouse is captured for the wheel to page history: a scrollback, and a child not using it."""
        return self.child_mouse_mode == "off" and self.scrollback is not None

    def capture_host_mouse(self, mode: str) -> None:
        """Have the outer terminal report the mouse in a capture mode ("off" stops it)."""
        if mode == "off":
            self.disable_host_mouse()
            return
        if mode == self.host_mouse_mode:
            return
        self.disable_host_mouse()
        print(_HOST_MOUSE_ENABLE[mode], end="", flush=True)
        self.host_mouse_mode = mode
        logger.debug("Enabled host mouse mode: %s", mode)

    def disable_host_mouse(self) -> None:
        """Turn off host-terminal mouse reporting."""
        if self.host_mouse_mode is not None:
            print("\033[?1000l\033[?1002l\033[?1003l\033[?1006l", end="", flush=True)
            self.host_mouse_mode = None

    # --- terminal setup / teardown --- #

    def setup_terminal(self) -> None:
        """Put the host terminal into raw mode, clear it, and ask for focus events."""
        logger.info("Setting up terminal: %sx%s", self.width, self.height)
        if HAS_UNIX_TERMIOS:
            try:
                self.old_termios = termios.tcgetattr(sys.stdin.fileno())
                tty.setraw(sys.stdin.fileno())
            except (termios.error, OSError):
                logger.info("Raw terminal mode unavailable; continuing without it", exc_info=True)
                self.old_termios = None
        # ?1004: the host reports focus in/out (CSI I / CSI O) — drives our own
        # software cursor and is forwarded to a child that enabled 1004 itself.
        # ?2031: the host says when its own colours change, and they are asked for again.
        print(
            "\033[?5;12;2004;2031s\033[?2004h\033[?5l\033[?12l\033[?25l\033[?1004h\033[?2031h\033[2J\033[H",
            end="",
            flush=True,
        )
        self.on_mouse_capture(self.child_mouse_mode)

    def restore_terminal(self) -> None:
        """Restore the host terminal to its original state."""
        logger.info("Restoring terminal")
        if self.host_keyboard_pushed:
            print("\033[<u", end="", flush=True)
            self.host_keyboard_pushed = False
        self.host_keyboard_flags = None
        self.disable_host_mouse()
        self.on_ambiguous_width(self.initial_ambiguous_width or 1)
        if self.initial_grapheme_clustering is not None:
            self.on_grapheme_clustering(self.initial_grapheme_clustering)
        if HAS_UNIX_TERMIOS and self.old_termios:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self.old_termios)
        # 0q: DECLL has no save/restore analogue, so extinguish the LEDs rather
        # than leak the child's indications onto the outer terminal. Nor has DECSCUSR: 0 is
        # the venue's own cursor (xterm's blinking block, whose blinking ?12 then restores).
        shape = "" if self._host_cursor is None else "\033[0 q"
        print(f"{shape}\033[?1004l\033[?25h\033[2J\033[H\033[?5;12;2004;2031r\033[0q", end="", flush=True)

    # --- rendering --- #

    def probe_capabilities(self) -> None:
        """Ask the outer terminal what it can do and push TerminalCaps to the board."""

        def write(data: str) -> None:
            sys.stdout.write(data)
            sys.stdout.flush()

        try:
            fd = sys.stdin.fileno()
        except (OSError, ValueError):
            fd = None
        pending_input = []
        caps = probe_caps(fd, write, os.environ, on_input=pending_input.append)
        if caps.kitty_keyboard_flags is not None:
            self.host_keyboard_flags = caps.kitty_keyboard_flags
            # Own one stack entry on the outer terminal's current screen.
            # Child screen changes are rendered, not mirrored as screen switches.
            self.host_keyboard_pushed = True
            write("\033[>31u\033[?u")
        self.startup_input = b"".join(pending_input)
        self.initial_ambiguous_width = caps.ambiguous_width
        self.host_ambiguous_width = caps.ambiguous_width
        self.host_grapheme_mutable = caps.grapheme_mode in ("set", "reset")
        clustering = caps.grapheme_mode == "set" if self.host_grapheme_mutable else None
        self.initial_grapheme_clustering = self.host_grapheme_clustering = clustering
        # This may synchronously emit GraphemeClusteringChanged back through
        # the display seam, so host state must be recorded first.
        self.set_caps(caps)
        logger.info("Display caps: %s", caps)

    @property
    def draws_palette(self) -> bool:
        """Whether colours are drawn as the board's palette says, in RGB: on a truecolor venue.
        Otherwise they go to the venue as they are, and its own colours draw them."""
        return self.caps.color_depth == "truecolor"

    @property
    def draws_partners(self) -> bool:
        """Whether this terminal blinks text and draws the cursor itself, in the palette's partners."""
        return self.draws_palette and self.port.palette.partners is not None

    def render_screen(self) -> None:
        """Render the current board state to stdout, then place the host's hardware cursor.

        The cursor is the host terminal's own: position it, give it the child's shape (DECSCUSR),
        and show it when the child wants it visible (DECTCEM), and the host hollows it on unfocus
        by itself, exactly like a real terminal. Where the palette has partners, this terminal draws it instead. The linux
        console's software cursor it draws too, as the cell under the cursor in other colours.

        A row is written whole and never erased after: xterm's EL at the end of a full row
        erases its last column, where the cursor waits to wrap.
        """
        print("\033[?25l", end="")
        tube = self.port.tube
        if tube is not None and self._tube is not None:  # the 4014 has no text cursor to place
            for y, row in enumerate(self._tube.cells(tube)):
                print(f"\033[{y + 1}H{render_cells(row, self.width)}", end="")
            print(end="", flush=True)
            return
        offset = self.view_offset()
        palette = self.port.palette
        everything = self.draws_palette and palette.generation != self._palette_seen
        if everything:
            self._palette_seen, self._inks, self._partnered = palette.generation, {}, {}
        cursor = self.port.cursor
        shaped = cursor is not None and self.port.cursor_shape is not None
        drawn_cursor = cursor if self.draws_partners and shaped and not offset else None
        # the cursor this terminal draws is in its drawn phase always, unless it blinks
        shown = drawn_cursor and (not self.port.cursor_blinking or self.phase == 0)
        # the linux console's software cursor, which does not blink: the cell under it in other colours
        soft = self.port.soft_cursor if cursor is not None and not offset else None
        marked = drawn_cursor or (cursor if soft else None)
        if offset:  # scrolled back: everything shown has moved
            for y, row in enumerate(self.view_rows()[: self.height]):
                print(f"\033[{y + 1}H{self.paint(row)}", end="")
        else:
            page = self.port.page  # this chrome draws no status line
            scrolled, rows = self.damage()
            if scrolled:
                print(self.scroll_venue(scrolled), end="")
            bands = self.port.bands([page.line(y) for y in range(page.height)])
            rows = set(range(page.height) if everything else rows) | self._repaint
            rows |= {y for y, row in enumerate(bands) if y >= len(self._bands) or row != self._bands[y]}
            self._bands = bands
            rows |= {row for row in (self._cursor_row, marked and marked[1]) if row is not None}
            self._cursor_row = marked and marked[1]
            for y in sorted(rows):
                if y < min(self.height, page.height):
                    cursor_x = drawn_cursor[0] if shown and drawn_cursor[1] == y else None
                    cells = page.grid[y]
                    if soft and cursor[1] == y:
                        cells = [*cells]
                        cells[cursor[0]] = (soft, cells[cursor[0]][1])
                    print(f"\033[{y + 1}H{self.paint(cells, self._play(bands[y], y), cursor_x)}", end="")
        self._repaint = set()
        self.draw_chrome()
        if shaped and drawn_cursor is None and cursor[1] + offset < self.height:
            style = _DECSCUSR[self.port.cursor_shape] - self.port.cursor_blinking
            shape = "" if style == self._host_cursor else f"\033[{style} q"
            self._host_cursor = style
            print(f"{shape}\033[{cursor[1] + offset + 1};{cursor[0] + 1}H\033[?25h", end="", flush=True)
        else:
            print(end="", flush=True)

    def paint(self, cells: Sequence[Cell], bands: Sequence[Band] = (), cursor_x: int | None = None) -> str:
        """A row as the venue can show it: its images drawn in, in colours the venue has. Where
        the palette has partners, blinking text in its other phase, and the cursor at cursor_x,
        are drawn in them."""
        cells = soften(cells, self.port.glyph, self.glyphs)
        drawn = composite(cells, bands, self.glyphs)
        if not self.draws_palette:
            depth = self.caps.color_depth
            return render_cells(reduce_cells(drawn, depth) if depth in REDUCED else drawn, self.width)
        partners = self.draws_partners
        drawn += [(Style(), " ")] * (self.width - len(drawn))  # in the board's background, not the venue's
        if cursor_x is not None and cursor_x < len(drawn) and bands:  # the pixels under it in their partners
            partnered = [
                Band(self._in_partners(band.placement), band.row)
                for band in bands
                if isinstance(band.placement, Placement)
            ]
            drawn[cursor_x] = composite(cells, partnered, self.glyphs)[cursor_x]
        other_phase = partners and self.phase == 1
        return render_cells(
            [
                (self._ink(style, (other_phase and bool(style.blink)) != (x == cursor_x), partners), char)
                for x, (style, char) in enumerate(drawn)
            ],
            self.width,
        )

    def _play(self, bands: Sequence[Band], y: int) -> Sequence[Band]:
        """A row's bands with the animations on it at the frames they are at now, by the clock;
        each plays from when it is first seen going."""
        playing = [
            band.placement
            for band in bands
            if isinstance(band.placement, Placement) and band.placement.animation and band.placement.animation.plays
        ]
        if not playing:
            self._playing.pop(y, None)
            return bands
        frames = tuple(map(self._frame_now, playing))
        self._playing[y] = playing, frames
        at = dict(zip(playing, frames))
        return [
            Band(_at(band.placement, at[band.placement]), band.row) if band.placement in at else band for band in bands
        ]

    def _frame_now(self, placement: Placement) -> int:
        animation = placement.animation
        if len(self._runs) > 256:
            self._runs.clear()
        started = self._runs.setdefault((placement.name, animation.run), self.clock)
        return animation.frame((self.clock - started) * 1000)

    def _ink(self, style: Style, partnered: bool, blinks: bool) -> Style:
        key = style, partnered, blinks
        ink = self._inks.get(key)
        if ink is None:
            ink = self._inks[key] = in_palette(style, self.port.palette, partnered, self.reverse_screen, blinks)
        return ink

    def _in_partners(self, placement: Placement) -> Placement:
        repainted = self._partnered.get(placement)
        if repainted is None:
            repainted = self._partnered[placement] = placement.repaint(self.port.palette.table(partnered=True))
        return repainted

    def scroll_venue(self, rows: int) -> str:
        """Move the board's rows of the venue up (negative: down), its own rows held still.

        Line feeds at the bottom of a scroll region, or reverse index at the top: every
        terminal has them, where SU/SD is not universal.
        """
        if rows > 0:
            moves = f"\033[{self.height}H" + "\n" * rows
        else:
            moves = "\033[H" + "\033M" * -rows
        return f"\033[1;{self.height}r{moves}\033[r"

    def tick(self, now: float) -> None:
        """Paint, if the screen changed and a frame is due by the clock `now`, or what blinks
        changed phase, or an animation changed frame."""
        self.clock = now
        for y, (playing, frames) in self._playing.items():
            if tuple(map(self._frame_now, playing)) != frames:
                self._repaint.add(y)
                self.dirty = True
        phase = int(now * 1000 // self.blink_ms) % 2
        if phase != self.phase:
            self.phase = phase
            if self.draws_partners:
                self._repaint |= self._blinking_rows()
                self.dirty = self.dirty or bool(self._repaint)
        if self.dirty and now >= self.next_frame:
            self.dirty = False
            self.next_frame = now + 1 / self.frame_rate
            self.render_screen()

    def _blinking_rows(self) -> set[int]:
        """The rows a change of phase changes: those with blinking text, and a blinking cursor's."""
        page = self.port.page
        rows = {y for y, row in enumerate(page.grid) if any(style.blink for style, _ in row)}
        cursor = self.port.cursor
        if cursor is not None and self.port.cursor_blinking:
            rows.add(cursor[1])
        return rows

    def draw_chrome(self) -> None:
        """Paint the terminal's own rows, if it reserved any.

        Called after the board's rows and before the hardware cursor is placed,
        so a subclass can leave the cursor where the child put it.
        """

    # --- input: mouse interception + forwarding --- #

    def handle_sgr_mouse_sequence(self, sequence: str) -> bool:
        """Parse a host SGR mouse report and re-inject it through bittty."""
        if not sequence.startswith("\033[<") or sequence[-1] not in "Mm":
            return False
        try:
            field, x_s, y_s = sequence[3:-1].split(";")
            code, x, y = int(field), int(x_s), int(y_s)
            button = button_from_xterm(code & ~(4 | 8 | 16 | 32))
        except ValueError:
            return False

        modifiers = KeyModifiers(sum(mask for bit, mask in _SGR_MODIFIERS if code & bit))
        event_type = "move" if code & 32 else "release" if sequence[-1] == "m" else "press"
        if event_type == "move":
            button = None  # the board remembers what is held

        if self.wheel_scrolls_history and event_type == "press" and button in _WHEEL:
            self.scroll_view(_WHEEL[button])
            self.dirty = True
        self.port.input_mouse(MouseEvent(x, y, event_type, button, modifiers))
        return True

    def handle_focus(self, focused: bool) -> None:
        """A host focus event: the board owns the state; we just repaint."""
        self.port.set_focus(focused)
        self.dirty = True

    def page_view(self, pages: int) -> None:
        """Page the view through history (negative: back), a row of overlap kept."""
        self.scroll_view(pages * max(1, self.height - 1))
        self.dirty = True

    # --- input: framing what the outer terminal sends --- #
    #
    # Text runs and pastes stream through without being buffered whole; only a sequence
    # still arriving is held. Unknown sequences pass through intact up to MAX_SEQUENCE,
    # oversized control strings are discarded through their terminator, and a paste
    # holds back only what could be the start of its end marker.

    def handle_input(self, data: str | bytes) -> None:
        """Decode outer input into keyboard, text, paste, mouse and focus events."""
        if isinstance(data, bytes):
            data = self.input_utf8.decode(data)
        # Bound work buffers even for embedders supplying a very large chunk.
        for offset in range(0, len(data), MAX_SEQUENCE):
            self._frame(data[offset : offset + MAX_SEQUENCE])

    def _frame(self, data: str) -> None:
        data = self.input_pending + data
        self.input_pending = ""
        while data:
            if self.pasting:
                end = data.find(_PASTE_END)
                if end >= 0:
                    self.port.input_paste(data[:end], phase="end")
                    self.pasting = False
                    data = data[end + len(_PASTE_END) :]
                    continue
                keep = next((n for n in range(min(5, len(data)), 0, -1) if data.endswith(_PASTE_END[:n])), 0)
                chunk = data[:-keep] if keep else data
                if chunk:
                    self.port.input_paste(chunk, phase="chunk")
                self.input_pending = data[-keep:] if keep else ""
                return
            if self.input_discard:
                terminator = re.search(r"[\x07\x9c]|\x1b\\" if self.input_discard == "string" else r"[@-~]", data)
                if terminator is None:
                    self.input_pending = "\x1b" if data.endswith("\x1b") else ""
                    return
                data = data[terminator.end() :]
                self.input_discard = None
                continue
            if not data.startswith("\x1b"):
                end = data.find("\x1b")
                if end < 0:
                    end = len(data)
                self._text(data[:end])
                data = data[end:]
                continue
            if data.startswith("\x1b["):
                match = _CSI.match(data)
                end = match.end() if match else 0
                kind = "csi"
            elif len(data) > 1 and data[1] in "]P_^X":
                match = re.search(r"[\x07\x9c]|\x1b\\", data[2:])
                end = match.end() + 2 if match else 0
                kind = "string"
            elif data.startswith("\x1bO"):
                end = 3 if len(data) >= 3 else 0
                kind = "csi"
            else:
                match = _ESCAPE.match(data)
                end = match.end() if match else 0
                kind = "csi"
            if not end:
                # An embedded control aborts a partial CSI/ESC sequence. Keep
                # unknown input intact, then resume framing at the new control.
                interrupted = re.search(r"[\x00-\x1f]", data[1:]) if kind != "string" else None
                if interrupted is not None:
                    end = interrupted.start() + 1
                    self.port.input(data[:end])
                    data = data[end:]
                    continue
                if len(data) > MAX_SEQUENCE:
                    self.input_discard = kind
                else:
                    self.input_pending = data
                return
            raw, data = data[:end], data[end:]
            if len(raw) <= MAX_SEQUENCE:
                self._sequence(raw)

    def _sequence(self, raw: str) -> None:
        """One whole sequence: a reply, a paste marker, the mouse, focus, paging, or a key."""
        if keyboard_reply := _KEYBOARD_REPLY.fullmatch(raw):
            if self.host_keyboard_pushed:
                self.host_keyboard_flags = int(keyboard_reply.group(1)) & ALL_FLAGS
        elif _SCHEME_REPLY.fullmatch(raw):  # the venue's colours changed: ask them, ending at a DA
            self.recolouring = []
            print(COLOUR_QUERY + "\033[c", end="", flush=True)
        elif self.recolouring is not None and _COLOUR_REPLY.fullmatch(raw):
            self.recolouring.append(raw)
        elif self.recolouring is not None and _DA1_REPLY.fullmatch(raw):
            colours = dict(self.caps.colours) | dict(parse_colours("".join(self.recolouring)))
            self.recolouring = None
            self.set_caps(replace(self.caps, colours=tuple(colours.items())))
        elif REPLY.fullmatch(raw):
            return
        elif raw == "\x1b[200~":
            self.pasting = True
            self.port.input_paste("", phase="start")
        elif raw.startswith("\x1b[<") and self.handle_sgr_mouse_sequence(raw):
            return
        elif raw in ("\x1b[I", "\x1b[O"):
            self.handle_focus(raw == "\x1b[I")
        elif self.scrollback is not None and (page := _PAGE_VIEW.fullmatch(raw)):
            if page.group(2) != "3":
                self.page_view(-1 if page.group(1) == "5" else 1)
        else:
            self.scroll_to_bottom()
            self._key(raw)

    def _key(self, raw: str) -> None:
        port = self.port
        if raw == "\x1bO[":  # mintty's application Escape (mode 7727 on the outer terminal)
            port.input_key(KeyEvent("escape"))
        elif self.host_keyboard_flags is not None or port.kitty_flags or port.keyboard_selected:
            event = decode_key(raw)
            if isinstance(event, KeyEvent):
                port.input_key(event)
            elif isinstance(event, str):
                port.input_text(event)
            else:
                port.input(raw)
        else:
            port.input(raw)

    def _text(self, text: str) -> None:
        self.scroll_to_bottom()
        port = self.port
        if not port.kitty_flags & KittyFlags.REPORT_ALL_KEYS:
            port.input(text)
            return
        # Plain text gives no physical-key identity, even if the outer terminal
        # supports Kitty: an IME or a legacy intermediary may have supplied it.
        for match in _TEXT_RUN.finditer(text):
            chunk = match.group()
            if ord(chunk[0]) >= 32 and not 127 <= ord(chunk[0]) <= 159:
                port.input_text(chunk)
            else:
                port.input(chunk)

    def flush_pending_input(self) -> None:
        """Resolve a legacy lone Escape or Alt prefix on idle; explicit reports stay pending.

        A fragmented explicit keyboard or mouse report must not be broken up.
        """
        disambiguated = (self.host_keyboard_flags or 0) & (KittyFlags.DISAMBIGUATE | KittyFlags.REPORT_ALL_KEYS)
        pending = self.input_pending
        if (
            pending.startswith("\x1b")
            and len(pending) <= 2
            and not (self.pasting or self.input_discard or disambiguated)
        ):
            self.input_pending = ""
            if pending == "\x1b" and self.port.escape_is_key:
                self.port.input_key(KeyEvent("escape"))
            else:
                self.port.input(pending)

    def finish_input(self) -> None:
        """The outer terminal's input ended: deliver whatever was still held."""
        self.handle_input(self.input_utf8.decode(b"", final=True))
        if self.pasting:
            self.port.input_paste(self.input_pending, phase="end")
            self.pasting = False
        elif self.input_pending and not self.input_discard:
            self.port.input(self.input_pending)
        self.input_pending = ""

    def handle_resize(self) -> None:
        """Re-read the host size and resize the emulator (called from a SIGWINCH handler)."""
        self.measure_venue()
        logger.info("Resize: %sx%s", self.width, self.height)
        self.port.resize(self.width, self.height)
        if self._tube is not None:
            self._tube = Tube(self.width, self.height, self.glyphs)
        self.dirty = True

    # --- run loop --- #

    async def input_loop(self) -> None:
        """Read host input and forward it."""

        def read_input():
            try:
                if self.is_windows and HAS_MSVCRT:
                    if msvcrt.kbhit():
                        char = msvcrt.getch()
                        return char
                    return None
                readable, _, _ = select.select([sys.stdin.fileno()], [], [], 0)
                if not readable:
                    return None
                raw = os.read(sys.stdin.fileno(), 4096)
                return "" if raw == b"" else raw
            except (OSError, BlockingIOError):
                return None

        while self.running:
            data = read_input()
            if data == "":
                self.finish_input()
                self.running = False
                break
            try:
                if data:
                    self.handle_input(data)
                else:
                    self.flush_pending_input()
            except Exception:  # a bug, but the keyboard stays live
                logger.exception("Fault handling input")
            await asyncio.sleep(0.01)

    async def start_host(self) -> None:
        """Give the board a child, unless it was handed over already on a host line."""
        if not self.board.host.connected:
            await self.board.start_process()

    async def run(self) -> None:
        """Main loop: start the shell, pump input, render until it exits."""
        logger.info("Starting main loop")
        loop = asyncio.get_running_loop()
        if hasattr(signal, "SIGWINCH"):  # venue physics: the hosting tty reports resizes
            loop.add_signal_handler(signal.SIGWINCH, self.handle_resize)
        try:
            self.setup_terminal()
            self.probe_capabilities()  # first: the child's environment is made from the caps
            await self.start_host()
            self.handle_input(self.startup_input)
            self.startup_input = b""
            self.render_screen()

            input_task = asyncio.create_task(self.input_loop())
            while self.running:
                await asyncio.sleep(0.01)
                self.tick(loop.time())

            if self.dirty:  # paint whatever arrived after the last tick
                self.render_screen()

            input_task.cancel()
            try:
                await input_task
            except asyncio.CancelledError:
                pass
        except KeyboardInterrupt:
            logger.info("Keyboard interrupt")
        except Exception:
            logger.exception("Unhandled stdio terminal error")
            raise
        finally:
            if hasattr(signal, "SIGWINCH"):
                loop.remove_signal_handler(signal.SIGWINCH)
            self.cleanup()

    def cleanup(self) -> None:
        """Tear down the child and restore the host terminal."""
        logger.info("Cleaning up")
        self.running = False
        self.board.stop_process()
        self.restore_terminal()


@lru_cache(maxsize=256)
def _at(placement: Placement, frame: int) -> Placement:
    """The placement showing another of its frames, kept so its drawing is too."""
    if frame == placement.animation.current:
        return placement
    return replace(placement, image=placement.animation.frames[frame])
