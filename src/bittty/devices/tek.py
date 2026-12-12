"""The Tektronix card: xterm's emulation of a Tektronix 4014, a second terminal in the same box.

Mode 38 (DECTEK) hands the child's output to this card instead of the VT grammar, until ESC ETX
hands it back. The 4014 reads its bytes in one of four modes: alpha (text at the cursor), graph
(GS: vectors between addresses), point plot (FS, and ESC FS's special point plot: dots), and
incremental plot (RS: one step at a time in any of eight directions). An address is up to five
bytes, told apart by their high bits: high y, an optional extra byte of low bits, low y, high x,
and low x, which ends it; bytes that have not changed since the last address may be left out.

The grammar is xterm 407's (Tekproc.c, Tekparse, and the tables of TekPrsTbl.c), byte for byte.
What it leaves out: xterm's COPY (ESC ETB) writes the codes to a file, and the board has no
files; and ginTerminator, an X resource, is xterm's default, none.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..parser.osc import parse_osc_operation
from ..present import TekModeChanged
from ..graphics.tek import HEIGHT, SIZES, SOLID, WIDTH, Lettering, Vector
from .base import Device

if TYPE_CHECKING:
    from ..parser import Parser
    from .board import Board

# The parse states, each one of xterm's tables.
ALPHA, ESCAPE, BYPASS, BYPASS_ESCAPE, INCREMENTAL, GRAPH, POINT, SPECIAL_POINT = range(8)
_PLOTTING = (GRAPH, POINT, SPECIAL_POINT)
_EAST, _WEST, _NORTH, _SOUTH = 1, 2, 4, 8
_HIGH, _LOW = 31 << 7, 31 << 2


def _table(controls: dict[int, str], *runs: tuple[int, int, str], rest: str = "ignore") -> tuple[str, ...]:
    actions = [rest] * 256
    for first, last, action in runs:
        actions[first : last + 1] = [action] * (last - first + 1)
    for byte, action in controls.items():
        actions[byte] = action
    return tuple(actions)


# The controls every mode but the escapes reads alike.
_CONTROLS = {7: "bel", 8: "bs", 9: "tab", 10: "lf", 11: "up", 13: "cr", 27: "escape", 28: "point_mode",
             29: "graph_mode", 30: "incremental_mode", 31: "alpha_mode"}  # fmt: skip
# After ESC, and after ESC in bypass: what is not listed goes back to the mode (or stays in bypass).
_ESCAPES = {3: "vt_mode", 5: "report", 7: "bel", 8: "bs", 9: "tab", 10: "ignore", 11: "up", 12: "page",
            13: "ignore", 23: "copy", 26: "gin", 27: "ignore", 28: "special_point_mode", 29: "graph_mode",
            30: "incremental_mode", 31: "alpha_mode", 126: "ignore"}  # fmt: skip
_STEPS = {65: _EAST, 66: _WEST, 68: _NORTH, 69: _NORTH | _EAST, 70: _NORTH | _WEST, 72: _SOUTH,
          73: _SOUTH | _EAST, 74: _SOUTH | _WEST}  # fmt: skip
_BEAM = (96, 100), (103, 108), (111, 116), (119, 119)

TABLES = {
    ALPHA: _table(_CONTROLS, (32, 32, "space"), (33, 126, "print"), (160, 255, "print")),
    BYPASS: _table({**_CONTROLS, 27: "bypass_escape"}),
    INCREMENTAL: _table({**_CONTROLS, 32: "pen_up", 80: "pen_down", **dict.fromkeys(_STEPS, "step")}),
    GRAPH: _table(_CONTROLS, (32, 127, "address")),
    POINT: _table(_CONTROLS, (32, 127, "address")),
    SPECIAL_POINT: _table(_CONTROLS, (32, 127, "intensity")),
    ESCAPE: _table(
        {**_ESCAPES, 14: "mode", 15: "mode", 24: "bypass", 93: "osc"},
        (0, 127, "mode"),
        (56, 59, "character_size"),
        *((first, last, "beam") for first, last in _BEAM),
    ),
    BYPASS_ESCAPE: _table(_ESCAPES, (0, 125, "bypass"), (127, 127, "bypass"), (160, 255, "bypass")),
}
_TEXT_STATES = {ALPHA: "print"}  # past the tables' 256: wide characters print in alpha mode


class TekDevice(Device):
    """The 4014: its beam, its storage tube (`drawn`), and the parse state of its grammar."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.handlers = {}
        self.active = False  # whether it, not the VT grammar, reads the child's output
        self.drawn: list[Vector | Lettering] = []  # what glows on the tube, oldest first
        self.gin = False  # graphic input: the crosshair is up, waiting for a key
        self.crosshair = (0, 0)  # where the chrome has the crosshair, in tube units
        self.size = 0  # the character size, an index of SIZES
        self._page_size = 0  # the size at the last PAGE, whose top line the next PAGE homes to (xterm's TEKHOME)
        self.line_type = SOLID
        self.margin = 0  # alpha mode's two margins: the left edge, then the middle
        self.x, self.y = 0, SIZES[0].home  # the beam: the alpha cursor, and where vectors start
        self._last = (0, 0)  # the last address read, which a short one takes its other bytes from
        self._mode = self._state = ALPHA
        self._pen_down = False
        self._reading: tuple[int, int, int] | None = None  # an address part read: x, y, low y bytes seen
        self._after_gs = False  # GS BEL puts the pen down for the first address
        self._osc: list[str] | None = None

    # --- switching grammars --- #

    def enter(self) -> None:
        """Mode 38 set: the child's output is the 4014's until ESC ETX."""
        if not self.active:
            self.active = True
            self.board.parser.tek = self.feed
            self._tell()

    def _leave(self) -> None:
        self.active = False
        self.board.parser.tek = None
        self._tell()

    def _tell(self) -> None:
        self.board.present(TekModeChanged(self.active, self.gin))

    def feed(self, parser: Parser) -> bool:
        """Read the child's output from the parser's pos: True when ESC ETX hands the rest back to the
        VT grammar. Each character is used up before it is read, so one that fails is lost alone."""
        text = parser.buffer
        while parser.pos < len(text):
            parser.pos += 1
            if self._read(text[parser.pos - 1]):
                return True
        return False

    # --- the grammar --- #

    def _read(self, char: str) -> bool:
        """One character; True when it hands the output back to the VT grammar."""
        code = ord(char)
        if self._osc is not None:
            self._collect(char, code)
            return False
        if self._after_gs:
            self._after_gs = False
            self._pen_down = code == 7
            if self._pen_down:
                return False
        if self._reading is not None:
            if code >= 32 and self._state in _PLOTTING:
                self._address_byte(code)
                return False
            self._reading = None  # a control abandons it
        action = TABLES[self._state][code] if code < 256 else _TEXT_STATES.get(self._state, "ignore")
        if action == "vt_mode":
            self._state = self._mode
            self._leave()
            return True
        getattr(self, "_on_" + action)(char, code)
        return False

    def _on_ignore(self, char: str, code: int) -> None:
        pass

    def _on_mode(self, char: str, code: int) -> None:
        self._state = self._mode

    def _switch(self, mode: int) -> None:
        self._gin_off()
        self._mode = self._state = mode

    def _on_alpha_mode(self, char: str, code: int) -> None:
        self._switch(ALPHA)

    def _on_graph_mode(self, char: str, code: int) -> None:
        self._switch(GRAPH)
        self._after_gs = True

    def _on_point_mode(self, char: str, code: int) -> None:
        self._switch(POINT)

    def _on_special_point_mode(self, char: str, code: int) -> None:
        self._switch(SPECIAL_POINT)

    def _on_incremental_mode(self, char: str, code: int) -> None:
        self._switch(INCREMENTAL)

    def _on_escape(self, char: str, code: int) -> None:
        self._state = ESCAPE

    def _on_bypass(self, char: str, code: int) -> None:
        self._state = BYPASS

    def _on_bypass_escape(self, char: str, code: int) -> None:
        self._state = BYPASS_ESCAPE

    def _on_character_size(self, char: str, code: int) -> None:
        self.size = code & 3
        self._state = self._mode

    def _on_beam(self, char: str, code: int) -> None:
        """ESC ` to ESC w: the line type in the low bits; the z axis (defocused, write-through) is not drawn."""
        if code & 7 <= 4:
            self.line_type = code & 7
        self._state = self._mode

    def _on_copy(self, char: str, code: int) -> None:
        self._gin_off()
        self._state = self._mode

    def _on_bel(self, char: str, code: int) -> None:
        self._gin_off()
        self.board.console.bell()
        self._state = self._mode

    def _on_page(self, char: str, code: int) -> None:
        """PAGE: the tube erased, the cursor home on the first margin, and alpha mode. Home is the
        top line of the size there was at the last PAGE, as in xterm 407."""
        self.drawn.clear()
        self.x, self.y, self.margin = 0, SIZES[self._page_size].home, 0
        self._page_size = self.size
        self._switch(ALPHA)

    def _on_report(self, char: str, code: int) -> None:
        """ESC ENQ: the status byte and the cursor's address; in GIN, the crosshair's, with no status."""
        if self.gin:
            self._gin_off()
            self._enquire(None, *self.crosshair)
        else:
            self._enquire(chr(0o64 | (2 if self.margin else 0)), self.x, self.y)
        self._state = self._mode

    def _on_gin(self, char: str, code: int) -> None:
        self.gin = True
        self._tell()
        self._state = BYPASS

    def _on_osc(self, char: str, code: int) -> None:
        self._osc = []

    def _collect(self, char: str, code: int) -> None:
        """xterm's OSC in Tek mode: printable characters up to BEL, then done as the VT window does it."""
        if code == 7:
            content = "".join(self._osc)
            operation = parse_osc_operation(content, f"\x1b]{content}\x07")
            self.board.registry.get(operation.name, self.board.handle_operation)(operation)
        elif 32 <= code & 0x7F < 127 and len(self._osc) < 510:
            self._osc.append(char)
            return
        self._osc = None
        self._state = self._mode

    # --- the cursor --- #

    def _on_cr(self, char: str, code: int) -> None:
        self._gin_off()
        self.x = WIDTH // 2 if self.margin else 0
        self._mode = self._state = ALPHA

    def _on_lf(self, char: str, code: int) -> None:
        self._gin_off()
        size = SIZES[self.size]
        line = self.y // size.height - 1
        if line < 0:
            line = size.lines - 1
            self._other_margin()
        self.y = line * size.height

    def _on_up(self, char: str, code: int) -> None:
        self._gin_off()
        self._state = self._mode
        size = SIZES[self.size]
        line = (self.y + size.height - 1) // size.height + 1
        if line >= size.lines:
            line = 0
            self._other_margin()
        self.y = line * size.height

    def _other_margin(self) -> None:
        """Off the top or bottom: the other margin, the cursor moved across with it."""
        self.margin = 1 - self.margin
        if self.margin and self.x < WIDTH // 2:
            self.x += WIDTH // 2
        elif not self.margin and self.x >= WIDTH // 2:
            self.x -= WIDTH // 2

    def _on_space(self, char: str, code: int) -> None:
        self._forward()

    def _on_tab(self, char: str, code: int) -> None:
        self._gin_off()
        self._state = self._mode
        self._forward()

    def _forward(self) -> None:
        size = SIZES[self.size]
        self.x += size.width
        if self.x > WIDTH:
            line = self.y // size.height - 1
            if line < 0:
                self.margin = 1 - self.margin
                line = size.lines - 1
            self.y = line * size.height
            self.x = WIDTH // 2 if self.margin else 0

    def _on_bs(self, char: str, code: int) -> None:
        self._gin_off()
        self._state = self._mode
        size = SIZES[self.size]
        self.x -= size.width
        if self.x < (WIDTH // 2 if self.margin else 0):
            line = (self.y + size.height - 1) // size.height + 1
            if line >= size.lines:
                self.margin = 1 - self.margin
                line = 0
            self.y = line * size.height
            self.x = (size.per_line - 1) * size.width

    def _on_print(self, char: str, code: int) -> None:
        last = self.drawn[-1] if self.drawn else None
        size = SIZES[self.size]
        if (
            isinstance(last, Lettering)
            and (last.y, last.size) == (self.y, self.size)
            and last.x + len(last.text) * size.width == self.x
        ):
            self.drawn[-1] = Lettering(last.x, last.y, last.size, last.text + char)
        else:
            self.drawn.append(Lettering(self.x, self.y, self.size, char))
        self._forward()

    # --- plotting --- #

    def _on_pen_up(self, char: str, code: int) -> None:
        self._pen_down = False

    def _on_pen_down(self, char: str, code: int) -> None:
        self._pen_down = True

    def _on_step(self, char: str, code: int) -> None:
        bits = _STEPS[code]
        x = self.x + (1 if bits & _EAST else -1 if bits & _WEST else 0)
        y = self.y + (1 if bits & _NORTH else -1 if bits & _SOUTH else 0)
        self._draw(x, y) if self._pen_down else self._move(x, y)

    def _on_address(self, char: str, code: int) -> None:
        self._reading = (*self._last, 0)
        self._address_byte(code)

    def _on_intensity(self, char: str, code: int) -> None:
        """Special point plot: each address follows a byte of intensity, which is not drawn."""
        self._reading = (*self._last, 0)

    def _address_byte(self, code: int) -> None:
        x, y, low_y = self._reading
        bits = code & 31
        if code < 0x40:  # high y, or high x once a low y is in
            if low_y:
                x = x & ~_HIGH | bits << 7
            else:
                y = y & ~_HIGH | bits << 7
        elif code < 0x60:  # low x ends it
            self._reading = None
            self._last = (x & ~_LOW | bits << 2, y)
            self._addressed(*self._last)
            return
        else:  # low y; a second one makes the first the extra byte of the lowest bits
            if low_y:
                extra = y >> 2 & 15
                x, y = x & ~3 | extra & 3, y & ~3 | extra >> 2 & 3
            y = y & ~_LOW | bits << 2
            low_y += 1
        self._reading = (x, y, low_y)

    def _addressed(self, x: int, y: int) -> None:
        if self._state != GRAPH:
            self._move(x, y)
            self._draw(x, y)
        elif self._pen_down:
            self._draw(x, y)
        else:
            self._move(x, y)
            self._pen_down = True

    def _move(self, x: int, y: int) -> None:
        self.x, self.y = x, y

    def _draw(self, x: int, y: int) -> None:
        self.drawn.append(Vector(self.x, self.y, x, y, self.line_type))
        self.x, self.y = x, y

    # --- graphic input --- #

    def point_crosshair(self, x: int, y: int) -> None:
        """Where the chrome has the crosshair, kept on the screen."""
        self.crosshair = (min(max(x, 0), WIDTH - 1), min(max(y, 0), HEIGHT - 1))

    def key_pressed(self, char: str) -> None:
        """GIN: the key goes back with the crosshair's address, and the crosshair is taken down."""
        self._enquire(char, *self.crosshair)
        self._gin_off()

    def _gin_off(self) -> None:
        if self.gin:
            self.gin = False
            self._tell()

    def _enquire(self, status: str | None, x: int, y: int) -> None:
        address = "".join(chr(0x20 | value >> shift & 31) for value in (x, y) for shift in (7, 2))
        self.board.reply((status or "") + address)
