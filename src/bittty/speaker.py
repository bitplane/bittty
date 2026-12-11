"""The terminal's bell: the warning bell BEL rings, and the margin bell a keystroke near the right
margin rings, as a typewriter's did. The VT510 sets each one's volume (DECSWBV, DECSMBV); the linux
console sets the tone (setterm's 10 and 11).
"""

from __future__ import annotations

from dataclasses import dataclass

TONE_HZ, TONE_MS = 750, 125  # the linux console's tone


@dataclass(frozen=True)
class BellVolumes:
    """What DECSWBV's and DECSMBV's parameters (0 to 8) sound like: off, low or high."""

    warning: tuple[str, ...]
    margin: tuple[str, ...]


_LOW, _HIGH = ("low",) * 3, ("high",) * 4
# xterm ctlseqs, after the VT520: DECSWBV's 0 is off and DECSMBV's is high.
XTERM_BELL_VOLUMES = BellVolumes(warning=("off", "off", *_LOW, *_HIGH), margin=("high", "off", *_LOW, *_HIGH))
# The VT510 reference: DECSWBV's "0 or none" is high and DECSMBV's is off, the other way round.
VT510_BELL_VOLUMES = BellVolumes(warning=("high", "off", *_LOW, *_HIGH), margin=("off", "off", *_LOW, *_HIGH))


class Speaker:
    """The bells' tone and volumes, and the margin bell's zone: margin_columns before the right
    margin, where it rings once a line. Without volumes to set, each bell is high."""

    def __init__(self, volumes: BellVolumes | None, margin_columns: int) -> None:
        if margin_columns < 0:
            raise ValueError("margin_bell_columns must be non-negative")
        self.volumes = volumes
        self.hz, self.ms = TONE_HZ, TONE_MS
        self.warning_volume = 8  # DECSWBV (0-8)
        self.margin_volume = 0  # DECSMBV (0-8)
        self.margin_columns = margin_columns
        self._latch: tuple[int, int] | None = None  # the line the margin bell last rang on, and its margin

    def warning(self) -> str:
        """How loud the warning bell rings."""
        return self.volumes.warning[self.warning_volume] if self.volumes else "high"

    def set_warning_volume(self, volume: int) -> None:
        """DECSWBV: 0-8; anything else is ignored."""
        if 0 <= volume <= 8:
            self.warning_volume = volume

    def set_margin_volume(self, volume: int) -> None:
        """DECSMBV: 0-8; anything else is ignored."""
        if 0 <= volume <= 8:
            self.margin_volume = volume

    def margin(self, row: int, column: int, right: int) -> str | None:
        """A printable keystroke at column of row, the right margin at right: how loud the margin bell
        rings, if it does, entering the zone; leaving it rearms the bell."""
        in_zone = self.margin_columns and column >= max(0, right + 1 - self.margin_columns)
        if not in_zone:
            self._latch = None
            return None
        if self._latch == (row, right):
            return None
        self._latch = (row, right)
        return self.volumes.margin[self.margin_volume] if self.volumes else "high"

    def rearm(self) -> None:
        """The margin bell rings again at the next keystroke in the zone."""
        self._latch = None

    def reset_tone(self) -> None:
        self.hz, self.ms = TONE_HZ, TONE_MS
