"""Base64 that arrives in pieces: iTerm2's files and kitty's notifications.

A piece may end anywhere, even mid-group, and may carry its own padding (kitty lets a sender
encode each chunk on its own), so each whole group of four is decoded as it comes and the
rest waits for the next piece. Whitespace is ignored. Past a limit, or on text that is not
base64, the stream is broken and keeps nothing.
"""

from __future__ import annotations

import binascii


class Base64Stream:
    """Decodes base64 as it arrives, up to `limit` bytes."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.data = bytearray()
        self.pending = ""  # base64 short of a whole group of four
        self.broken = False

    def put(self, text: str) -> None:
        if self.broken:
            return
        text = self.pending + "".join(text.split())
        whole = len(text) - len(text) % 4
        self.pending = text[whole:]
        try:
            self.data += binascii.a2b_base64(text[:whole])
        except binascii.Error:
            self.broken = True
        if len(self.data) > self.limit:
            self.broken, self.data = True, bytearray()

    def contents(self) -> bytes | None:
        """What came, the last group padded if it was not; None if it was not base64 or was too big."""
        if self.pending:
            self.put("=" * (-len(self.pending) % 4))
        return None if self.broken else bytes(self.data)
