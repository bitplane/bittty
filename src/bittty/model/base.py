"""What a model is: the `Model` dataclass and the parts it is built from.

Its modes are a `Repertoire`, what DECSCL's lower levels take away its `OperatingLevels`, and its
graphics and fonts each a part of their own. The models themselves are in the modules beside
this one, a family to each."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from ..colour.palette import PaletteDefaults
from ..connections.buffers import TransmitBufferSpec
from ..connections.serial_line import SerialLine
from ..console.speaker import BellVolumes
from ..devices.modes import CRM, EBM, FEAM, FETM, GATM, HEM, MATM, PUM, SATM, SRTM, TSM, TTM, VEM, ModeSpec
from ..graphics.sixel import XTERM_REGISTERS
from ..keyboard.buffer import KeyboardBufferSpec
from ..keyboard.keymap import XTERM_KEYMAP, KeyMap
from ..options import EDITING, NO_PRINTER, Option, PrinterCapabilities


def fixed_at(status: int, *modes: ModeSpec) -> dict[ModeSpec, int]:
    """Modes the host cannot change, reporting this DECRQM status."""
    return dict.fromkeys(modes, status)


# The ECMA-48 modes DEC terminals (and xterm) never implemented: GATM, SRTM, VEM, HEM, PUM,
# FEAM, FETM, MATM, TTM, SATM, TSM and EBM, permanently reset (VT420 user guide table 9-2).
# CRM (show controls): "The host cannot change the setting of CRM. You can only change CRM
# from set-up" (VT320 and VT420 user guides); bittty has no Set-Up, so it stays reset.
SET_UP_CRM = fixed_at(2, CRM)
UNIMPLEMENTED_ANSI_MODES = fixed_at(4, GATM, SRTM, VEM, HEM, PUM, FEAM, FETM, MATM, TTM, SATM, TSM, EBM)


@dataclass(frozen=True)
class SixelGraphics:
    """A model that draws sixel images (see `bittty.graphics.sixel`): whose rules it draws them by, its
    colour registers, how many and how they power on, and the largest image it draws.

    The defaults are xterm 407's as a VT340. xterm lays images out on its font's cells; a VT340's
    pixels are its own, its cell always the model's `cell_px`."""

    rules: Literal["xterm", "vt340"] = "xterm"
    registers: int = 1024  # xterm's numColorRegisters, and the most XTSMGRAPHICS sets
    palette: tuple[tuple[int, int, int], ...] = XTERM_REGISTERS
    max_size: tuple[int, int] = (1000, 1000)  # xterm's maxGraphicSize


@dataclass(frozen=True)
class KittyGraphics:
    """A model that draws images by the kitty graphics protocol (see
    `devices.kitty_graphics`): how many bytes of pixels it keeps before the oldest images go
    (kitty's 320 MB)."""

    quota: int = 320 * 1024 * 1024


@dataclass(frozen=True)
class Iterm2Images:
    """A model that shows iTerm2's inline images (see `devices.iterm2`): the largest file it takes,
    decoded (a guard of its own: iTerm2 has none)."""

    max_file: int = 64 * 1024 * 1024


@dataclass(frozen=True)
class SoftFonts:
    """A model's soft character sets (DECDLD, see `bittty.graphics.soft_fonts`).

    `cells` is its text cell in pixels for each font set size (DECDLD's Pss) it takes: 1 is 80
    columns of 24 lines (0 is the same), 2 is 132 columns, and on the VT420 and VT510 11 and 12
    are 80 and 132 columns of 36 lines, 21 and 22 of 48. A font is drawn in the cell it was made
    for, and a chrome scales that cell to its own.

    A VT200 font (character matrix 2, 3 or 4: 5, 6 or 7 pixels wide and 10 high) is drawn in an
    8 x 10 box; a terminal whose cells are taller stretches it to their height, "the same
    height as the hard sets" (VT510).
    """

    cells: dict[int, tuple[int, int]]
    buffers: int = 1  # how many sets it holds at once: font numbers 1 up, 0 the first empty one
    sizes: tuple[int, ...] = (94, 96)  # the sizes of set it takes
    default_matrix: int = 0  # what a character matrix of 0 means: 0 is the cell's width
    stretches_vt200: bool = False
    keeps_shown: bool = False  # a load leaves the characters on the screen as they were drawn


@dataclass(frozen=True)
class VgaAttributes:
    """A model whose cells are VGA text: a character and an attribute byte, as the linux
    console builds it (see `bittty.text.linux_attributes`). VGA text has no italic, underline or
    half-bright, so the console shows them as these colours, the first that applies in this
    order. setterm 1 and 2 change the underline and half-bright ones; the italic one is a
    boot parameter (vt.italic)."""

    italic: int = 2  # green
    underline: int = 6  # cyan
    half_bright: int = 8  # dark grey


@dataclass(frozen=True)
class Repertoire:
    """A model's modes, in one place: those the host changes, how they power on, and those it cannot change."""

    settable: frozenset[ModeSpec]  # the host sets and resets these (SM/RM, DECSET/DECRST)
    # Set at power-on and RIS, against each mode's own default. One outside `settable` is a
    # register the host can neither change nor ask about (the Linux console's Alt sends ESC).
    power_on: frozenset[ModeSpec] = frozenset()
    # Modes the host cannot change, by the DECRQM status they report: 1 or 2 for a setting
    # made elsewhere (Set-Up, a resource), 3 permanently set, 4 permanently reset.
    fixed: dict[ModeSpec, int] = field(default_factory=dict)


@dataclass(frozen=True)
class OperatingLevels:
    """What DECSCL takes away. Asked for a level from 61 up to the highest of `steps`, it selects the
    lowest step at or above it, and resets. Below a control's level the terminal ignores it, and above
    its last level too; below a
    mode's level the host can't change it and DECRQM doesn't know it; below a character set's level
    a designation of it is ignored, and above its last level too; below an SGR parameter's level it does nothing; below a feature's
    level the terminal goes without it."""

    steps: tuple[int, ...]  # the levels it has
    controls: Mapping[str, int]
    controls_until: Mapping[str, int] = field(default_factory=dict)  # the last level some controls are at
    modes: Mapping[ModeSpec, int] = field(default_factory=dict)
    charsets: Mapping[str, int] = field(default_factory=dict)
    charsets_until: Mapping[str, int] = field(default_factory=dict)  # the last level some sets are at
    renditions: Mapping[int, int] = field(default_factory=dict)
    features: Mapping[str, int] = field(default_factory=dict)
    hard_reset: bool = False  # RIS rather than DECSTR
    # xterm's parser reads each designation from a level, and ignores any other. One it reads but
    # has no set for, at that level or in national mode, designates ASCII.
    reads: Mapping[str, int] | None = None


def from_level(level: int, *items: str | int | ModeSpec) -> dict:
    """Controls, modes, character sets, SGR parameters or features from this DECSCL level up."""
    return dict.fromkeys(items, level)


# XTWINOPS: 1-11 change the window, 13-21 report it, 22 and 23 keep a stack of titles, and from 24
# the lines per page (DECSLPP). 12 and 17 are no one's.
WINDOW_OPS = frozenset({*range(1, 12), 13, 14, 15, 16, *range(18, 25)})
DYNAMIC_COLOURS = frozenset(range(10, 20))


@dataclass(frozen=True)
class Model:
    """A terminal type expressed as data."""

    name: str
    da1_response: str  # Primary Device Attributes (answer to CSI c)
    da2_response: str | None = None  # Secondary DA (CSI > c); None if unsupported
    da3_response: str | None = "\033P!|00000000\033\\"  # Tertiary DA (CSI = c); None if unsupported
    # The primary DA in VT100 mode, as Set-Up's Terminal ID chooses it (VT220 RM 4.17.1.1): "\033[?1;2c"
    # for the VT100 ID, "\033[?1;0c" the VT101, "\033[?6c" the VT102. None: da1_response, the VT220 ID.
    vt100_mode_da1: str | None = None
    # DECTID's choices, by its Ps: the primary DA each Terminal ID answers with. Empty: no DECTID.
    terminal_ids: Mapping[int, str] = field(default_factory=dict)
    # Whether DECSTR restores DECSMKR's defaults, as the VT420's table 13-1 has it (the VT510's has no row).
    decstr_restores_modifier_keys: bool = False
    # DECSCL's level at power-on, which RIS leaves alone (xterm 407: decTerminalID's).
    conformance_level: int = 62
    # What DECSCL's lower levels take away; None: nothing, and it selects any level.
    levels: OperatingLevels | None = None
    # Default colours (16 ANSI + fg/bg/cursor) this terminal presents.
    palette: PaletteDefaults = PaletteDefaults()
    # Charset designators this terminal recognises for SCS; None means "all".
    charsets: frozenset[str] | None = None
    # The SGR parameters it has, as DEC's terminals list them; None: all that bittty reads.
    renditions: frozenset[int] | None = None
    # Sets this terminal draws its own way, by designator, in place of bittty's (charsets.CHARSETS).
    own_charsets: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    # Operations its devices handle that this terminal does nothing for (GNU screen's FF).
    ignores: frozenset[str] = frozenset()
    # How it ends its control strings (parser.core.STRING_RULES): as xterm, GNU screen, tmux or urxvt.
    strings: Literal["xterm", "screen", "tmux", "urxvt"] = "xterm"
    # False: a character from 0x80 to 0x9F does nothing, rather than being a C1 control.
    c1_controls: bool = True
    # The private modes DECSTR sets (True) and resets (False) after its soft reset: urxvt's and xterm's.
    soft_reset_modes: Mapping[int, bool] = field(default_factory=dict)
    # False: XTWINOPS 20 and 21 report empty labels, never the real ones (VTE, for CVE-2003-0070).
    reports_titles: bool = True
    # XTVERSION's answer, its name and version; None: no such report.
    version: str | None = None
    # The XTWINOPS it acts on or answers, 24 standing for every Ps from 24 (DEC's DECSLPP).
    window_ops: frozenset[int] = frozenset()
    # The dynamic colours (OSC 10-19) it sets and reports, and resets (OSC 110-119).
    dynamic_colours: frozenset[int] = frozenset()
    # How it reads a colour spec (colour_specs.READERS): with Xlib's XParseColor as xterm does, or
    # its own way.
    colour_specs: Literal["xlib", "urxvt", "vte", "kitty", "tmux"] = "xlib"
    # False: DECSC keeps the position, rendition and character sets, and DECRC leaves origin mode
    # alone and no wrap pending (vt.c's save_cur, urxvt's scr_cursor).
    saves_cursor_modes: bool = True
    # True: DECBI and DECFI pan at the page's edge, as xterm 407 does; False: DEC ignores them there.
    indexes_pan_at_page_edge: bool = False
    # False: only origin mode's region stops CUU, CUD, CNL, CPL and VPR, never a margin the cursor
    # starts inside (vt.c's gotoxy, kitty's screen_ensure_bounds).
    moves_stop_at_margins: bool = True
    # What ENQ answers until the user sets an answerback message.
    answerback: str = ""
    # The host line at the factory: its flow control decides whether the host's XOFF stops it.
    serial_line: SerialLine = SerialLine()
    # G0-G3 at power-on and reset, and what DECRC restores unsaved.
    power_on_g_sets: tuple[str, str, str, str] = ("B", "B", "B", "B")
    # Informational colour depth: "monochrome", "16", "256", or "truecolor".
    color_depth: str = "truecolor"
    # How this terminal encodes function keys and keyboard modifiers.
    keymap: KeyMap = field(default=XTERM_KEYMAP)
    # The modes this terminal has; its options add to them (see settable_modes).
    modes: Repertoire = Repertoire(frozenset())
    # TERM-compatible name reported by XTGETTCAP; defaults to the model name.
    term_name: str | None = None
    # The terminfo entry the child is told it runs on (TERM); defaults to the model name.
    terminfo: str | None = None
    # Hardware fitted at power-on; contributes to the repertoire below.
    options: frozenset[Option] = field(default_factory=frozenset)
    # Non-mode control functions in the model's own software (e.g. the kitty
    # keyboard protocol), as opposed to being contributed by a fitted option.
    control_capabilities: frozenset[str] = EDITING
    # DEC hardware uses 0 for a valid DECRQSS request; modern emulators use 1.
    decrqss_valid_is_one: bool = True
    # xterm, rxvt-unicode and VTE end an OSC answer as its request ended, BEL or ST; kitty always with ST.
    osc_answer_ends_as_asked: bool = True
    udk_capacity: int = 4096  # byte budget for downloaded function-key strings
    # DECSSDT at power-on and RIS (0 none, 1 indicator); the status line needs DEC_STATUS_LINE.
    status_line_type: int = 0
    # Bytes of macro memory (DECDMAC); None: no macro reports at all. xterm answers with none.
    macro_space: int | None = None
    # The user-preferred supplemental set at power-on (DECRQUPSS); None: no such report.
    upss: str | None = None
    # The keyboard DSR's Ptyp for a VT and an enhanced PC layout; () is the VT220's report of
    # the language alone, and None no report at all.
    keyboard_types: tuple[int, ...] | None = None
    # Minutes without activity before the screen blanks at power-on; 0 never (the VT510's CRT saver).
    blank_timeout: int = 0
    # The lines a second smooth scroll adds: "6 lines per second" (VT100 UG, at 60 Hz); the VT510's
    # Smooth 2 is 9 (DECSSCLS).
    smooth_scroll_rate: int = 6
    # What the keyboard keeps while the host's XOFF stops the line, and how full it locks (keyboard/buffer.py).
    # None: keys wait with the rest of what the terminal sends.
    keyboard_buffer: KeyboardBufferSpec | None = None
    # What the terminal's sending keeps while the host's XOFF stops the line (connections/buffers.py).
    transmit_buffer: TransmitBufferSpec = TransmitBufferSpec()
    # Whether RIS sends XOFF as it begins and XON when it is done (the VT420 RM and the VT510 RM).
    ris_flow_control: bool = False
    # Whether resizing always re-wraps soft-wrapped lines, the cursor following its character (VTE and
    # kitty). Contour's text reflow mode re-wraps them on any model, the cursor keeping its row.
    reflows: bool = False
    # Page memory as (lines per page, pages) pairs; a page size not listed has one page (DECSLPP).
    page_memory: tuple[tuple[int, int], ...] = ()
    # DECSWBV and DECSMBV; None: the host cannot set the bells' volume, and they ring high.
    bell_volumes: BellVolumes | None = None
    # None: the terminal draws its own attributes, rather than VGA text's colours and blink.
    vga_attributes: VgaAttributes | None = None
    # Bright colours for intensity: xterm's boldColors, bold text in 8-15 for the eight of SGR 30-37;
    # urxvt's intensityStyles, bold text's foreground and blinking text's background in 8-15 for 0-7.
    bold_colors: Literal["xterm", "urxvt"] | None = None
    # The keyboard's programmable LEDs, which DECLL lights: the VT100's L1-L4, the VT102's L1.
    programmable_leds: int = 0
    # The pixels in a cell that images are laid out on when the chrome has not said: the VT340's,
    # 800 x 480 for 80 x 24, which it always draws sixel in.
    cell_px: tuple[int, int] = (10, 20)
    sixel: SixelGraphics | None = None  # None: no sixel graphics
    kitty_graphics: KittyGraphics | None = None  # None: no kitty graphics
    iterm2_images: Iterm2Images | None = None  # None: no iTerm2 inline images
    soft_fonts: SoftFonts | None = None  # None: no soft character sets (DECDLD)
    # Its colours are the user's settings (xterm's resources, a theme), not the hardware's, so a
    # chrome's venue sets them (TerminalCaps.colours): drawn through the board, they look like the venue.
    colours_from_venue: bool = False

    @property
    def term(self) -> str:
        """The TERM value a child process is given."""
        return self.terminfo or self.name

    @property
    def environment(self) -> dict[str, str]:
        """The variables a child process is given to say what it runs on."""
        return {"TERM": self.term} | ({"COLORTERM": "truecolor"} if self.color_depth == "truecolor" else {})

    @property
    def settable_modes(self) -> frozenset[ModeSpec]:
        """The modes the host may set and reset: the model's own plus its options'."""
        return self.modes.settable.union(*(option.modes for option in self.options))

    @property
    def provides(self) -> frozenset[str]:
        """Non-mode capabilities: the model's own plus its installed options'."""
        if not self.options:
            return self.control_capabilities
        return self.control_capabilities.union(*(option.provides for option in self.options))

    def pages_for(self, lines: int) -> int:
        """How many pages of this height page memory holds."""
        return dict(self.page_memory).get(lines, 1)

    @property
    def printer_capabilities(self) -> PrinterCapabilities:
        """The printer repertoire of the installed port, if one is fitted."""
        for option in self.options:
            if option.printer is not None:
                return option.printer
        return NO_PRINTER
