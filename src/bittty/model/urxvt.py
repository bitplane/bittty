"""rxvt-unicode (urxvt) 9.31."""

from __future__ import annotations

from ..devices.modes import (
    DECANM,
    DECAWM,
    DECBKM,
    DECCKM,
    DECNKM,
    DECOM,
    DECSCNM,
    DECTCEM,
    IRM,
    RXVT_MOUSE_SGR,
    RXVT_MOUSE_URXVT,
    RXVT_MOUSE_UTF8,
    URXVT_LNM,
    XTERM_ALLOW_COLUMN,
    XTERM_ALT_SCREEN_47,
    XTERM_ALT_SCREEN_1047,
    XTERM_ALT_SCREEN_1049,
    XTERM_BRACKETED_PASTE,
    XTERM_CURSOR_BLINK,
    XTERM_DECCOLM,
    XTERM_FOCUS,
    XTERM_MOUSE_ANY,
    XTERM_MOUSE_BUTTON,
    XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_X10,
    XTERM_SAVE_CURSOR_1048,
)
from ..keyboard.keymap import URXVT_KEYMAP
from ..options import (
    DEC_CURSOR_STYLE,
    DEC_G2_G3,
    DEC_MODE_REPORTS,
    DEC_SOFT_RESET,
    ECMA_BACKWARD,
    ECMA_CURSOR,
    ECMA_RELATIVE,
    ECMA_SCROLL,
    ECMA_TAB_CONTROL,
    ECMA_TABS,
    EDITING,
    URXVT_CONTROLS,
    XTERM_COLOUR_TABLE,
    XTERM_FONT,
    XTERM_SAVE_MODES,
    XTERM_TITLES,
)
from ..text.charsets import RXVT_SPECIAL_GRAPHICS
from .base import Model, Repertoire

URXVT_MODES = frozenset({
    IRM, URXVT_LNM, DECCKM, DECANM, XTERM_DECCOLM, DECSCNM, DECOM, DECAWM, XTERM_MOUSE_X10, XTERM_CURSOR_BLINK, DECTCEM,
    XTERM_ALLOW_COLUMN, XTERM_ALT_SCREEN_47, DECNKM, DECBKM, XTERM_MOUSE_NORMAL, XTERM_MOUSE_BUTTON, XTERM_MOUSE_ANY,
    XTERM_FOCUS, RXVT_MOUSE_UTF8, RXVT_MOUSE_SGR, RXVT_MOUSE_URXVT, XTERM_ALT_SCREEN_1047, XTERM_SAVE_CURSOR_1048,
    XTERM_ALT_SCREEN_1049, XTERM_BRACKETED_PASTE,
})  # fmt: skip

# rxvt-unicode — keymap and colours from terminfo (rxvt-unicode-256color). DA1 is VT100+AVO;
# DA2 type 85 = 'U' (S/T/U pattern). Version field unverified.
URXVT = Model(
    name="rxvt-unicode",
    colour_specs="urxvt",
    terminfo="rxvt-unicode-256color",
    da1_response="\033[?1;2c",
    da2_response="\033[>85;95;0c",  # 'U', and 95 for 9.5: 9.31 still says so
    da3_response=None,
    modes=Repertoire(URXVT_MODES),
    own_charsets={"0": RXVT_SPECIAL_GRAPHICS},
    control_capabilities=EDITING
    | {URXVT_CONTROLS, ECMA_CURSOR, ECMA_RELATIVE, ECMA_BACKWARD, ECMA_TABS, ECMA_TAB_CONTROL, ECMA_SCROLL}
    | {DEC_G2_G3, DEC_SOFT_RESET, DEC_CURSOR_STYLE, DEC_MODE_REPORTS, XTERM_SAVE_MODES, XTERM_TITLES}
    | {XTERM_COLOUR_TABLE, XTERM_FONT},
    ignores=frozenset({"DECRQM_ANSI", "OSC_RESET_PALETTE", "OSC_RESET_DYNAMIC_COLOR"}),
    window_ops=frozenset({*range(1, 9), 11, 13, 14, 18, 19, 20, 21, 24}),
    dynamic_colours=frozenset({10, 11, 12, 13, 14, 17, 19}),
    reports_titles=False,  # unless insecure
    strings="urxvt",
    c1_controls=False,  # built without --enable-8bitctrls
    saves_cursor_modes=False,
    bold_colors="urxvt",
    answerback="\033[?1;2c",  # VT100_ANS
    soft_reset_modes={
        7: True,
        25: True,
        **dict.fromkeys((1, 3, 4, 5, 6, 9, 66, 1000, 1001, 1005, 1006, 1015, 1049), False),
    },  # fmt: skip
    color_depth="256",
    keymap=URXVT_KEYMAP,
    colours_from_venue=True,
)
