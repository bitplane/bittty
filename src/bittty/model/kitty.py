"""kitty 0.40."""

from __future__ import annotations

from ..devices.modes import (
    CONTOUR_PALETTE_UPDATES,
    DECAWM,
    DECCKM,
    DECOM,
    DECSCNM,
    DECTCEM,
    GRAPHEME_CLUSTERING,
    IRM,
    KITTY_DECCOLM,
    LNM,
    SYNC_OUTPUT,
    URXVT_MOUSE,
    XTERM_ALT_ESCAPE,
    XTERM_ALT_SCREEN_47,
    XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049,
    XTERM_BRACKETED_PASTE,
    XTERM_CURSOR_BLINK,
    XTERM_FOCUS,
    XTERM_META_ESCAPE,
    XTERM_MOUSE_ANY,
    XTERM_MOUSE_BUTTON,
    XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_SGR,
    XTERM_MOUSE_UTF8,
    XTERM_SAVE_CURSOR_1048,
)
from ..keyboard.keymap import XTERM_KEYMAP
from ..options import (
    CONEMU_PROGRESS,
    DEC_CURSOR_STYLE,
    DEC_MODE_REPORTS,
    DEC_RECTANGLE_ATTRIBUTES,
    DEC_SELECTIVE_ERASE,
    DEC_SETTING_REPORTS,
    ECMA_CURSOR,
    ECMA_RELATIVE,
    ECMA_REPEAT,
    ECMA_SCROLL,
    ECMA_TABS,
    EDITING,
    HYPERLINKS,
    KITTY_COLOURS,
    KITTY_KEYBOARD,
    KITTY_NOTIFICATIONS,
    KITTY_POINTER_SHAPES,
    KITTY_SCROLLBACK,
    KITTY_TERMINFO,
    KITTY_TEXT_SIZING,
    NOTIFICATIONS,
    SEMANTIC_PROMPTS,
    SHELL_CWD,
    SYNC_UPDATE_DCS,
    XTERM_CLIPBOARD,
    XTERM_COLOUR_STACK,
    XTERM_COLOUR_TABLE,
    XTERM_POINTER_SHAPE,
    XTERM_SAVE_MODES,
    XTERM_TITLES,
)
from .base import KittyGraphics, Model, Repertoire

KITTY_MODES = frozenset({
    IRM, LNM, DECCKM, KITTY_DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_CURSOR_BLINK, DECTCEM, XTERM_ALT_SCREEN_47,
    XTERM_MOUSE_NORMAL, XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_FOCUS, XTERM_MOUSE_UTF8, XTERM_MOUSE_SGR,
    URXVT_MOUSE, XTERM_ALT_SCREEN_1047, XTERM_SAVE_CURSOR_1048, XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE,
    SYNC_OUTPUT, CONTOUR_PALETTE_UPDATES,
})  # fmt: skip

# kitty — live-verified (TERM=xterm-kitty). DA2 firmware field 4000 is the kitty version
# (0.40). DA1 as captured. Truecolour; xterm-family base keymap, plus the Kitty keyboard
# protocol handled by the keyboard device.
KITTY = Model(
    name="kitty",
    colour_specs="kitty",
    moves_stop_at_margins=False,
    terminfo="xterm-kitty",
    da1_response="\033[?62;52;c",
    da2_response="\033[>1;4000;45c",
    da3_response=None,
    color_depth="truecolor",
    keymap=XTERM_KEYMAP,
    control_capabilities=EDITING
    | {KITTY_KEYBOARD, KITTY_POINTER_SHAPES, KITTY_NOTIFICATIONS, KITTY_TEXT_SIZING}
    | {KITTY_COLOURS, KITTY_SCROLLBACK, SYNC_UPDATE_DCS, KITTY_TERMINFO}
    | {ECMA_CURSOR, ECMA_RELATIVE, ECMA_TABS, ECMA_SCROLL, ECMA_REPEAT, DEC_CURSOR_STYLE, DEC_SELECTIVE_ERASE}
    | {DEC_RECTANGLE_ATTRIBUTES, DEC_MODE_REPORTS, DEC_SETTING_REPORTS, XTERM_SAVE_MODES, XTERM_COLOUR_STACK}
    | {XTERM_TITLES, XTERM_COLOUR_TABLE, XTERM_POINTER_SHAPE, XTERM_CLIPBOARD, SHELL_CWD, HYPERLINKS}
    | {NOTIFICATIONS, CONEMU_PROGRESS, SEMANTIC_PROMPTS},
    # No ESC Z, icon title or DECRARA (vt-parser.c, 0.40).
    ignores=frozenset({"DECID", "SET_ICON_TITLE", "DECRARA"}),
    version="kitty(0.40.0)",
    window_ops=frozenset({14, 16, 18, 22, 23}),
    dynamic_colours=frozenset({10, 11, 12, 17, 19}),
    reflows=True,
    modes=Repertoire(
        KITTY_MODES, power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE, GRAPHEME_CLUSTERING})
    ),  # legacy text keys: Alt sends ESC; combining characters always join, though 2027 is unknown
    kitty_graphics=KittyGraphics(),
    colours_from_venue=True,
    osc_answer_ends_as_asked=False,
)
