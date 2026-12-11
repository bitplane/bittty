"""TerminalCaps: physical facts about the real terminal, pushed *up* by the chrome.

The board answers the child's physical-fact queries (window/cell pixel size,
background colour) from these and uses the destination's measured ambiguous
character width when a terminal (chrome) has supplied it. Every field defaults
to "unknown" (None / "unknown"), meaning "change nothing" — so a board with no
attached terminal behaves exactly as it does today.

Graphics-capability flags (sixel / kitty / iTerm images) are deliberately absent
until graphics modes are on the table; there is nothing to reconcile without them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

# A mode's state as DECRPM reports it (the reply to DECRQM), by name: the Ps value 0-4 is
# the name's index in MODE_STATES.
ModeState = Literal["unsupported", "set", "reset", "permanently-set", "permanently-reset"]
MODE_STATES: tuple[ModeState, ...] = get_args(ModeState)


@dataclass(frozen=True)
class TerminalCaps:
    """What the real terminal can actually do (terminal -> board)."""

    color_depth: str = "unknown"  # "monochrome" / "16" / "256" / "truecolor" / "unknown"
    cell_px: tuple[int, int] | None = None  # character cell size in pixels (CSI 16 t)
    cell_baseline: int | None = None  # pixels from a cell's top to its text's baseline, the font's ascent
    window_px: tuple[int, int] | None = None  # window size in pixels (CSI 14 t)
    screen_px: tuple[int, int] | None = None  # the display's size in pixels (CSI 15 t)
    # The venue's own colours, as (entry of the 256, or palette role, RGB) pairs: the ANSI 16 (OSC 4),
    # its text's and its cursor's (OSC 10, 11, 12). A board whose model's colours are settings takes them.
    colours: tuple[tuple[int | str, tuple[int, int, int]], ...] = ()
    ambiguous_width: Literal[1, 2] | None = None  # measured width of East Asian Ambiguous characters
    grapheme_mode: ModeState | None = None  # destination's DECRQM state for mode 2027
    kitty_keyboard_flags: int | None = None  # outer terminal's query reply; None means no reply
    notification_closes: bool = False  # it calls DisplayPort.notification_closed when a notification closes

    def __post_init__(self) -> None:
        if self.ambiguous_width not in (None, 1, 2):
            raise ValueError("ambiguous_width must be 1, 2, or None")
        if self.grapheme_mode is not None and self.grapheme_mode not in MODE_STATES:
            raise ValueError(f"grapheme_mode must be one of {', '.join(MODE_STATES)}, or None")

    def text_px(self, columns: int, rows: int) -> tuple[int, int]:
        """The text area's size in pixels, (width, height), for columns by rows: its cells, when their
        size is known, else the window's."""
        if self.cell_px is None:
            return self.window_px or (0, 0)
        return columns * self.cell_px[0], rows * self.cell_px[1]

    def screen_cells(self) -> tuple[int, int] | None:
        """The display's size in cells, (columns, rows), when it and the cells are known."""
        if self.screen_px is None or self.cell_px is None:
            return None
        return self.screen_px[0] // self.cell_px[0], self.screen_px[1] // self.cell_px[1]

    @classmethod
    def unknown(cls) -> TerminalCaps:
        """Caps that assert nothing — the board keeps its current behaviour."""
        return cls()
