"""The linux console, as drivers/tty/vt/vt.c has it: a VT102 in VGA text."""

from __future__ import annotations

from ..colour.palette import VGA_PALETTE
from ..devices.modes import (
    DECARM,
    DECAWM,
    DECCKM,
    DECCOLM,
    DECOM,
    DECSCNM,
    DECTCEM,
    IRM,
    LINUX_ALT_SCREEN,
    LINUX_CRM,
    LNM,
    XTERM_ALT_ESCAPE,
    XTERM_BRACKETED_PASTE,
    XTERM_META_ESCAPE,
    XTERM_MOUSE_NORMAL,
    XTERM_MOUSE_X10,
)
from ..keyboard.keymap import LINUX_KEYMAP
from ..options import ECMA_CURSOR, ECMA_RELATIVE, EDITING, LINUX_CHARSETS, LINUX_CONTROLS, LINUX_PALETTE, LINUX_SETTERM
from .base import Model, Repertoire, VgaAttributes

LINUX_MODES = frozenset({
    LINUX_CRM, IRM, LNM, DECCKM, DECCOLM, DECSCNM, DECOM, DECAWM, DECARM, XTERM_MOUSE_X10, DECTCEM,
    XTERM_MOUSE_NORMAL, LINUX_ALT_SCREEN, XTERM_BRACKETED_PASTE,
})  # fmt: skip

LINUX = Model(
    name="linux",
    da1_response="\033[?6c",  # the linux console identifies as a VT102
    moves_stop_at_margins=False,
    da2_response=None,
    da3_response=None,
    color_depth="16",  # vt.c brings 256 colours and RGB down to the 8 hues and the intensity bit
    palette=VGA_PALETTE,
    keymap=LINUX_KEYMAP,
    control_capabilities=EDITING
    | {ECMA_CURSOR, ECMA_RELATIVE, LINUX_SETTERM, LINUX_CONTROLS, LINUX_CHARSETS, LINUX_PALETTE},
    saves_cursor_modes=False,
    vga_attributes=VgaAttributes(),
    modes=Repertoire(
        LINUX_MODES, power_on=frozenset({XTERM_META_ESCAPE, XTERM_ALT_ESCAPE})
    ),  # keyboard.c KBD_DEFMODE sets VC_META: Alt sends ESC
)
