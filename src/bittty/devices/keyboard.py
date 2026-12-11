"""Keyboard input encoder for terminal key events."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

from .. import constants
from ..charsets import KEYBOARD_LANGUAGES, KEYBOARD_NATIONAL_SETS, get_charset
from ..keyboard.buffer import KeyboardBuffer
from ..keyboard.keymap import (
    DECFNK_KEYS,
    KEYPAD_POSITIONS,
    PC_KEYPAD,
    PC_KEYPAD_VT_KEYS,
    PC_STYLE_EDITING,
    PC_STYLE_KEYPAD_EDITING,
    PC_VT_STYLE_FUNCTION_KEYS,
    PF_KEYS,
    KeyMap,
    apply_modifier,
    vt52_keymap,
    vt100_mode_keymap,
)
from ..keyboard.keys import (
    COMMAND_MODIFIERS,
    LEGACY_MODIFIERS,
    KeyEvent,
    KeyModifiers,
    valid_text,
    xterm_modifier,
)
from ..keyboard.kitty import ALIASES, KEYPAD_LEGACY, KittyFlags, KittyStack, encode_key
from ..keyboard.styles import STYLE_KEYMAPS, KeyboardStyle
from ..keyboard.keystations import (
    ISO_POSITIONS,
    MODIFIER_FUNCTIONS,
    MODIFIER_KEYS,
    PC_STATIONS,
    SHIFTED,
    UNSHIFTED,
    VT_STATIONS,
    is_graphic,
    modifier_number,
    modifiers_of,
)
from ..keyboard.udk import (
    LOCAL,
    LOCAL_FUNCTIONS,
    SEQUENCE,
    UDK_KEYS,
    Definition,
    GraphicDefinition,
    UserKeys,
)
from ..keyboard.xterm import (
    CTRL_FKEYS,
    EDITING_KEYPAD,
    EXTENDED_KEYS,
    FORMAT_KEYS_INITIAL,
    MODIFY_FUNCTION_KEYS,
    MODIFY_KEYS_INITIAL,
    MODIFY_OTHER_KEYS,
    KeyResources,
    extended_key,
)
from ..operations import param
from ..options import (
    DEC_KEY_MEMORY,
    DEC_KEY_POSITION,
    DEC_KEY_PROGRAMMING,
    DEC_KEYBOARD_DIALECT,
    DEC_KEYBOARD_LEDS,
    DEC_LOCAL_FUNCTION_KEYS,
    DEC_LOCK_KEY_STYLE,
    DEC_USER_KEYS,
    KITTY_KEYBOARD,
    XTERM_MODIFY_KEYS,
    XTERM_PASTE,
)
from ..present import ProgrammableLedsChanged, ScreenChanged
from .modes import tell_keyboard_indicators, tell_keyboard_lock

if TYPE_CHECKING:
    from ..operations import Operation
    from .board import Board
from .base import Device

M = KeyModifiers

# Raw input: DECCKM rewrites CSI A-D to SS3 A-D.
_NORMAL_CURSOR_KEY = re.compile(r"\x1b\[([ABCD])")

# Xlib's Control translation (XLookupString) beyond '@'-'~': the digit and punctuation aliases.
_X_CONTROL_ALIASES = {
    " ": "\0",
    "2": "\0",
    "3": "\x1b",
    "4": "\x1c",
    "5": "\x1d",
    "6": "\x1e",
    "7": "\x1f",
    "8": "\x7f",
    "/": "\x1f",
}


# The keypad keys the legacy encodings know, by the keymaps' names; X11's KP_Tab and KP_Space too.
_KEYPAD_KEYS = KEYPAD_LEGACY | {"kp_tab": "Tab", "kp_space": "Space"}

# xterm's disallowedPasteControls (BS, DEL, ENQ, EOT, ESC and NUL), which it pastes as spaces.
_DISALLOWED_PASTE = str.maketrans(dict.fromkeys("\b\x7f\x05\x04\x1b\x00", " "))


def _unsigned(number: int | None) -> int:
    """A reply's parameter as xterm sends it: its DEFAULT, -1, in 16 unsigned bits."""
    return 0xFFFF if number is None else number & 0xFFFF


def _x_control(char: str) -> str:
    """What Ctrl makes of a character in X: '@'-'~' become C0, a few aliases too, the rest are unchanged."""
    code = ord(char)
    return chr(code & 0x1F) if 0x40 <= code <= 0x7E else _X_CONTROL_ALIASES.get(char, char)


def _beyond_ascii(parts: tuple[str | bytes, ...]) -> bool:
    return any(isinstance(part, str) and not part.isascii() for part in parts)


def _definition(function: str, sequence: str | None, direction: str | None) -> Definition | None:
    """DECPFK's and DECPAK's Function/UDS/Direction, or None if they are not one of Table 8-5's
    local functions, or a sequence of 255 bytes at most with a direction from 0 to 2."""
    function, direction = int(function), int(direction or 0)
    sequence = bytes.fromhex(sequence or "")
    if function not in LOCAL_FUNCTIONS or direction > 2 or len(sequence) > 255:
        return None
    return Definition(function, sequence if function == SEQUENCE else b"", direction)


def _is_control(char: str) -> bool:
    code = ord(char)
    return code < 0x20 or 0x7F <= code <= 0x9F


_LOCKS = KeyModifiers.CAPS_LOCK | KeyModifiers.NUM_LOCK
# PC style's keypad arrows (table 8-4), which are the arrows of whichever mode the terminal is in.
_PC_ARROWS = {"\x1b[A": "up", "\x1b[B": "down", "\x1b[C": "right", "\x1b[D": "left"}


class KeyboardDevice(Device):
    """Encodes keyboard input into terminal control sequences."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self._kept: list[str | bytes] | None = None  # what keys send, kept rather than sent (sends())
        spec = board.model.keyboard_buffer
        self.buffer = KeyboardBuffer(spec) if spec is not None else None  # keys kept while XOFF stops the line
        self._typing: KeyEvent | None = None  # the key being encoded, for a buffer that keeps keystrokes
        self._typing_kept = False  # the key being encoded is kept whole: the rest it sends is part of it
        self.user_keys = UserKeys(board.model.udk_capacity)  # DECUDK
        self.style = KeyboardStyle.DEFAULT
        self.saved_style = KeyboardStyle.DEFAULT
        self.delete_mode: bool | None = None  # mode 1037, once set; else the keymap's default
        self.saved_delete_mode: bool | None = None
        # A terminal without xterm's modifier resources still negotiates modifyOtherKeys.
        settable = range(8) if XTERM_MODIFY_KEYS in board.model.provides else (MODIFY_OTHER_KEYS,)
        self.modify_keys = KeyResources(MODIFY_KEYS_INITIAL, settable)  # XTMODKEYS
        self.format_keys = KeyResources(FORMAT_KEYS_INITIAL, settable)  # XTFMTKEYS
        self.paste_bracketed = False
        # Built directly: the blitter these key off does not exist yet.
        self._kitty = {False: KittyStack(), True: KittyStack()}
        # DECLL-loaded host indications. One set, not per-screen: LEDs are physical.
        self.led_num = False
        self.led_caps = False
        self.led_scroll = False
        self.leds_fitted = DEC_KEYBOARD_LEDS in board.model.provides
        self.programmable_leds = (False,) * board.model.programmable_leds  # the VT100's L1-L4
        # The keyboard: its language (North American) and whether its layout is enhanced PC.
        self.language = 1
        self.pc_layout = False
        # Set-Up's style for an enhanced PC keyboard with styles (VT510 RM 8.2): PC style, the factory
        # default, or VT style.
        self.pc_style = board.model.keymap.pc_local_keys is not None
        # Its Caps Lock key, when the chrome reports it pressed and released: whether it is held, whether
        # a key extended it while held, and whether the chrome has reported it at all; and its Num Lock key's.
        self._caps_held = self._extended = self._caps_key = self._num_key = False
        self._national_keys: dict[int, str] = {}  # what national mode sends for a character
        self.handlers = {
            "XTMODKEYS": lambda op: self.modify_keys.set(op.args[0]),
            "XTDISABLEMODKEYS": lambda op: self.modify_keys.disable(param(op.args[0], 0)),
        }
        if XTERM_MODIFY_KEYS in board.model.provides:
            self.handlers["XTQMODKEYS"] = lambda op: self._report_resources(self.modify_keys, op.args[0], "m")
            self.handlers["XTFMTKEYS"] = lambda op: self.format_keys.set(op.args[0])
            self.handlers["XTQFMTKEYS"] = lambda op: self._report_resources(self.format_keys, op.args[0], "f")
        if self.programmable_leds:
            self.handlers["DECLL"] = self.load_programmable_leds
        if DEC_USER_KEYS in board.model.provides:
            self.handlers["DECUDK"] = self.load_user_keys
            self.handlers["DSR_USER_KEYS"] = self.report_user_keys
        if self.leds_fitted:
            self.handlers["DECLL"] = self.load_leds
        if board.model.keyboard_types is not None:
            self.handlers["DSR_KEYBOARD"] = self.report_keyboard
        if DEC_KEY_MEMORY in board.model.provides:
            self.handlers["DECPKA"] = lambda op: self.user_keys.program(op.args[0])
            self.handlers["DECRQPKFM"] = self.report_key_memory
        if DEC_KEYBOARD_DIALECT in board.model.provides:
            self.handlers["DECKBD"] = self.select_keyboard
        if DEC_LOCAL_FUNCTION_KEYS in board.model.provides:
            self.handlers["DECLFKC"] = self.control_local_function_keys
        self.local_function_keys = dict(board.model.keymap.declfkc)  # DECLFKC's, for F1-F4
        self.lock_style: int | None = None  # DECSLCK's: 1 Caps Lock, 2 Shift Lock, 3 Reverse Lock
        self._chrome_locks = M.NONE  # the chrome's Caps Lock and Num Lock, as its last key said
        if DEC_LOCK_KEY_STYLE in board.model.provides:
            self.handlers["DECSLCK"] = self.set_lock_style
            self.lock_style = 1
        if DEC_KEY_POSITION in board.model.provides:
            self.handlers["DECSMKR"] = self.select_modifier_keys
        self.modifier_functions = dict(MODIFIER_FUNCTIONS)  # DECSMKR's, for each modifier key
        self._held: set[str] = set()  # the modifier keys down, as their own key events said, whatever they do
        self._reported_state: int | None = None  # the modifier state the host last heard (DECEKBD)
        self._last_position: str | None = None  # the open report's last keystroke, for a repeat
        if DEC_KEY_PROGRAMMING in board.model.provides:
            self.handlers["DECPFK"] = self.program_function_keys
            self.handlers["DECPAK"] = self.program_alphanumeric_keys
            self.handlers["DECCKD"] = self.copy_key_defaults
            self.handlers["DECRQKD"] = self.report_key_definition
            self.handlers["DECRQKT"] = self.report_key_type
        if KITTY_KEYBOARD in board.model.provides:
            # A terminal that does not speak the protocol does not answer its
            # negotiation at all — real xterm never replies to CSI ? u.
            self.handlers.update(
                {
                    "KITTY_PUSH": lambda op: self.kitty.push(op.args[0]),
                    "KITTY_POP": lambda op: self.kitty.pop(op.args[0]),
                    "KITTY_SET": lambda op: self.kitty.set(*op.args),
                    "KITTY_QUERY": self.kitty_query,
                }
            )

    @property
    def kitty(self) -> KittyStack:
        """The active screen's Kitty flags and stack."""
        return self._kitty[self.board.blitter.in_alt_screen]

    @property
    def kitty_flags(self) -> int:
        """The active screen's Kitty progressive-enhancement flags."""
        return self.kitty.flags

    def report_key_memory(self, operation: Operation) -> None:
        """DECRQPKFM — DECPKFMR: the programmable keys' memory, total and free, in bytes."""
        keys = self.user_keys
        self.board.reply(f"\x1b[{keys.capacity};{keys.free}+y")

    # --- programmed keys: DECUDK, and the VT510's DECPFK, DECPAK and DECCKD --- #

    @property
    def stations(self) -> dict[int, str]:
        """The keystation numbers of the keyboard's layout, the VT or the enhanced PC (DECKBD)."""
        return PC_STATIONS if self.pc_layout else VT_STATIONS

    def load_user_keys(self, operation: Operation) -> None:
        """DECUDK. The VT220's defines shifted F6-F20. The VT510's defines F1-F20, unshifted (Ps3 1)
        or shifted (0, 2 or none), and with Alt (3, 4) on the PC layout only, each with a direction."""
        clear, lock, entries, modifier = operation.args
        vt510 = DEC_KEY_PROGRAMMING in self.board.model.provides
        if vt510:
            modifier = {None: 2, 0: 2, 1: 1, 2: 2, 3: 3, 4: 4}.get(modifier)
            if modifier is None or (modifier > 2 and not self.pc_layout):
                return
        elif modifier is not None:
            return
        definitions = []
        for code, sequence, direction in entries:
            key = UDK_KEYS.get(code)
            if key is None or direction not in (None, 0, 1, 2):
                continue
            if not vt510 and (direction is not None or int(key[1:]) < 6):
                continue
            definitions.append((key, modifier or 2, Definition(SEQUENCE, sequence, direction or 0)))
        self.user_keys.load(clear, lock, definitions)

    def program_function_keys(self, operation: Operation) -> None:
        """DECPFK — Key/Modifier/Function/UDS/Direction;... A malformed entry is left out."""
        if self.user_keys.locked:
            return
        for entry in operation.args[0].split(";"):
            match = re.fullmatch(r"([0-9]+)/([0-9]*)/([0-9]+)(?:/((?:[0-9A-Fa-f]{2})*)(?:/([0-9]*))?)?", entry)
            if match is None:
                continue
            station, modifier, *action = match.groups()
            key = self.stations.get(int(station))
            definition = _definition(*action)
            modifier = int(modifier or 0) or 1
            if key is not None and not is_graphic(key) and definition is not None and modifier <= 8:
                self.user_keys.define(key, modifier, definition)

    def program_alphanumeric_keys(self, operation: Operation) -> None:
        """DECPAK — Key/the seven states' codes/Alt's Function/UDS/Direction;..."""
        if self.user_keys.locked:
            return
        for entry in operation.args[0].split(";"):
            match = re.fullmatch(
                r"([0-9]+)/((?:-?[0-9A-Fa-f]{2}|\.)*)(?:/([0-9]*)(?:/((?:[0-9A-Fa-f]{2})*)(?:/([0-9]*))?)?)?", entry
            )
            if match is None:
                continue
            station, codes, function, sequence, direction = match.groups()
            key = self.stations.get(int(station))
            codes = [code.upper() for code in re.findall(r"-?[0-9A-Fa-f]{2}|\.", codes)]
            alt = _definition(function, sequence, direction) if function else None
            if key is None or not is_graphic(key) or len(codes) > 7 or (function and alt is None):
                continue
            self.user_keys.define_graphic(key, GraphicDefinition((*codes, *"." * (7 - len(codes))), alt))

    def copy_key_defaults(self, operation: Operation) -> None:
        """DECCKD — Source/Destination;... : the destination does what the source does by default."""
        if self.user_keys.locked:
            return
        for entry in operation.args[0].split(";"):
            match = re.fullmatch(r"([0-9]+)/([0-9]+)", entry)
            if match is not None:
                source, destination = (self.stations.get(int(station)) for station in match.groups())
                if source is not None and destination is not None:
                    self.user_keys.copy_default(source, destination)

    def report_key_type(self, operation: Operation) -> None:
        """DECRQKT — DECRPKT: the key's keystation number, and 0 if it is alphanumeric, 1 a function key."""
        station = operation.args[0]
        key = self.stations.get(station)
        if key is not None:
            self.board.reply(f"\x1b[{station};{0 if is_graphic(key) else 1},v")

    def report_key_definition(self, operation: Operation) -> None:
        """DECRQKD — DECRPAK for an alphanumeric key, in all its states; DECRPFK for a function key
        with a modifier: its function, skipped while it sends its default, and what it sends."""
        station, modifier = operation.args
        key = self.stations.get(station)
        if key is None:
            return
        if is_graphic(key):
            self.board.reply(f'\x1bP"~{station}/{self._graphic_report(key)}\x1b\\')
            return
        modifier = modifier or 1
        if modifier > 8:
            return
        definition = self.user_keys.definitions.get((key, modifier))
        if definition is None:
            sent = self.sends(KeyEvent(key, modifiers_of(modifier))).hex().upper()
            definition_text = f"/{sent}/0"
        else:
            definition_text = f"{definition.function}/{definition.sequence.hex().upper()}/{definition.direction}"
        self.board.reply(f'\x1bP"}}{station}/{modifier}/{definition_text}\x1b\\')

    def _graphic_report(self, key: str) -> str:
        """DECRPAK's string after the key: the seven states' codes, then Alt's definition if it has one."""
        programmed = self.user_keys.graphic.get(key)
        codes = list(programmed.codes) if programmed else ["."] * 7
        shifted = SHIFTED.get(key, key.upper())
        for state, event in (
            (0, KeyEvent(key, text=key)),
            (1, KeyEvent(key, M.SHIFT, text=shifted)),
            (6, KeyEvent(key, M.CTRL)),
        ):
            if codes[state] == ".":
                sent = self.sends(event)
                codes[state] = sent.hex().upper() if len(sent) == 1 else "."
        alt = programmed.alt if programmed else None
        tail = f"/{alt.function}/{alt.sequence.hex().upper()}/{alt.direction}" if alt else ""
        return "".join(codes) + tail

    def _programmed(self, event: KeyEvent) -> bool:
        """Do what the host programmed the key to, if it did; False leaves the key to its default."""
        keys = self.user_keys
        if not (keys.definitions or keys.graphic or keys.copies):
            return False
        key = ALIASES.get(event.key, event.key)
        mods = event.modifiers & (M.SHIFT | M.ALT | M.CTRL)
        definition = keys.definitions.get((key, modifier_number(mods)))
        graphic = keys.graphic.get(key)
        source = keys.copies.get(key)
        if definition is None and graphic is None and source is None:
            return False
        if event.event_type == "release":
            return True
        if definition is not None:
            self._perform(definition)
        elif graphic is not None:
            return self._send_graphic(graphic, mods)
        else:  # DECCKD: the source key's default
            text = (SHIFTED.get(source, source.upper()) if mods & M.SHIFT else source) if is_graphic(source) else None
            self._encode_key(KeyEvent(source, event.modifiers, event.event_type, text=text))
        return True

    def _send_graphic(self, graphic: GraphicDefinition, mods: KeyModifiers) -> bool:
        """DECPAK's code for the state the modifiers select: unshifted, Shift, or Ctrl, which without
        a code of its own is the control of the unshifted one. Alt performs its function. A
        diacritical's key is dead: bittty has no compose to give it to."""
        modifier = modifier_number(mods)
        if modifier == 3:
            if graphic.alt is None:
                return False
            self._perform(graphic.alt)
            return True
        state = {1: 0, 2: 1, 5: 6}.get(modifier)
        if state is None:
            return False
        code = graphic.codes[state]
        control = state == 6 and code == "."
        if control:
            code = graphic.codes[0]
        if code == ".":
            return False
        if not code.startswith("-"):
            char = chr(int(code, 16))
            char = _x_control(char) if control else char
            self.transmit(char, local_text=char, margin_key=char.isprintable())
        return True

    def _perform(self, definition: Definition) -> None:
        """A programmed key's function: its sequence, where its direction says; Hard Reset (7) and
        Send Answerback (10). Table 8-5's other local functions are Set-Up's and the chrome's, which
        bittty does not have. Asked what a key sends (sends()), only a sequence for the host counts."""
        if definition.function == SEQUENCE:
            if definition.direction != LOCAL:
                self.transmit(definition.sequence)
            elif self._kept is None:
                self._echo(definition.sequence.decode("latin-1"))
        else:
            self.perform_local_function(definition.function)

    def perform_local_function(self, function: int) -> None:
        """One of table 8-5's local functions, those bittty has: Hold (1); Print (2) as MC 0 prints,
        by DECPEX; Hard Reset (7); Toggle Autoprint (8); Send Answerback (10); Print Composed Main
        Display (11) as MC ?10 prints; ± VT/IBM Style (53). Set-Up, Break, Disconnect, the pans and the rest belong to
        Set-Up and the line, which bittty does not have. Asked what a key sends, none counts."""
        if self._kept is not None:
            return
        printer = self.board.printer
        if function == 1:
            self.board.console.hold_screen()
        if function in (2, 11) and printer.controller_mode:
            return  # "The Print Screen key does not work in printer controller mode" (VT320 UU)
        if function == 2:
            printer.print_screen(respect_extent=True)
        elif function == 7:
            self.board.reset(hard=True)
        elif function == 8:
            printer.auto_print = not printer.auto_print
        elif function == 10:
            self.board.console.send_answerback()
        elif function == 11:
            printer.print_screen()
        elif function == 53:
            self.pc_style = not self.pc_style

    def control_local_function_keys(self, operation: Operation) -> None:
        """DECLFKC — Pk;Pf pairs: F1-F4 (Pk 1-4, 0 all four) perform their local function (Pf 1),
        send their sequence unshifted only (2), or nothing (3); 0 restores the default. F5 stays
        the operator's. A pair that is not one is skipped."""
        params = operation.args[0]
        for key, function in zip(params[::2], params[1::2], strict=False):
            key, function = key or 0, function or 0
            if key > 4 or function > 3:
                continue
            for name in [f"f{n}" for n in range(1, 5)] if key == 0 else [f"f{key}"]:
                self.local_function_keys[name] = function or self.board.model.keymap.declfkc[name]

    def _dec_function_key(self, name: str, mods: KeyModifiers) -> bool:
        """The VT510's function, editing and cursor keys: DECFNK's CSI n ; m ~ for the modifiers the
        key codes. False leaves an unmodified key to the keymap."""
        code, coded = DECFNK_KEYS[name]
        mods &= coded
        if not mods:
            return False
        self.transmit(self.board.c1(f"\x1b[{code};{modifier_number(mods)}~"))
        return True

    def _local_function(self, name: str, mods: KeyModifiers) -> int | None:
        """The local function a key performs with these modifiers by the keymap, 0 for none at all, as
        DECLFKC has F1-F4: performing theirs (1), sending their sequence but not with Shift or Ctrl
        (2), or disabled (3). In PC style F1-F4 are no local function keys. None: the key sends."""
        if self.pc_keyboard and self.pc_style:
            return self.keymap.pc_local_keys.get((name, modifier_number(mods)))
        setting = self.local_function_keys.get(name, 1)
        if setting is None:
            return None
        if setting == 3:
            return 0
        if setting == 2:
            return 0 if mods & (M.SHIFT | M.CTRL) else None
        return self.keymap.local_keys.get((name, modifier_number(mods)))

    # --- the enhanced PC keyboard's styles --- #

    @property
    def locked(self) -> bool:
        """Whether the keyboard is locked: by KAM, or with the host's XOFF stopping the line, by a full
        keyboard buffer (the VT220's, none at all). Each keeps it locked until it is lifted."""
        board = self.board
        buffer = self.buffer
        return board.modes.keyboard_locked or (buffer is not None and board.host.buffer.stopped and buffer.full)

    def send_kept(self) -> None:
        """XON: the keys the buffer kept go, a keystroke encoded now, by the modes it finds."""
        if self.buffer is None:
            return
        for kept in self.buffer.take():
            if isinstance(kept, KeyEvent):
                self._encode_key(kept, programmed=self.programmable)
            else:
                self.board.host.transmit(*kept)

    @property
    def pc_keyboard(self) -> bool:
        """Whether the keyboard is an enhanced PC one with PC and VT styles (the VT510's)."""
        return self.pc_layout and self.keymap.pc_local_keys is not None

    def _pc_key(self, key: str, mods: KeyModifiers) -> bool:
        """The enhanced PC keyboard's keys that are not the VT keyboard's (VT510 RM ch. 8): a key extended
        by Caps Lock held, Shift-Tab as CBT, the keypad as tables 8-3 and 8-4 have it, and PC style's
        unmodified Home and Delete as table 8-2. In VT style Print Screen, Scroll Lock and Pause are
        F13-F15. False: the key is the VT keyboard's."""
        if self._caps_held and self._extension(key, mods):
            if self._kept is None:
                self._extended = True
            return True
        if key == "tab" and mods & M.SHIFT:
            self.transmit(self.board.c1("\x1b[Z"))
            return True
        legend = PC_KEYPAD.get(key)
        if legend is not None:
            self._pc_keypad(legend, mods)
            return True
        if not self.pc_style:
            function = PC_VT_STYLE_FUNCTION_KEYS.get(key)
            if function is not None:
                self._named_key(function, mods)
            return function is not None
        if key in PC_STYLE_EDITING and not mods & (M.CTRL | M.ALT):
            self._pc_editing(PC_STYLE_EDITING[key])
            return True
        return False

    def _pc_editing(self, sequence: str) -> None:
        """A PC style editing sequence (tables 8-2 and 8-4). In VT100 and VT52 modes the editing keys
        send nothing, as the VT keyboard's do, and the keypad's arrows are the mode's arrows."""
        if self.vt100_mode_keys and sequence.startswith("\x1b["):
            arrow = _PC_ARROWS.get(sequence)
            if arrow is not None:
                self._named_key(arrow, M.NONE)
        elif sequence:
            self.transmit(self.board.c1(sequence))

    def _caps_lock_key(self, event: KeyEvent) -> None:
        """The PC keyboard's Caps Lock key. Held, it extends the keyboard; pressed and released with no
        extension keystroke between, it toggles the terminal's lock (VT510 RM 8.4.2). The terminal goes
        by the key, then, and not by the chrome's lock."""
        if self._kept is not None or event.event_type == "repeat":
            return
        if event.event_type == "press":
            self._caps_held, self._extended = True, False
            return
        if self._caps_held and not self._extended:
            modes = self.board.modes
            modes.set_mode(109, not modes.caps_lock_mode, private=True)
        self._caps_held = False

    def _extension(self, key: str, mods: KeyModifiers) -> bool:
        """A key with Caps Lock held: F1-F10 are F11-F20 (8.3), + is the VT layout's minus but in PC
        style's numeric mode (table 8-3), Num Lock toggles VT and PC style, and in PC style Print Screen
        and Pause perform table 8-5's other local functions. False: the key is no extension."""
        function = self.keymap.pc_extension_keys.get((key, modifier_number(mods))) if self.pc_style else None
        if function is not None:
            self.perform_local_function(function)
        elif key[0] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 10:
            self._named_key(f"f{int(key[1:]) + 10}", mods)
        elif key == "kp_add" and not (self.pc_style and self.board.modes.numeric_keypad):
            self._legacy_numpad("-", mods)
        elif key == "num_lock":
            self.perform_local_function(53)
        else:
            return False
        return True

    def _pc_keypad(self, legend: str, mods: KeyModifiers) -> None:
        """The enhanced PC keyboard's numeric keypad. In PC style's numeric mode (table 8-4), a key sends
        its numeral with Num Lock or Shift, but not both, else its editing legend's sequence; /, *, -,
        + and Enter send themselves, and Num Lock nothing. Otherwise its keys are the VT layout's
        (table 8-3): Num Lock, /, * and - are PF1-PF4, and + the comma, but "+" in numeric mode."""
        numeric = self.board.modes.numeric_keypad
        if numeric and self.pc_style:
            editing = PC_STYLE_KEYPAD_EDITING.get(legend)
            if editing is not None and self.board.modes.num_lock_mode == bool(mods & M.SHIFT):
                self._pc_editing(editing)
            elif legend != "Num Lock":
                self._legacy_numpad(legend, M.NONE, numeric=True)
            return
        key = PC_KEYPAD_VT_KEYS.get(legend, legend)
        if key.startswith("pf"):
            self._named_key(key, mods)
        else:
            self._legacy_numpad(legend if numeric else key, mods)

    # --- key position mode: DECKPM's DECEKBD reports, and DECSMKR --- #

    def select_modifier_keys(self, operation: Operation) -> None:
        """DECSMKR — Pm;Pf pairs: modifier key Pm (0: all eight) modifies (Pf 1), reports its
        transitions (2), or does nothing (3); 0 restores its default. A pair that is not one is skipped."""
        params = operation.args[0]
        for key, function in zip(params[::2], params[1::2], strict=False):
            key, function = key or 0, function or 0
            if key > 8 or function > 3:
                continue
            for number in range(1, 9) if key == 0 else (key,):
                self.modifier_functions[number] = function or MODIFIER_FUNCTIONS[number]

    def end_position_report(self) -> None:
        """End the open key position report; the next one starts with the modifier state."""
        self.board.host.close_string()
        self._reported_state = self._last_position = None

    def _report_position(self, event: KeyEvent) -> None:
        """DECEKBD: a key's LK401 position, and the eight modifier keys' state as two hex digits
        when it changed, in an APC : string left open for the keystrokes after it. A modifier key
        that modifies changes the state; one that reports is a keystroke itself. Releases of other
        keys, and keys the LK401 does not have, send nothing."""
        key = ALIASES.get(event.key, event.key)
        key = UNSHIFTED.get(key, key.lower()) if key not in ISO_POSITIONS and len(key) == 1 else key
        modifier = MODIFIER_KEYS.get(key)
        if modifier is not None:
            function = self.modifier_functions[modifier.number]
            mods = event.modifiers & ~modifier.flag
            if event.event_type == "release":
                self._held.discard(key)
            else:
                self._held.add(key)
            if function == 1 and event.event_type != "repeat":
                if self._modifier_state(mods) != self._reported_state:
                    self._keystroke(modifier.position, self._modifier_state(mods))
            elif function == 2:
                self._keystroke(modifier.position, self._modifier_state(mods), event.event_type == "repeat")
            return
        position = ISO_POSITIONS.get(key)
        if position is not None and event.event_type != "release":
            self._keystroke(position, self._modifier_state(event.modifiers), event.event_type == "repeat")

    def _modifier_state(self, mods: KeyModifiers) -> int:
        """DECEKBD's mm: the modifying keys held, as their own events said, and for a modifier the
        chrome gave only as a flag, its left key (its only one, for Lock and Ctrl)."""
        state = 0
        for name, key in MODIFIER_KEYS.items():
            if self.modifier_functions[key.number] != 1:
                continue
            if name in self._held:
                state |= key.bit
            elif mods & key.flag and name.startswith(("left_", "caps")) and not self._held_flag(key.flag):
                state |= key.bit
        return state

    def _held_flag(self, flag: KeyModifiers) -> bool:
        """Whether a key of this flag is down, so the flag is that key's, not the left one's."""
        return any(MODIFIER_KEYS[name].flag == flag for name in self._held)

    def _keystroke(self, position: str, state: int, repeat: bool = False) -> None:
        """One keystroke into the open report, or a new report if the state changed or none is open."""
        if self.locked:
            return
        host = self.board.host
        if host.string_open and state != self._reported_state:
            host.close_string()
        if not host.string_open:
            changed = f"{state:02X}" if state != self._reported_state else ""
            parts = (self.board.c1("\x1b_"), ":", position, changed)
        elif repeat and position == self._last_position:
            parts = (".",)
        else:
            parts = ("/", position)
        host.transmit_open(*parts, end=self.board.c1("\x1b\\"))
        self._reported_state, self._last_position = state, position

    def report_user_keys(self, operation: Operation) -> None:
        """DSR 25 reports the download lock, not the keyboard action lock."""
        self.board.reply(f"\x1b[?{21 if self.user_keys.locked else 20}n")

    # --- modern keyboard negotiation (xterm modifyOtherKeys, Kitty protocol) --- #

    @property
    def modify_other_keys(self) -> int:
        """xterm modifyOtherKeys level (0/1/2); disabled is 0."""
        return max(self.modify_keys[MODIFY_OTHER_KEYS], 0)

    def _report_resources(self, resources: KeyResources, asked: tuple, final: str) -> None:
        """XTQMODKEYS (CSI ? Pp m) and XTQFMTKEYS (CSI > Pp g): each answered in the form that sets it.

        As xterm 407 does, an absent parameter or a resource it lacks is DEFAULT (-1), sent as an unsigned 16 bits.
        """
        for resource in asked or (None,):
            value = resources[resource] if resource in resources.settable else None
            self.board.reply(f"{constants.ESC}[>{_unsigned(resource)};{_unsigned(value)}{final}")

    def _extended_key(self, code: int, mods: KeyModifiers, resource: int) -> str | bytes:
        return self.board.c1(extended_key(code, xterm_modifier(mods), self.format_keys[resource]))

    def kitty_query(self, operation: Operation) -> None:
        """CSI ? u — report the current Kitty flags as CSI ? flags u."""
        self.board.reply(f"{constants.ESC}[?{self.kitty_flags}u")

    # --- keyboard indicator LEDs (DECLL, modes 108/109/110) --- #

    def report_keyboard(self, operation: Operation) -> None:
        """DSR — the keyboard language; and, past the VT220, its status (ready) and type, at the
        levels that send them."""
        types, board = self.board.model.keyboard_types, self.board
        fields = [self.language]
        if types and board.has_feature("KEYBOARD_STATUS"):
            fields.append(0)
        if types and board.has_feature("KEYBOARD_TYPE"):
            fields.append(types[self.pc_layout])
        board.reply(f"\x1b[?27;{';'.join(map(str, fields))}n")

    def select_keyboard(self, operation: Operation) -> None:
        """DECKBD — the keyboard layout (VT, or 2: enhanced PC) and language; anything else is ignored."""
        layout, language = operation.args
        if layout not in (0, 1, 2) or language not in KEYBOARD_LANGUAGES:
            return
        self.pc_layout = layout == 2
        self.language = language or 1
        national = get_charset(KEYBOARD_NATIONAL_SETS.get(self.language, "B"))
        self._national_keys = {ord(char): code for code, char in national.items()}

    def _national(self, text: str) -> str:
        """In national mode the keyboard sends its language's national replacement set."""
        return text.translate(self._national_keys) if self.board.modes.national_charset_mode else text

    def load_leds(self, operation: Operation) -> None:
        """DECLL (CSI Ps q) — load the host keyboard indications."""
        for ps in operation.args[0]:
            match ps or 0:
                case 0:
                    self.led_num = self.led_caps = self.led_scroll = False
                case 1:
                    self.led_num = True
                case 2:
                    self.led_caps = True
                case 3:
                    self.led_scroll = True
                case 21:
                    self.led_num = False
                case 22:
                    self.led_caps = False
                case 23:
                    self.led_scroll = False
        self.board.modes.reconcile(tell_keyboard_indicators)

    def load_programmable_leds(self, operation: Operation) -> None:
        """DECLL on the VT100 and VT102: 0 puts out every programmable LED, n lights Ln."""
        leds = list(self.programmable_leds)
        for ps in operation.args[0]:
            if not ps:
                leds = [False] * len(leds)
            elif ps <= len(leds):
                leds[ps - 1] = True
        self._show_programmable_leds(tuple(leds))

    def _show_programmable_leds(self, leds: tuple[bool, ...]) -> None:
        if leds != self.programmable_leds:
            self.programmable_leds = leds
            self.board.present(ProgrammableLedsChanged(leds))

    def indicator_lights(self) -> tuple[bool, bool, bool]:
        """What the keyboard LEDs display: (num, caps, scroll).

        DECKLHIM arbitrates: set, the LEDs show the DECLL-loaded host
        indications; reset, they show keyboard state (modes 108/109, and Scroll
        Lock is Hold Screen's). A model without
        DECKLHIM in its repertoire (xterm) is host-driven unconditionally —
        its DECLL "functions" without the mode the VT510 requires.

        DECLL bits are stored even while DECKLHIM is reset: the mode selects
        what is displayed, so setting it later reveals loaded indications.
        """
        modes = self.board.modes
        if modes.recognizes(True, 110) and not modes.led_host_indicator_mode:
            return (modes.num_lock_mode, modes.caps_lock_mode, self.board.console.holding)
        return (self.led_num, self.led_caps, self.led_scroll)

    def _modify_other_keys(self, char: str, mods: KeyModifiers) -> str | None:
        """xterm modifyOtherKeys for a character key: CSI 27 ; mod ; code ~, else None.

        Ported from xterm input.c (ModifyOtherKeys, allowedCharModifiers). Level 1
        leaves keys whose modified form already means something alone (Ctrl-letter,
        Shift-printable, Ctrl-2 as NUL, Escape, Backspace); level 2 reports those
        too, except Shift on characters below '@'. The code is the shifted
        character: what the key types without Ctrl. Kitty flags take precedence.
        """
        level = self.modify_other_keys
        if not level or not mods or self.kitty_flags:
            return None
        if char == constants.BS:
            # xterm's backarrow toggle: a Backspace that sends DEL is reported as DEL, without Ctrl.
            if self.board.modes.backarrow_key_sends_bs == bool(mods & M.CTRL):
                char, mods = constants.DEL, mods & ~M.CTRL
                encode = level >= 2 and bool(mods)
            else:
                encode = level >= 2 and bool(mods & ~M.CTRL)
        elif level >= 2:
            if char == "\t" and mods & M.SHIFT:  # backtab (ISO_Left_Tab)
                encode = bool(mods & ~M.SHIFT)
            elif char in "\t\r\x1b\x7f":
                encode = True
            else:
                char = char.upper() if mods & M.SHIFT and len(char.upper()) == 1 else char
                encode = 0x40 <= ord(char) <= 0x7F or (mods == M.SHIFT and char == " ") or bool(mods & ~M.SHIFT)
        else:
            if not (char == "\t" and mods & M.SHIFT):
                char = char.upper() if mods & M.SHIFT and len(char.upper()) == 1 else char
            mods = self._filter_alt_meta(mods, char)
            if char in "\t\r" and not (char == "\t" and mods & M.SHIFT):
                encode = bool(mods)
            elif char in "\t\x1b":  # backtab and Escape are control aliases already
                encode = bool(mods & ~(M.CTRL | M.SHIFT))
            elif char == "\x7f":
                encode = False
            else:
                control_input = 0x40 <= ord(char) <= 0x7F
                alias = _is_control(_x_control(char) if mods & M.CTRL else char)
                if control_input and not mods & ~M.CTRL:
                    pass
                elif alias:
                    mods = mods if mods & ~(M.CTRL | M.SHIFT) else M.NONE
                elif not mods & M.CTRL:
                    mods &= ~M.SHIFT
                if control_input:
                    encode = mods not in (M.NONE, M.CTRL, M.SHIFT)
                elif alias:
                    encode = bool(mods & ~M.CTRL) and mods != M.SHIFT
                else:
                    encode = bool(mods)
        if not encode:
            return None
        return self._extended_key(ord(char), mods, 4)

    def _filter_alt_meta(self, mods: KeyModifiers, char: str) -> KeyModifiers:
        """Leave Alt/Meta to the legacy encodings at level 1 (xterm filterAltMeta).

        Escape-prefix modes claim them, a bare Alt/Meta stays legacy, and
        Ctrl-Alt on a control character keeps its emacs meaning.
        """
        modes = self.board.modes
        control = char not in "\t\r\x1b\x7f" and (0x40 <= ord(char) <= 0x7F or _is_control(char))
        for mask, escapes in ((M.META, modes.meta_sends_escape), (M.ALT, modes.alt_sends_escape)):
            if mods & mask:
                if escapes or not mods & ~mask:
                    mods &= ~mask
                if control and mods & M.CTRL:
                    mods &= ~(mask | M.CTRL)
        return mods

    def transmit(
        self, *parts: str | bytes, local_text: str | None = None, margin_key: bool = False, typed: bool = True
    ) -> None:
        """Send keyboard data to the host, unless locked; echo it locally (SRM) and ring the margin bell.

        Bytes are already on the wire's terms: user-defined keys, and controls under S8C1T. A DEC
        terminal in VT100 mode sends ASCII only: a key for any other character transfers nothing.
        """
        if typed and not self.board.has_feature("EIGHT_BIT_CHARACTERS") and _beyond_ascii(parts):
            return
        if self._kept is not None:
            self._kept.extend(parts)
            return
        modes = self.board.modes
        if self.locked:
            return
        tek = self.board.tek
        if tek.gin and parts and parts[0]:  # the 4014's crosshair takes the first character
            first = parts[0] if isinstance(parts[0], str) else parts[0].decode("latin-1")
            tek.key_pressed(first[0])
            parts = tuple(part for part in (parts[0][1:], *parts[1:]) if part)
            if not parts:
                return
        if self.buffer is not None and self.board.host.buffer.stopped:
            if self._keep(parts):
                return
        else:
            self.board.host.transmit(*parts)
        if modes.local_echo and local_text is not None:
            self._echo(local_text)
        if margin_key:
            self.board.console.check_margin_bell()

    def _keep(self, parts: tuple[str | bytes, ...]) -> bool:
        """Keep a key in the buffer while the line is stopped. True: the keystroke was kept, to be
        encoded and echoed as it goes."""
        if self._typing_kept:
            return True
        self._typing_kept = self.buffer.keep(self._typing, parts)
        self.board.modes.reconcile(tell_keyboard_lock)
        return self._typing_kept

    def _echo(self, text: str) -> None:
        """Display local keyboard echo directly, never through the ANSI parser."""
        board = self.board
        cursor = board.cursor
        run: list[str] = []

        def flush_run() -> None:
            if run:
                board.blitter.write_text("".join(run), board.style.ink)
                run.clear()

        for char in text:
            code = ord(char)
            if code >= 0x20 and not (0x7F <= code <= 0x9F):
                run.append(char)
                continue
            flush_run()
            if char == constants.CR:
                cursor.carriage_return()
            elif char in (constants.LF, constants.VT, constants.FF):
                cursor.line_feed()
            elif char == constants.BS:
                cursor.backspace()
            elif char == constants.HT:
                cursor.horizontal_tab()
        flush_run()
        board.present(ScreenChanged())

    def report_focus(self, focused: bool) -> None:
        """Focus reporting (DECSET 1004) — send CSI I on focus in, CSI O on focus out."""
        if self.board.modes.focus_reporting:
            self.board.reply(f"{constants.ESC}[I" if focused else f"{constants.ESC}[O")

    def reset(self, hard: bool = True) -> None:
        """RIS clears the modern-keyboard negotiation state, on both screens.

        Both resets restore xterm's key modifier resources, as xterm 407 does.
        """
        self.modify_keys.reset()
        self.format_keys.reset()
        self.end_position_report()  # DECKPM resets with DECSTR
        if hard:
            self.local_function_keys = dict(self.board.model.keymap.declfkc)
            self.lock_style = self.lock_style and 1
        if hard or self.board.model.decstr_restores_modifier_keys:
            self.modifier_functions = dict(MODIFIER_FUNCTIONS)
        if hard and self.buffer is not None:
            self.buffer.clear()  # Clear Comm clears the keyboard buffers
        if hard:
            # Xterm keyboard selection survives RIS, unlike its saved slot.
            self.saved_style = KeyboardStyle.DEFAULT
            self.saved_delete_mode = None  # the setting itself survives, like the keyboard selection
            self.user_keys.reset()
            for state in self._kitty.values():
                state.clear()
            self.led_num = self.led_caps = self.led_scroll = False
            self._show_programmable_leds((False,) * len(self.programmable_leds))

    @property
    def keyboard_selected(self) -> bool:
        """Whether an xterm keyboard (Sun/HP/SCO/legacy/VT220) replaces the model's keymap."""
        return self.style is not KeyboardStyle.DEFAULT

    @property
    def keymap(self) -> KeyMap:
        """The active keymap: an xterm keyboard selection, else the model's own; in VT52 mode, its VT52 form;
        and on DEC's terminals in VT100 or VT52 mode, without their function and editing keys."""
        keymap = STYLE_KEYMAPS.get(self.style, self.board.model.keymap)
        if not self.board.modes.ansi_mode:
            keymap = vt52_keymap(keymap)
        return vt100_mode_keymap(keymap) if self.vt100_mode_keys else keymap

    @property
    def vt100_mode_keys(self) -> bool:
        """Whether a DEC terminal's keyboard is in VT100 or VT52 mode, which goes without its function
        and editing keys: it has them only at the level that gives them, and not in VT52 mode."""
        levels = self.board.model.levels
        if levels is None or "FUNCTION_KEYS" not in levels.features:
            return False
        return not (self.board.modes.ansi_mode and self.board.has_feature("FUNCTION_KEYS"))

    def _legacy_escape_prefix(self, mods: KeyModifiers) -> bool:
        """Whether legacy Alt/Meta policy prefixes this input with ESC."""
        modes = self.board.modes
        return bool((mods & M.ALT and modes.alt_sends_escape) or (mods & M.META and modes.meta_sends_escape))

    def _send_key(self, sequence: str, mods: KeyModifiers, *, keypad: bool = False, placement: int = 2) -> None:
        """Send a keymap sequence, folding in the modifiers if the keymap encodes them."""
        keymap = self.keymap
        modifiers = keymap.modifiers or (keymap.modifiers_with_other_keys and self.modify_other_keys)
        prefix = ""
        if modifiers and (keymap.keypad_modifiers or not keypad):
            sequence = apply_modifier(sequence, xterm_modifier(mods), keypad=keypad, placement=placement)
        elif keypad and keymap.keypad_meta_prefix and mods & (M.ALT | M.META):
            prefix = constants.ESC
        self.transmit(prefix, self.board.c1(sequence))

    @property
    def delete_sends_del(self) -> bool:
        """Mode 1037 as set, else the keymap's default; keymaps with their own Delete never send DEL."""
        policy = self.keymap.delete_is_del
        return policy is not None and (policy if self.delete_mode is None else self.delete_mode)

    def _delete_is_del(self, mods: KeyModifiers) -> bool:
        """Whether this Delete press sends DEL rather than the keymap's Delete sequence.

        Raw DEL recreates the ambiguity Kitty flag 1 removes, so negotiated
        Kitty flags keep the keymap's CSI 3~; so does a modified Delete under
        modifyOtherKeys (xterm).
        """
        return self.delete_sends_del and not self.kitty_flags and not (mods and self.modify_other_keys)

    def _named_key(self, name: str, mods: KeyModifiers) -> None:
        """Encode a named key from the active keymap; names it does not define are ignored."""
        keymap = self.keymap
        local = self._local_function(name, mods) if keymap.local_keys else None
        if local is not None:
            self.perform_local_function(local)
            return
        if keymap.decfnk and name in DECFNK_KEYS and self._dec_function_key(name, mods):
            return
        resource, code = EXTENDED_KEYS.get(name, (None, None))
        level = self.modify_keys[resource] if resource and keymap.modifiers else 2
        if level < 0 and name not in EDITING_KEYPAD:
            # Disabled: no modifier parameter. Shift and control pick a later function key instead.
            if resource == MODIFY_FUNCTION_KEYS:
                name = f"f{int(name[1:]) + CTRL_FKEYS * (bool(mods & M.SHIFT) + 2 * bool(mods & M.CTRL))}"
            mods = M.NONE
        # DECCKM's SS3 forms are legacy encodings; Kitty ignores the mode.
        application = keymap.application if self.board.modes.cursor_application_mode and not self.kitty_flags else {}
        modified = keymap.modified if mods else {}
        sequence = modified.get(name) or application.get(name) or keymap.keys.get(name)
        if sequence is None:
            return
        if level >= 4:
            self.transmit(self._extended_key(code, mods, resource))
            return
        placement = 2 if name in EDITING_KEYPAD else level  # below 4, xterm leaves these alone
        self._send_key(sequence, mods, keypad=name in PF_KEYS, placement=placement)

    def _legacy_key(self, char: str, mods: KeyModifiers) -> None:
        if char == "escape":
            char = constants.ESC
        if char == "delete":  # the editing keypad's Delete, not KP_Delete
            if self._delete_is_del(mods):
                self.transmit(constants.DEL)
                return
            if self.keymap.delete_unmodified and not self.modify_other_keys:
                mods = M.NONE
        if len(char) > 1:
            self._named_key(char, mods)
            return

        other_key = self._modify_other_keys(char, mods)
        if other_key is not None:
            self.transmit(other_key, local_text=char, margin_key=char.isprintable())
            return

        local_text = char
        if char == constants.BS:
            # Ctrl sends whichever of BS and DEL the backarrow key does not; echo stays a backspace.
            if self.board.modes.backarrow_key_sends_bs == bool(mods & M.CTRL):
                char = constants.DEL
            mods &= ~M.CTRL

        backtab = self.keymap.keys.get("backtab") if char == "\t" and mods & M.SHIFT else None
        if backtab is not None:  # xterm folds no modifiers into CSI Z
            self.transmit(self.board.c1(backtab))
            return

        if char == constants.ESC:
            if self.board.modes.application_escape:
                self.transmit(self.board.c1("\x1bO["))
                return
            char = local_text = "\x1c" if self.board.modes.escape_sends_fs else constants.ESC

        # Apply the legacy control and Alt transformations only after the
        # negotiated modern encodings above have had first refusal.
        if mods & M.CTRL:
            char = local_text = "\x7f" if char == "?" else _x_control(char)  # xterm: Ctrl-? is DEL

        modes = self.board.modes
        if char == "\r" and (modes.linefeed_newline_mode or modes.return_newline):
            char = "\r\n"  # LNM: Return is a new line (xterm's unparseputc)

        # Escape-prefix policy wins over the older eighth-bit Meta form.
        if self._legacy_escape_prefix(mods):
            char = constants.ESC + char
        elif mods & (M.ALT | M.META) and self.board.modes.eight_bit_input and ord(char) < 128:
            char = chr(ord(char) | 0x80)  # xterm in a UTF-8 locale sends the shifted code as a character
        self._input(char, local_text=local_text, margin_key=local_text.isprintable())

    def _legacy_fkey(self, num: int, mods: KeyModifiers) -> None:
        keymap = self.keymap
        if mods & M.CTRL and keymap.ctrl_function_offset:  # xterm ctrlFKeys: a second bank, unmodified
            num += keymap.ctrl_function_offset
            mods &= ~M.CTRL
            if keymap.user_keys and self._programmed(KeyEvent(f"f{num}", mods)):  # Shift: the bank's UDK
                return
        self._named_key(f"f{num}", mods)

    def _legacy_numpad(self, key: str, mods: KeyModifiers, *, numeric: bool = False) -> None:
        """Encode a keypad key: text in numeric mode (or when forced), else its DECKPAM sequence."""
        keymap = self.keymap
        if keymap.vt220_keypad and not mods & M.SHIFT:
            key = {"+": ","}.get(key, key)
            if key == "," and mods & M.CTRL:
                key, mods = "-", mods & ~M.CTRL
        if numeric or self.board.modes.numeric_keypad:
            # A keymap may give a modified keypad key its own text (xterm's termcap keys).
            text = (mods and keymap.modified.get(f"kp_{key.lower()}")) or keymap.numeric.get(key)
            if text is not None:
                prefix = constants.ESC if keymap.keypad_meta_prefix and mods & (M.ALT | M.META) else ""
                self.transmit(prefix + text, local_text=text, margin_key=text.isprintable())
            return
        sequence = keymap.keypad.get(key)
        if sequence is not None:
            self._send_key(sequence, mods, keypad=True)

    def input_key(self, event: KeyEvent) -> None:
        """Encode a key the chrome saw, by the child's active keyboard policy, unless the host
        programmed it."""
        if event.event_type == "repeat" and not self.board.modes.auto_repeat:
            return
        chrome_caps = event.modifiers & M.CAPS_LOCK
        caps_key = event.key == "caps_lock" and self.pc_keyboard
        num_key = event.key == "num_lock" and self.pc_keyboard
        if self._kept is None:
            self._caps_key |= caps_key
            self._num_key |= num_key
        if self.board.modes.recognizes(True, 109):  # DECCAPSLK: the locks are the terminal's
            event = self._board_locks(event)
        if self.board.modes.key_position and self._kept is None:  # what a key sends is its codes
            self._report_position(event)
            return
        if caps_key:
            self._caps_lock_key(event)
            return
        if num_key and event.event_type == "press" and not self._caps_held and self._kept is None:
            self.board.modes.set_mode(108, not self.board.modes.num_lock_mode, private=True)  # table 8-5's 52
        if self.lock_style and (chrome_caps or event.modifiers & M.CAPS_LOCK):
            event = self._locked(event)
        self._typing, self._typing_kept = event, False
        try:
            self._encode_key(event, programmed=self.programmable)
        finally:
            self._typing = None

    def _board_locks(self, event: KeyEvent) -> KeyEvent:
        """The VT510 keeps its own Caps Lock and Num Lock, DECCAPSLK's and DECNUMLK's: the chrome's
        lock changing sets the terminal's, as the host's control does, and the key goes by the
        terminal's. Once the chrome reports a PC keyboard's lock key, that key sets the lock instead.
        Asking what a key sends changes neither."""
        modes = self.board.modes
        reported = event.modifiers & _LOCKS
        keys = (M.CAPS_LOCK if self._caps_key else M.NONE) | (M.NUM_LOCK if self._num_key else M.NONE)
        follows = M(int(_LOCKS) & ~int(keys)) if self.pc_keyboard else _LOCKS  # not a lock whose key it has
        if self._kept is None:
            for flag, number in ((M.CAPS_LOCK, 109), (M.NUM_LOCK, 108)):
                if (reported ^ self._chrome_locks) & flag & follows:
                    modes.set_mode(number, bool(reported & flag), private=True)
            self._chrome_locks = reported
        locks = (M.CAPS_LOCK if modes.caps_lock_mode else M.NONE) | (M.NUM_LOCK if modes.num_lock_mode else M.NONE)
        mods = M(int(event.modifiers) & ~int(_LOCKS)) | locks
        return event if mods == event.modifiers else replace(event, modifiers=mods)

    def set_lock_style(self, operation: Operation) -> None:
        """DECSLCK — the Lock key's style: Caps Lock (0, 1 or none), Shift Lock (2) or Reverse Lock (3)."""
        style = operation.args[0] or 1
        if style <= 3:
            self.lock_style = style

    def _locked(self, event: KeyEvent) -> KeyEvent:
        """A main-array key's text by the terminal's Lock and DECSLCK's style (VT510 RM 8.4.2), made
        again from its unshifted and shifted characters: the chrome's text is its own lock's. Caps
        Lock shifts the letters, Shift or no; Shift Lock shifts every key; Reverse Lock shifts the
        letters unless Shift is down; unlocked, Shift shifts. A key without text (Ctrl's, a named
        key's), or whose text is neither of its characters (AltGr's, a compose's), is left alone."""
        if event.text is None or len(event.key) != 1:
            return event
        shifted = event.shifted_key or event.key.upper()
        if event.text not in (event.key, shifted):
            return event
        shift = bool(event.modifiers & M.SHIFT)
        if not event.modifiers & M.CAPS_LOCK:
            shifts = shift
        elif event.key.isalpha():
            shifts = not shift if self.lock_style == 3 else True
        else:
            shifts = shift or self.lock_style == 2
        return replace(event, text=shifted if shifts else event.key)

    @property
    def programmable(self) -> bool:
        """Whether programmed keys do what they were programmed to. A VT220's keyboard in VT100 mode
        drops them with its function keys; a VT510's keeps them in every mode but VT52."""
        if DEC_KEY_PROGRAMMING in self.board.model.provides and not self.keyboard_selected:
            return self.board.modes.ansi_mode
        return self.keymap.user_keys

    def _encode_key(self, event: KeyEvent, *, programmed: bool = False) -> None:
        """A key as kitty's protocol, then the host's programming (if asked), then its default sends it."""
        flags = self.kitty_flags
        # Extended modifiers have no legacy encoding. Kitty-capable models can
        # express them even before an application opts into enhancements.
        if not flags and event.modifiers & (KeyModifiers.SUPER | KeyModifiers.HYPER):
            if KITTY_KEYBOARD not in self.board.model.provides:
                return
            flags = 1
        sequence = encode_key(event, flags)
        if sequence is not None:
            if sequence:
                text = event.text if event.event_type != "release" else None
                local_text = text
                if event.event_type != "release" and local_text is None:
                    key = ALIASES.get(event.key, event.key)
                    local_text = {"enter": "\r", "kp_enter": "\r", "tab": "\t", "backspace": "\x08"}.get(key)
                self.transmit(self.board.c1(sequence), local_text=local_text, margin_key=bool(text))
            return
        if programmed and self._programmed(event):
            return
        key = ALIASES.get(event.key, event.key)
        bits = event.modifiers
        mods = bits & LEGACY_MODIFIERS
        if self.keymap.xoff_keys and self._xoff_key(key, mods):
            return
        if self.pc_keyboard and self._pc_key(key, mods):
            return
        if key.startswith("f") and key[1:].isdigit():
            self._legacy_fkey(int(key[1:]), mods)
        elif key in _KEYPAD_KEYS:
            # xterm numLock (mode 1035, known and set): with NumLock on, the keypad
            # sends its text even under DECKPAM. Other terminals keep DECKPAM.
            numeric = bool(
                bits & KeyModifiers.NUM_LOCK
                and self.board.modes.recognizes(True, 1035)
                and self.board.modes.special_modifiers
                and event.text
                and len(event.text) == 1
            )
            self._legacy_numpad(_KEYPAD_KEYS[key], mods, numeric=numeric)
        elif key.startswith("kp_"):
            modes = self.board.modes
            position = KEYPAD_POSITIONS.get(key[3:])
            if position is not None and (
                self.keymap.vt220_keypad
                or (modes.application_escape and not modes.numeric_keypad and not modes.cursor_application_mode)
            ):
                self._legacy_numpad(position, mods)
            else:
                self._named_key(key[3:], mods)
        elif event.text and not bits & COMMAND_MODIFIERS and not (bits & M.SHIFT and self.modify_other_keys >= 2):
            self.transmit(self._national(event.text), local_text=event.text, margin_key=True)
        elif event.text and len(event.text) > 1 and not bits & KeyModifiers.CTRL:
            prefix = constants.ESC if self._legacy_escape_prefix(mods) else ""
            self.transmit(prefix + self._national(event.text), local_text=event.text, margin_key=True)
        else:
            char = {"escape": "\x1b", "enter": "\r", "tab": "\t", "backspace": "\x08"}.get(key, key)
            if event.text and len(event.text) == 1 and not bits & KeyModifiers.CTRL:
                char = event.text
            elif bits & M.SHIFT and event.shifted_key:
                char = event.shifted_key
            self._legacy_key(char, mods)

    def _xoff_key(self, key: str, mods: KeyModifiers) -> bool:
        """The VT220's Ctrl-S, a "hold screen" local function, and Ctrl-Q, "unhold screen", while
        XOFF support is on (RM table 3-5). True: the key was one."""
        if not (mods & M.CTRL and key in ("s", "q", "S", "Q")):
            return False
        console = self.board.console
        if not console.can_hold:
            return False
        if self._kept is None:
            console.hold_screen(key in ("s", "S"))
        return True

    def sends(self, event: KeyEvent) -> bytes:
        """What a key sends now, kept rather than sent: no echo, no bell, whatever the keyboard
        lock (XTGETTCAP's answer for a key)."""
        self._kept = kept = []
        try:
            self.input_key(event)
        finally:
            self._kept = None
        return b"".join(part.encode() if isinstance(part, str) else part for part in kept)

    def input_text(self, text: str) -> None:
        """Committed text without a physical key (for example from an IME)."""
        if not valid_text(text):
            raise ValueError("committed text must not contain controls or surrogates")
        if not text:
            return
        if self.kitty_flags & KittyFlags.REPORT_ALL_KEYS:
            if self.kitty_flags & KittyFlags.REPORT_TEXT:
                for offset in range(0, len(text), 128):  # key code 0: text with no key
                    chunk = text[offset : offset + 128]
                    codepoints = ":".join(str(ord(point)) for point in chunk)
                    self.transmit(self.board.c1(f"{constants.ESC}[0;;{codepoints}u"), local_text=chunk)
            return
        self.transmit(self._national(text), local_text=text)

    def input_paste(self, text: str, phase: str = "complete") -> None:
        """A complete paste or bounded chunks of one bracketed transaction."""
        if phase not in ("complete", "start", "chunk", "end"):
            raise ValueError("invalid paste phase")
        if phase == "start":
            self.paste_bracketed = self.board.modes.bracketed_paste
        bracketed = self.board.modes.bracketed_paste if phase == "complete" else self.paste_bracketed
        prefix = self.board.c1("\x1b[200~") if bracketed and phase in ("complete", "start") else ""
        suffix = self.board.c1("\x1b[201~") if bracketed and phase in ("complete", "end") else ""
        if XTERM_PASTE in self.board.model.provides:
            self._paste_as_xterm(prefix, text, suffix)
        elif prefix or text or suffix:
            self.transmit(prefix, text, suffix, local_text=text, typed=False)

    def _paste_as_xterm(self, prefix: str | bytes, text: str, suffix: str | bytes) -> None:
        """Newlines as carriage returns (unless mode 2006), disallowed controls as spaces, and
        under mode 2005 each byte quoted with Ctrl-V (literal-next)."""
        modes = self.board.modes
        pasted = text.translate(_DISALLOWED_PASTE)
        if not modes.readline_newline:
            pasted = pasted.replace("\n", "\r")
        if not modes.readline_quoting:
            if prefix or pasted or suffix:
                self.transmit(prefix, pasted, suffix, local_text=text, typed=False)
            return
        quoted = b"".join(b"\x16" + bytes([byte]) for byte in pasted.encode())
        self.transmit(prefix, quoted, suffix, local_text=text, typed=False)

    def input(self, data: str) -> None:
        """Raw keystrokes from the chrome's venue, already encoded: translated per DECCKM and sent.

        Only plain text and C0 controls are echoed locally (SRM); an encoded key sequence
        is not. Typed entry points (input_key, input_text) carry richer facts.
        """
        local_text = None if constants.ESC in data or any(0x80 <= ord(c) <= 0x9F for c in data) else data
        self._input(data, local_text=local_text, margin_key=bool(data) and data.isprintable())

    def _input(self, data: str, *, local_text: str | None = None, margin_key: bool = False) -> None:
        """Translate control codes based on terminal modes and send to the host."""
        # DECCKM's SS3 forms are legacy encodings; Kitty ignores the mode.
        if self.board.modes.cursor_application_mode and not self.kitty_flags and f"{constants.ESC}[" in data:
            data = self.translate_application_cursor_keys(data)
        self.transmit(data, local_text=local_text, margin_key=margin_key)

    @staticmethod
    def translate_application_cursor_keys(data: str) -> str:
        """Translate embedded normal cursor-key CSI sequences to application mode."""
        return _NORMAL_CURSOR_KEY.sub("\x1bO\\1", data)
