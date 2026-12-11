"""The keyboard LEDs the host lights with DECLL.

The VT100 has four programmable LEDs, L1-L4 (the VT102 one): Ps 0 puts them all out and n lights
Ln. The VT510's keyboard has Num Lock, Caps Lock and Scroll Lock, in that order, which DECLL lights
the same way while DECKLHIM gives them to the host, and 20 + n puts one out.
"""

from __future__ import annotations


class KeyboardLeds:
    """A row of LEDs the host loads, and whether it can put one out alone (20 + n)."""

    def __init__(self, count: int, *, put_out: bool = False) -> None:
        self.lit = (False,) * count
        self._put_out = put_out

    def load(self, params: list[int | None]) -> bool:
        """DECLL's selective parameters, in order; True if any LED changed."""
        lit = list(self.lit)
        for ps in params:
            ps = ps or 0
            if ps == 0:
                lit = [False] * len(lit)
            elif ps <= len(lit):
                lit[ps - 1] = True
            elif self._put_out and 21 <= ps <= 20 + len(lit):
                lit[ps - 21] = False
        return self._show(tuple(lit))

    def clear(self) -> bool:
        """All out (RIS); True if any was lit."""
        return self._show((False,) * len(self.lit))

    def _show(self, lit: tuple[bool, ...]) -> bool:
        changed, self.lit = lit != self.lit, lit
        return changed
