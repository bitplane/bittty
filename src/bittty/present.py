"""Present events: discrete side-effects the board pushes to the attached terminal (chrome).

The rule: push what would otherwise be lost, pull what is still there. Screen content
is *pull* — a terminal reads it through the DisplayPort (see connections.display.Screen)
on its own cadence; ScreenChanged only says it is worth a look. Everything that is not
in video memory, or is about to leave it, is *pushed* as one of these events.
Each is a plain frozen dataclass — pure data, no imports from board/devices — so
board.py can depend on this module without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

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
    """A desktop notification was posted (OSC 9 / 777 / 99)."""

    text: str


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
class PromptMark:
    """A shell-integration prompt/command mark (OSC 133)."""

    mark: str
    row: int


@dataclass(frozen=True)
class PointerShapeChanged:
    """The mouse-pointer shape was requested (OSC 22)."""

    shape: str


@dataclass(frozen=True)
class FontChanged:
    """The font was set (OSC 50)."""

    font: str


@dataclass(frozen=True)
class CwdChanged:
    """The reported working directory changed (OSC 7)."""

    cwd: str


@dataclass(frozen=True)
class WindowRequest:
    """A window action was requested: "raise" / "lower" / "refresh" / "urgent"."""

    kind: str


@dataclass(frozen=True)
class KeyboardLockChanged:
    """The host locked or unlocked keyboard-originated input (KAM)."""

    locked: bool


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
    maximized: bool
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
class StatusLineChanged:
    """DECSSDT chose the status line: "none", "indicator" or "host-writable"."""

    kind: str


@dataclass(frozen=True)
class SmoothScrollChanged:
    """DECSCLM: scroll smoothly (a DEC terminal's six lines a second) rather than jump."""

    enabled: bool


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
class ChildExited:
    """The host side ended: the child exited (returncode), or the line dropped (None)."""

    returncode: int | None


PresentEvent = (
    ScreenChanged
    | RowsScrolledOff
    | ScrollbackCleared
    | ChildExited
    | Bell
    | TitleChanged
    | Notification
    | ClipboardChanged
    | FileReceived
    | PromptMark
    | PointerShapeChanged
    | FontChanged
    | CwdChanged
    | WindowRequest
    | KeyboardLockChanged
    | KeyboardIndicatorChanged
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
    | PointerModeChanged
    | ChromeResourcesChanged
    | SmoothScrollChanged
    | CrtChanged
)
