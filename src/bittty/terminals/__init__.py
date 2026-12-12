"""Terminals: the chrome a human looks at, named by venue.

Kept in its own package so the board never imports terminal code —
the "board is never subclassed by a terminal" rule, enforced structurally. A terminal that
draws asks a Compositor for each frame, and turns its cells into whatever its venue shows.
"""

from .base import Terminal
from .compositor import Compositor, Frame
from .stdio import StdioTerminal

__all__ = ["Compositor", "Frame", "Terminal", "StdioTerminal"]
