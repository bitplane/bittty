"""The multiplexers: GNU screen, and tmux after it."""

from __future__ import annotations

from ..devices.modes import (
    CONTOUR_PALETTE_UPDATES,
    CURSOR_VERY_VISIBLE,
    DECAWM,
    DECCKM,
    DECCOLM,
    DECOM,
    DECSCNM,
    DECTCEM,
    IRM,
    LNM,
    SYNC_OUTPUT,
    TMUX_DECCOLM,
    XTERM_ALT_ESCAPE,
    XTERM_ALT_SCREEN_47,
    XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049,
    XTERM_BRACKETED_PASTE,
    XTERM_CURSOR_BLINK,
    XTERM_FOCUS,
    XTERM_META_ESCAPE,
    XTERM_MORE_FIX,
    XTERM_MOUSE_ANY,
    XTERM_MOUSE_BUTTON,
    XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_SGR,
    XTERM_MOUSE_UTF8,
    XTERM_MOUSE_X10,
    XTERM_SAVE_CURSOR_1048,
)
from ..keyboard.keymap import SCREEN_KEYMAP, TMUX_KEYMAP
from ..options import (
    DEC_CURSOR_STYLE,
    DEC_G2_G3,
    DEC_GR_SHIFTS,
    DEC_MODE_REPORTS,
    DEC_SETTING_REPORTS,
    DEC_SINGLE_SHIFTS,
    ECMA_CURSOR,
    ECMA_REPEAT,
    ECMA_SCROLL,
    ECMA_TABS,
    EDITING,
    HYPERLINKS,
    SCREEN_CONTROLS,
    SCREEN_TITLE,
    SD_CARET,
    SEMANTIC_PROMPTS,
    SHELL_CWD,
    TMUX_CONTROLS,
    VT100_LINE_REPORT,
    XTERM_COLOUR_TABLE,
    XTERM_TITLES,
)
from .base import Model, Repertoire

# The alternate screens (47, 1047, 1049) only with "altscreen on", which is off by default.
SCREEN_MODES = frozenset({
    IRM, LNM, DECCKM, DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_MOUSE_X10, DECTCEM, XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_MOUSE_SGR, XTERM_SAVE_CURSOR_1048, XTERM_BRACKETED_PASTE,
    CURSOR_VERY_VISIBLE,
})  # fmt: skip

TMUX_MODES = frozenset({
    IRM, DECCKM, TMUX_DECCOLM, DECOM, DECAWM, XTERM_CURSOR_BLINK, DECTCEM, XTERM_ALT_SCREEN_47, XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY, XTERM_FOCUS, XTERM_MOUSE_UTF8, XTERM_MOUSE_SGR, XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE, SYNC_OUTPUT, CONTOUR_PALETTE_UPDATES, CURSOR_VERY_VISIBLE,
})  # fmt: skip

# GNU screen — a VT100+AVO emulator; keymap and colours from terminfo (screen-256color).
# DA1 is the standard VT100-with-AVO reply; DA2 type 83 = 'S' (the screen/tmux/urxvt S/T/U
# pattern, with tmux=84 confirmed against a live session). Version field unverified.
SCREEN = Model(
    name="screen",
    strings="screen",
    da1_response="\033[?1;2c",
    da2_response="\033[>83;0;0c",
    da3_response=None,
    # A tab at the margin goes to the next line first (ansi.c, ForwardTab), as xterm's mode 41 does.
    modes=Repertoire(SCREEN_MODES, power_on=frozenset({XTERM_MORE_FIX})),
    ignores=frozenset({"C0_FF"}),  # Special() has no case for it
    color_depth="256",
    keymap=SCREEN_KEYMAP,
    control_capabilities=EDITING
    | {SCREEN_TITLE, SCREEN_CONTROLS, SD_CARET, VT100_LINE_REPORT, ECMA_CURSOR, ECMA_TABS, ECMA_SCROLL}
    | {DEC_SINGLE_SHIFTS, DEC_G2_G3, DEC_GR_SHIFTS, XTERM_TITLES},
    window_ops=frozenset({7, 8, 11, 21}),
    colours_from_venue=True,
)

# tmux as built by default (input.c): DA1 ?1;2c, a VT100 with AVO. One configured with images
# (--enable-sixel, as Debian builds it) adds 4 and decodes sixel itself; this model has no sixel.
# DA2 type 84 = 'T'. Shares screen's keymap.
TMUX = Model(
    name="tmux",
    colour_specs="tmux",
    strings="tmux",
    da1_response="\033[?1;2c",
    da2_response="\033[>84;0;0c",
    da3_response=None,
    color_depth="256",
    keymap=TMUX_KEYMAP,
    control_capabilities=EDITING
    | {TMUX_CONTROLS, ECMA_CURSOR, ECMA_TABS, ECMA_SCROLL, ECMA_REPEAT, DEC_CURSOR_STYLE}
    | {DEC_MODE_REPORTS, DEC_SETTING_REPORTS, XTERM_TITLES, XTERM_COLOUR_TABLE, SHELL_CWD, HYPERLINKS}
    | {SEMANTIC_PROMPTS},
    # 3.6a has no CHT, ESC Z, icon title or ANSI DECRQM; allow-rename is off, so ESC k names nothing.
    ignores=frozenset({"CHT", "DECID", "SET_ICON_TITLE", "DECRQM_ANSI"}),
    version="tmux 3.6a",
    window_ops=frozenset({14, 15, 16, 18, 19, 22, 23}),
    dynamic_colours=frozenset({10, 11, 12}),
    modes=Repertoire(
        TMUX_MODES, power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE})
    ),  # Alt/Meta is always an ESC prefix
    colours_from_venue=True,
)
