"""The charset device: the four G-sets, which of them GL and GR invoke, and the translation through them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..text import linux_charsets
from ..text.charsets import CHARSETS, NATIONAL_SETS, SUPPLEMENTAL_SETS
from ..operations import Operation
from ..options import DEC_UPSS
from ..parser.core import linux_ground_scanner
from .base import Device

if TYPE_CHECKING:
    from .board import Board

# GL invokes G0 and GR invokes G2, and every G-set holds US ASCII: (gl, gr, g_sets), as save() gives it.
# Most terminals power on so; VT52 mode is so.
POWER_ON_CHARSETS = (0, 2, ("B", "B", "B", "B"))


class CharsetDevice(Device):
    """Owns charset state and applies charset operations.

    `g_sets` holds the designator of the set in each of G0-G3. `gl` is the G-set invoked into
    GL (0x20-0x7F), which SI/SO/LS2/LS3 move; `gr` the one invoked into GR (0xA0-0xFF), which
    LS1R/LS2R/LS3R move. `single_shift` is the G-set SS2/SS3 chose for the next character alone.
    `soft` holds the soft sets loaded (see `devices.fonts`), by designator: one named as a set in
    ROM is used in its place.
    """

    ground = None  # the parser reads controls its usual way
    reading_bytes = False  # the host's bytes are UTF-8

    def __init__(self, board: Board) -> None:
        self.board = board
        self.soft: dict[str, dict[str, str]] = {}
        self.sets = CHARSETS | board.model.own_charsets
        self.power_on = (0, 2, board.model.power_on_g_sets)  # GL, GR and G0-G3, as save() gives them
        self.reset()
        # What "<" designates: the user-preferred supplemental set (DEC Supplemental on a VT220).
        self.preferred = board.model.upss or "%5"
        self.handlers = {
            "SS2": lambda op: self.shift_once(2),
            "SS3": lambda op: self.shift_once(3),
            "LS2": lambda op: self.locking_shift(2),
            "LS3": lambda op: self.locking_shift(3),
            "LS1R": lambda op: self.locking_shift(1, right=True),
            "LS2R": lambda op: self.locking_shift(2, right=True),
            "LS3R": lambda op: self.locking_shift(3, right=True),
            "SCS_G0": lambda op: self.designate(0, op.args[0]),
            "SCS_G1": lambda op: self.designate(1, op.args[0]),
            "SCS_G2": lambda op: self.designate(2, op.args[0]),
            "SCS_G3": lambda op: self.designate(3, op.args[0]),
        }
        if board.model.upss is not None:
            self.handlers["DECRQUPSS"] = lambda op: board.reply(self.preferred_assignment())
        if DEC_UPSS in board.model.provides:
            self.handlers["DECAUPSS"] = self.assign_preferred

    def _recognizes(self, designator: str) -> bool:
        """Whether this is a soft set loaded (and the terminal is in VT200 mode or higher, which they
        need), or a set bittty has and the model's charset repertoire includes it."""
        if designator in self.soft and self.board.conformance_level >= 62:
            return True
        charsets = self.board.model.charsets
        return (designator in self.sets or designator == "<") and (charsets is None or designator in charsets)

    def assign_preferred(self, operation: Operation) -> None:
        """DECAUPSS — make a supplemental set the one "<" designates; any other is ignored."""
        if operation.args in SUPPLEMENTAL_SETS:
            self.preferred = SUPPLEMENTAL_SETS[operation.args]

    def preferred_assignment(self) -> str:
        """The DECAUPSS that assigns the current user-preferred set (DECRQUPSS replies with it)."""
        size = int(self.preferred.startswith("96"))
        return f"\x1bP{size}!u{self.preferred.removeprefix('96')}\x1b\\"

    def designate(self, index: int, designator: str) -> None:
        """Apply an SCS G-set designation, ignoring charsets the terminal lacks (or, in xterm, taking
        ASCII in their place)."""
        board = self.board
        reads = board.model.levels and board.model.levels.reads
        if reads is not None and designator not in self.soft:
            if reads.get(designator, 99) > board.conformance_level:
                return
            self.g_sets[index] = designator if self._has(designator) else "B"
        elif self._has(designator):
            self.g_sets[index] = designator

    def _has(self, designator: str) -> bool:
        """Whether the terminal has this set at its DECSCL level, and a national set in national mode
        where that is a mode."""
        board = self.board
        levels = board.model.levels
        if not self._recognizes(designator):
            return False
        if levels is not None and not (
            levels.charsets.get(designator, 61) <= board.conformance_level <= levels.charsets_until.get(designator, 99)
        ):
            return False
        return not (
            designator in NATIONAL_SETS
            and designator not in self.soft
            and board.modes.recognizes(True, 42)
            and not board.modes.national_charset_mode
        )

    def vt52_graphics(self, enabled: bool) -> None:
        """VT52 ESC F / ESC G: the VT52 graphics set into G0, or US ASCII back."""
        self.g_sets[0] = "vt52" if enabled else "B"

    def translate(self, text: str) -> str:
        """Translate text through the invoked G-sets: GL for 0x20-0x7F, GR for 0xA0-0xFF."""
        # Fast path: nothing pending and both halves are ASCII -> passthrough.
        if (
            self.single_shift is None
            and self.g_sets[self.gl] == "B"
            and self.g_sets[self.gr] == "B"
            and "B" not in self.soft
        ):
            return text
        return "".join(self._translate_char(char) for char in text)

    def _translate_char(self, char: str) -> str:
        """Translate one character through the G-set currently invoked for its half."""
        if self.single_shift is not None:  # SS2/SS3 take the next single character from G2/G3
            gset, key = self.single_shift, char
            self.single_shift = None
        elif 0xA0 <= ord(char) <= 0xFF:  # GR: right half maps through the GR-invoked set
            gset, key = self.gr, chr(ord(char) - 0x80)
        else:  # GL: left half maps through the GL-invoked set
            gset, key = self.gl, char
        designator = self.g_sets[gset]
        if designator == "<":  # below level 3 there is no user-preferred set: it is DEC Supplemental
            designator = self.preferred if self.board.has_feature("UPSS") else "%5"
        return (self.soft.get(designator) or self.sets[designator]).get(key, char)

    def select_ansi_level(self, level: int) -> None:
        """ESC SP L/M/N — ANSI conformance level 1, 2 or 3 (ISO 4873), as xterm sets it up.

        Every level puts ASCII in G0 and invokes it into GL. Levels 1 and 2 have no locking
        shifts, so they also fix ISO Latin-1 in G1 and invoke it into GR.
        """
        self.g_sets[0] = "B"
        self.gl = 0
        if level < 3:
            self.g_sets[1] = "96A"
            self.gr = 1

    def locking_shift(self, gset: int, right: bool = False) -> None:
        """Persistently invoke a G-set: SI/SO (LS0/LS1), LS2 and LS3 into GL; LS1R/LS2R/LS3R into GR."""
        if right:
            self.gr = gset
        else:
            self.gl = gset

    def shift_once(self, gset: int) -> None:
        """SS2/SS3 — take the next character alone from G2 or G3."""
        self.single_shift = gset

    def save(self) -> tuple:
        """GL, GR and the G0-G3 designations, for DECSC."""
        return self.gl, self.gr, tuple(self.g_sets)

    def restore(self, saved: tuple) -> None:
        """Reinstate what save() returned (DECRC)."""
        self.gl, self.gr, g_sets = saved
        self.g_sets = list(g_sets)

    def reset(self) -> None:
        """Reset charset selections to the terminal's power-on sets."""
        self.restore(self.power_on)
        self.single_shift: int | None = None


class LinuxCharsetDevice(Device):
    """The linux console's character sets (bittty.text.linux_charsets): G0 and G1, each a map of 256,
    the map in use, and how the console reads what comes, as vt.c keeps them.

    `g_sets` holds the designators of G0 and G1 ("B" Latin-1, "0" line drawing, "U" the IBM PC's,
    "K" the user's) and `shift` which SO and SI chose; `in_use` is the map the console reads bytes
    through (vc_translate), G-set's or the IBM PC's that SGR 11 and 12 choose. `utf8` is vc_utf,
    `controls_shown` vc_disp_ctrl, and `meta` vc_toggle_meta. With UTF-8 off or controls shown the
    console reads bytes, and the parser's ground scanner (`ground`) changes with what acts.
    """

    def __init__(self, board: Board) -> None:
        self.board = board
        self.power_on = (0, ("B", "0"))  # reset_terminal: G0 Latin-1, G1 the console's line drawing
        self._power_on()
        self.handlers = {
            "SCS_G0": lambda op: self.designate(0, op.args[0]),
            "SCS_G1": lambda op: self.designate(1, op.args[0]),
            "DOCS": lambda op: self.select_coding(op.args[0]),
        }

    def _power_on(self) -> None:
        self.shift, g_sets = self.power_on
        self.g_sets = list(g_sets)
        self.in_use = self.g_sets[self.shift]
        self.utf8, self.controls_shown, self.meta = True, False, False
        self._read()

    def _read(self) -> None:
        """Take up the state: the table bytes go through, and what the parser treats as controls."""
        self.reading_bytes = self.controls_shown or not self.utf8
        self._table = (linux_charsets.META_TABLES if self.meta else linux_charsets.TABLES)[self.in_use]
        if self.controls_shown:
            controls = linux_charsets.SHOWN_CONTROLS
        else:
            controls = linux_charsets.BYTE_CONTROLS if self.reading_bytes else linux_charsets.UTF8_CONTROLS
        self.ground = linux_ground_scanner(controls, "\udc9b" if self.reading_bytes else "\x9b")

    def _change(self) -> None:
        self._read()
        self.board.parser.ground = self.ground

    def translate(self, text: str) -> str:
        """The text as the console shows it: each byte through the map in use, or the UTF-8 decoded."""
        if self.reading_bytes:
            return linux_charsets.shown_from_bytes(text, self._table)
        return text if text.isascii() else linux_charsets.shown_in_utf8(text)

    def designate(self, index: int, designator: str) -> None:
        """vc_setGx: ESC ( and ESC ) with 0, B, U or K; the map in use follows its G-set's."""
        if designator in linux_charsets.MAPS:
            self.g_sets[index] = designator
            if self.shift == index:
                self.in_use = designator
                self._change()

    def locking_shift(self, gset: int, right: bool = False) -> None:
        """SO and SI: G1 or G0, and with G1 the controls shown."""
        self.shift = gset
        self.in_use = self.g_sets[gset]
        self.controls_shown = gset == 1
        self._change()

    def show_controls(self, shown: bool) -> None:
        """CSI 3 h and l: controls shown, or acting."""
        self.controls_shown = shown
        self._change()

    def select_font(self, number: int) -> None:
        """SGR 10, 11 and 12: the G-set's map and controls acting; or the IBM PC's map with controls
        shown, and with 12 each byte's top bit set."""
        self.in_use = self.g_sets[self.shift] if number == 10 else "U"
        self.controls_shown, self.meta = number != 10, number == 12
        self._change()

    def select_coding(self, final: str) -> None:
        """ESC % @ turns UTF-8 off, ESC % G and ESC % 8 on."""
        if final in ("@", "G", "8"):
            self.utf8 = final != "@"
            self._change()

    def save(self) -> tuple:
        """G0, G1 and which is in GL, for DECSC (save_cur)."""
        return self.shift, tuple(self.g_sets)

    def restore(self, saved: tuple) -> None:
        """restore_cur: the G-sets back, and the map in use the G-set's; what is shown stays."""
        self.shift, g_sets = saved
        self.g_sets = list(g_sets)
        self.in_use = self.g_sets[self.shift]
        self._change()

    def reset(self) -> None:
        """RIS (reset_terminal): the power-on sets, UTF-8 on and controls acting."""
        self._power_on()
        self.board.parser.ground = self.ground
