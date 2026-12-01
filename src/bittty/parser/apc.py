"""APC (Application Program Command) strings: ECMA-48 leaves their meaning to the application,
so a terminal names the ones it knows by how they start.

kitty's graphics protocol is APC G, control data, ``;`` and a payload: ``G a=T,f=100;<base64>``.
"""

from __future__ import annotations

from ..operations import Operation


def parse_apc_operation(content: str, raw: str) -> Operation:
    """The operation an APC's content (between introducer and terminator) names."""
    if content.startswith("G"):
        controls, _, payload = content[1:].partition(";")
        return Operation("KITTY_GRAPHICS", (controls, payload), raw)
    return Operation("APC", (content,), raw)
