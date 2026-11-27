"""The physical printer mechanism: settings that outlive a language switch, and the carriage they drive."""

from __future__ import annotations

from dataclasses import replace

from .carriage import Carriage
from .pages import PrinterDownloadedGlyph
from .state import PrinterLanguage, PrinterSettings


# Controls and DEL take no room on the paper: the head passes them by.
_NON_PRINTABLE_BYTES = bytes(range(0x20)) + b"\x7f" + bytes(range(0x80, 0xA0))


class PrinterMechanism:
    """The physical machine: what it is set to, the carriage, and the memory for downloaded characters.

    A language is a decoder that drives this; the mechanism's settings outlive the
    switch between them, which is why entering and leaving IBM ProPrinter emulation
    parks and restores exactly that value. Parsers move the head through `carriage`.
    """

    __slots__ = ("carriage", "glyphs", "settings")

    def __init__(self, carriage: Carriage) -> None:
        self.carriage = carriage
        self.settings = PrinterSettings()
        self.glyphs: dict[int, PrinterDownloadedGlyph] = {}

    def set(self, **changes) -> None:
        """Change some settings, keeping the rest."""
        self.settings = replace(self.settings, **changes)

    def set_rendition(self, **changes) -> None:
        self.settings = replace(self.settings, rendition=replace(self.settings.rendition, **changes))

    def set_characters(self, **changes) -> None:
        self.settings = replace(self.settings, characters=replace(self.settings.characters, **changes))

    def power_on(self, language: PrinterLanguage) -> None:
        """Every setting and the layout back to power-on; what is already on the paper stays."""
        self.settings = PrinterSettings()
        self.carriage.reset(language)

    # --- printing ---------------------------------------------------------- #

    def print(self, data: bytes) -> None:
        """Print bytes, consuming any pending single shift as they pass under the head."""
        printable = data.translate(None, _NON_PRINTABLE_BYTES)
        if not printable:
            return
        shifted_index = self._single_shifted_index(printable)
        if shifted_index is None:
            self.carriage.print_text(printable)
            return
        shifted = self.settings
        if shifted_index:
            self.set_characters(single_shift=None)
            self.carriage.print_text(printable[:shifted_index])
            self.settings = shifted
        self.carriage.print_text(printable[shifted_index : shifted_index + 1])
        self.set_characters(single_shift=None)
        self.carriage.print_text(printable[shifted_index + 1 :])

    def print_verbatim(self, data: bytes) -> None:
        """Print bytes exactly as given, controls included, without character-set interpretation."""
        self.carriage.print_text(data)

    def _single_shifted_index(self, data: bytes) -> int | None:
        characters = self.settings.characters
        gset = characters.single_shift
        if gset is None:
            return None
        is_96 = characters.g_sets[gset].size == 96
        return next(
            (
                index
                for index, byte in enumerate(data)
                if byte >= 0xA0 or 0x21 <= byte <= 0x7E or is_96 and byte == 0x20
            ),
            None,
        )

    def load_font(self, data: bytes) -> None:
        """IBM ESC =: keep 13-byte character definitions from a start code; an empty download clears them.

        A download that is not a whole number of definitions is ignored.
        """
        if not data:
            self.glyphs.clear()
            return
        if len(data) < 2 or (len(data) - 2) % 13:
            return
        start_code = data[1]
        for offset in range(2, len(data), 13):
            code_point = (start_code + (offset - 2) // 13) & 0xFF
            entry = data[offset : offset + 13]
            self.glyphs[code_point] = PrinterDownloadedGlyph(code_point, entry[:2], entry[2:])
