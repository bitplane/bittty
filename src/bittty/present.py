"""Present events: discrete side-effects the board pushes to the attached terminal (chrome).

The rule: push what would otherwise be lost, pull what is still there. Screen content
is *pull* — a terminal reads it through the DisplayPort (see connections.display.Screen)
on its own cadence; ScreenChanged only says it is worth a look. Everything that is not
in video memory, or is about to leave it, is *pushed* as one of these events.
Each is a plain frozen dataclass — pure data, no imports from board/devices — so
board.py can depend on this module without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .marks import Mark

if TYPE_CHECKING:
    from .video import Line


@dataclass(frozen=True)
class Bell:
    """The terminal bell rang (C0 BEL, or the margin bell).

    The tone is the linux console's (setterm 10 and 11): pitch in Hz, duration in ms, and a
    zero of either is silent. The volume is DECSWBV's, or DECSMBV's for the margin bell."""

    pitch: int = 750
    duration: int = 125
    volume: str = "high"  # "off", "low" or "high"


@dataclass(frozen=True)
class TitleChanged:
    """Window and/or icon title changed (OSC 0/1/2, XTWINOPS title stack)."""

    title: str
    icon_title: str


@dataclass(frozen=True)
class Notification:
    """A desktop notification to show: iTerm2's OSC 9 (a title), rxvt's OSC 777 ; notify (a title
    and body), or kitty's OSC 99, whose keys these fields are.

    One with the id of one still shown replaces it, and a replaced one is not reported closed. With
    "report" among its actions, the chrome hands it back to DisplayPort.notification_activated when
    the user activates it (or one of its buttons); with reports_close, to notification_closed when it
    closes. The board answers the child. What the chrome does with the rest is its own affair: kitty
    focuses the window for "focus", shows it only when the window is unfocused (or invisible) by its
    occasion, and closes it after `expires` milliseconds (-1 the desktop's policy, 0 never).
    """

    title: str
    body: str = ""
    id: str = ""  # "" for one the child cannot refer to again
    urgency: int = 1  # 0 low, 1 normal, 2 critical
    occasion: str = "always"  # always, unfocused or invisible
    actions: frozenset[str] = field(default_factory=lambda: frozenset({"focus"}))  # focus, report
    buttons: tuple[str, ...] = ()
    expires: int = -1
    application: str = ""  # the sender's name, to filter by
    types: tuple[str, ...] = ()  # what kind of notification, to filter by (freedesktop's categories)
    icon_names: tuple[str, ...] = ()  # icons to look for, the first found used: error, warn, info, ...
    icon: bytes = b""  # an image (PNG, JPEG or GIF), for when no named icon is found
    sound: str = "system"  # system (the desktop's own), silent, error, warn, info, question, ...
    reports_close: bool = False


@dataclass(frozen=True)
class NotificationClosed:
    """The child closed a notification it showed (kitty's p=close)."""

    id: str


@dataclass(frozen=True)
class ProgressChanged:
    """A task's progress (ConEmu's OSC 9 ; 4), for a tab or taskbar to show.

    state is none (no task), normal, error, indeterminate or paused; percent is 0 to 100, except
    from VTE's OSC 9 ; 4, which does not bound it. kitty clears a progress not updated for a minute,
    or five seconds after reaching 100: a chrome may too.
    """

    state: str
    percent: int


@dataclass(frozen=True)
class FileReceived:
    """The child sent a file to download, not to show (iTerm2's OSC 1337 ; File= without inline=1).
    What becomes of it is the chrome's to decide: the board keeps nothing."""

    name: str
    data: bytes


@dataclass(frozen=True)
class ClipboardChanged:
    """A clipboard selection was set (OSC 52 write)."""

    selection: str
    text: str


@dataclass(frozen=True)
class MarkPlaced:
    """A mark was made at a row and column of the page (OSC 133, 633, SetMark); video keeps it."""

    mark: Mark
    row: int
    column: int


@dataclass(frozen=True)
class PointerShapeChanged:
    """The mouse-pointer shape was requested (OSC 22)."""

    shape: str


@dataclass(frozen=True)
class FontChanged:
    """A font was set (OSC 50): the text's, or urxvt's for bold, italic or bold italic text (OSC 711
    to 713). style is normal, bold, italic or bold italic."""

    font: str
    style: str = "normal"


@dataclass(frozen=True)
class XPropertyChanged:
    """xterm's OSC 3: set a property of the window (an X property, such as WM_NAME) to a value, or
    delete it (None)."""

    name: str
    value: str | None


@dataclass(frozen=True)
class TermpropChanged:
    """One of VTE's termprops (OSC 666) changed: a property of the terminal the child sets for the
    chrome, such as the container it runs in or a colour for its tab's icon. value is a str, an int
    or an RGB triple by the property, and None once reset (bittty.devices.termprops)."""

    name: str
    value: str | int | tuple[int, int, int] | None


@dataclass(frozen=True)
class UserVarChanged:
    """The child set a variable of its own for the chrome to show or match on (iTerm2's OSC 1337
    SetUserVar, which WezTerm reads too)."""

    name: str
    value: str


@dataclass(frozen=True)
class CwdChanged:
    """The reported working directory changed (OSC 7)."""

    cwd: str


@dataclass(frozen=True)
class WindowRequest:
    """A window action was requested: "raise", "lower", "refresh" or "focus" (taken from another
    application); "urgent" until the user looks, "urgent-once", or "not-urgent" (iTerm2's dock icon
    bouncing, the window manager's urgency hint); "flash" or "fireworks" (iTerm2's)."""

    kind: str


@dataclass(frozen=True)
class KeyboardLockChanged:
    """The host locked or unlocked keyboard-originated input (KAM)."""

    locked: bool


@dataclass(frozen=True)
class TekModeChanged:
    """The Tektronix 4014 (mode 38) took the child's output, or gave it back (ESC ETX); and whether
    its crosshair is up, waiting for a key (GIN). What it drew is the board's `tek.drawn`."""

    active: bool
    crosshair: bool = False


@dataclass(frozen=True)
class ProgrammableLedsChanged:
    """The keyboard's programmable LEDs changed (DECLL on the VT100's L1-L4 and the VT102's L1),
    lights the host turns on and off to mean what it likes."""

    leds: tuple[bool, ...]


@dataclass(frozen=True)
class AppIdChanged:
    """foot's OSC 176: the application id the window is grouped and given its icon by (a Wayland
    app-id), or None for the chrome's own."""

    app_id: str | None


@dataclass(frozen=True)
class KeyboardIndicatorChanged:
    """The terminal's keyboard indicator LEDs changed (DECLL / modes 108-110)."""

    num_lock: bool
    caps_lock: bool
    scroll_lock: bool


@dataclass(frozen=True)
class WindowStateChanged:
    """Window iconify/maximize/fullscreen/position state changed (XTWINOPS)."""

    iconified: bool
    maximized: str  # "", or "both", "vertically" or "horizontally"
    fullscreen: bool
    position: tuple[int, int]


@dataclass(frozen=True)
class ConsoleRequest:
    """A linux console request (setterm 12, 13, 15): switch to a console, or to the previous one, or unblank."""

    kind: str  # "switch" / "previous" / "unblank"
    index: int


@dataclass(frozen=True)
class MouseCaptureChanged:
    """The physical mouse-event capture required by the board changed."""

    mode: str  # "off" / "basic" / "button" / "any"


@dataclass(frozen=True)
class CursorVisibilityChanged:
    """Text-cursor visibility changed (DECTCEM, mode 25)."""

    visible: bool


@dataclass(frozen=True)
class CursorBlinkChanged:
    """Text-cursor blinking changed (private mode 12 or DECSCUSR)."""

    enabled: bool


@dataclass(frozen=True)
class ReverseScreenChanged:
    """The complete screen changed between normal and reverse video (DECSCNM)."""

    enabled: bool


@dataclass(frozen=True)
class SyncOutputChanged:
    """Synchronized-output mode toggled (mode 2026); a terminal (chrome) gates repaint on it."""

    enabled: bool


@dataclass(frozen=True)
class AmbiguousWidthChanged:
    """The child selected narrow or wide East Asian Ambiguous characters (mode 8840)."""

    width: int


@dataclass(frozen=True)
class GraphemeClusteringChanged:
    """Grapheme-cluster processing toggled (mode 2027)."""

    enabled: bool


@dataclass(frozen=True)
class PointerModeChanged:
    """XTSMPOINTER: when to hide the pointer while typing (0 never, 1 unless tracking, 2 and 3 always)."""

    mode: int


@dataclass(frozen=True)
class TimeOfDayLoaded:
    """DECLTOD loaded the clock: it is this time now, and the indicator status line shows it."""

    hour: int
    minute: int


@dataclass(frozen=True)
class StatusLineChanged:
    """DECSSDT chose the status line: "none", "indicator" or "host-writable"."""

    kind: str


@dataclass(frozen=True)
class SmoothScrollChanged:
    """DECSCLM: scroll smoothly, adding so many lines a second, rather than jump. The speed is the
    model's, and the VT510's DECSSCLS doubles it."""

    enabled: bool
    lines_per_second: int


@dataclass(frozen=True)
class CrtChanged:
    """The CRT settings the chrome carries out: interlace (DECINLM, 480 scan lines rather than 240),
    overscan (DECOSCNM), and the minutes without activity before the screen blanks, 0 never (DECCRTSM)."""

    interlace: bool
    overscan: bool
    blank_timeout: int


@dataclass(frozen=True)
class ChromeResourcesChanged:
    """The xterm resources the chrome carries out (a scrollbar, scrolling to the bottom,
    selections and the clipboard) that are now enabled, by name."""

    enabled: frozenset[str]


@dataclass(frozen=True)
class ScreenChanged:
    """Video memory or the cursor may have changed: pull the screen when next painting.

    Sent once per chunk of host output (and per local echo), never per cell, so a
    terminal can mark itself dirty and repaint on its own frame clock.
    """


@dataclass(frozen=True)
class RowsScrolledOff:
    """Rows scrolled off the top of the primary screen, oldest first: what a scrollback keeps.

    Only full-width scrolls of a region starting at the top row count, as in xterm;
    the alternate screen and the status line never scroll into history. A reflow that
    has to drop rows from the top sends them too.
    """

    lines: tuple[Line, ...]


@dataclass(frozen=True)
class ScrollbackCleared:
    """The child asked for the saved lines to be erased (ED 3, CSI 3 J)."""


@dataclass(frozen=True)
class ViewScrollRequest:
    """The child asked for the view to move rows down over the saved lines, negative back into
    them (urxvt's OSC 720 and 721)."""

    rows: int


@dataclass(frozen=True)
class ChildExited:
    """The host side ended: the child exited (returncode), or the line dropped (None)."""

    returncode: int | None


@dataclass(frozen=True)
class Fault:
    """Handling the child's output raised: a bug in the board, or in a hook of the terminal (chrome),
    never the child's doing. The board reads on past the sequence that failed, and the session
    goes on; the terminal chooses whether to show it, or to end the session itself."""

    error: Exception


PresentEvent = (
    ScreenChanged
    | RowsScrolledOff
    | ScrollbackCleared
    | ViewScrollRequest
    | ChildExited
    | Fault
    | Bell
    | TitleChanged
    | Notification
    | NotificationClosed
    | ProgressChanged
    | ClipboardChanged
    | FileReceived
    | MarkPlaced
    | PointerShapeChanged
    | FontChanged
    | CwdChanged
    | UserVarChanged
    | TermpropChanged
    | XPropertyChanged
    | WindowRequest
    | KeyboardLockChanged
    | KeyboardIndicatorChanged
    | ProgrammableLedsChanged
    | TekModeChanged
    | AppIdChanged
    | WindowStateChanged
    | ConsoleRequest
    | MouseCaptureChanged
    | CursorVisibilityChanged
    | CursorBlinkChanged
    | ReverseScreenChanged
    | SyncOutputChanged
    | AmbiguousWidthChanged
    | GraphemeClusteringChanged
    | StatusLineChanged
    | TimeOfDayLoaded
    | PointerModeChanged
    | ChromeResourcesChanged
    | SmoothScrollChanged
    | CrtChanged
)
