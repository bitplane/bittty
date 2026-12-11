"""The answerback message: what the terminal sends when the host's ENQ asks who it is.

Set-Up keeps one in the terminal's memory. The VT510's host loads another with DECLANS, which RIS
forgets for Set-Up's and DECSTR keeps. DECCANSM conceals the message, so Set-Up no longer shows it,
until a new one is assigned; ENQ still sends it.
"""

from __future__ import annotations

import re

_DECLANS = re.compile(r"(?:[0-9A-Fa-f]{2}){0,30}")  # up to 30 characters, as hex pairs


class Answerback:
    """The message ENQ sends, Set-Up's copy of it, and whether it is concealed."""

    def __init__(self, message: str = "") -> None:
        self._message = self._set_up = message
        self.concealed = False

    @property
    def message(self) -> str | None:
        """The message, or None while it is concealed."""
        return None if self.concealed else self._message

    def set_up(self, message: str) -> None:
        """Set-Up assigns a message, which it keeps."""
        if not isinstance(message, str):
            raise TypeError("answerback must be a string")
        self._message = self._set_up = message
        self.concealed = False

    def load(self, encoding: int, data: str) -> None:
        """DECLANS: the host's message. Any encoding but 1 (hex pairs) is ignored, and so is a message
        that is not one."""
        if encoding == 1 and _DECLANS.fullmatch(data):
            self._message = bytes.fromhex(data).decode("latin-1")
            self.concealed = False

    def conceal(self) -> None:
        """DECCANSM: concealed until a new message is assigned."""
        self.concealed = True

    def recall(self) -> None:
        """RIS: Set-Up's message again."""
        self._message = self._set_up

    def answer(self) -> str:
        """What ENQ sends, concealed or not."""
        return self._message
