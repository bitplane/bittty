# Keyboard input

`Board.input_key_event(KeyEvent(...))` and `DisplayPort.input_key_event(...)`
accept an unshifted character or named key, modifiers, press/repeat/release,
produced text, and optional shifted/base-layout keys. Unknown text and alternate
identities stay `None`; the board does not infer a keyboard layout.

```python
from bittty import Board, KeyEvent, KeyModifiers

board = Board()
board.display.input_key_event(KeyEvent("a", KeyModifiers.SHIFT, text="A", shifted_key="A"))
board.display.input_key_event(KeyEvent("a", event_type="release"))
board.display.input_text("é")       # committed text, no physical key
board.display.input_paste("hello")  # paste, independent of keyboard encoding
```

Key names include `up`, `f1`–`f35`, `kp_0`, `kp_enter`, and `left_shift`.
`KeyModifiers` includes Shift, Alt, Ctrl, Super, Hyper, Meta and lock-state bits.
It describes state after the event. Existing `input_key`, `input_fkey`, and
`input_numpad_key` calls remain available; their one-plus-mask modifier argument
retains its original meaning (in particular, bit 8 means Meta, not Super).
Hardware/layout adapters can map their identities into events without adding
platform-specific codes to the board. Historical keyboard layouts remain unimplemented.

Legacy encodings come from a `KeyMap` (`bittty.keyboard.keymap`): the model's own, or an
xterm keyboard selection (below, `bittty.keyboard.styles`). Named keys include `find`, `select`, `help`, `menu`, `begin`
and `pf1`–`pf4`. The xterm map covers F1–F63, follows DECCKM for Home/End/Begin,
and keeps keypad modifiers inside SS3 (`ESC O 5 M`); the numeric keypad ignores
modifiers. With NumLock reported and mode 1035 set, keypad text wins over DECKPAM.
Fixtures are captured from xterm 407 and tmux 3.6 (`tests/unit/e2e/test_keymaps.py`).

modifyOtherKeys (`CSI > 4 ; n m`) follows xterm's rules, ported from its input.c:
level 1 leaves keys whose modified form already means something alone (Ctrl-letter,
Shift-printable, Ctrl-2 as NUL, Escape, Backspace, escape-prefixed or bare Alt/Meta);
level 2 reports them too. The code is the shifted character (`CSI 27;6;65~` for
Ctrl-Shift-A). Mode 1037 is a keyboard setting that RIS and DECSTR keep, as in xterm.

The xterm and bittty profiles also take xterm's other modifier resources (`CSI > Pp ; Pv m`),
answer XTQMODKEYS (`CSI ? Pp m`) in that same form, and take XTFMTKEYS (`CSI > Pp ; Pv f`).
modifyCursorKeys (1) and modifyFunctionKeys (2) place the modifier: 0 first, keeping SS3;
1 first behind CSI; 2 second (the default); 3 second, marked `CSI >`. At 4 and above the
cursor and editing keypads (1) or F1–F35 (2) send `CSI 27 ; mod ; code ~`, the code being
the X keysym moved into the private-use area; a format of 1 selects `CSI code ; mod u`, and
formatOtherKeys does the same for modifyOtherKeys. modifyKeyboard, modifyKeypadKeys and
resources 6–7 are stored and reported only. RIS and DECSTR restore every resource; a bare
`CSI > m` restores none, as in xterm 407. Other profiles take modifyOtherKeys alone.

Alt and Meta on text keys prefix ESC when 1039 (Alt) or 1036 (Meta) is set; otherwise,
while eight-bit input (1034) is set, they set the eighth bit and send that character
(UTF-8 on the wire, as xterm does in a UTF-8 locale), and with neither they are dropped.
Alt follows xterm's `altIsNotMeta` behaviour. The xterm profile powers on with 1034, as
xterm does, so Alt-a sends `á`; the bittty profile powers on with 1036 and 1039 (ESC).
The Linux console (`VC_META`) and kitty always send ESC; their hosts cannot change it.

DECARM (mode 8, bittty and DEC hardware profiles) filters explicit repeat events;
legacy bytes cannot distinguish repeats. Repeat timing and historical per-key
exceptions remain frontend/hardware-profile work.

DECUDK on bittty, xterm, VT220 and VT510 defines Shift-F6–F20 byte strings, with
clear/merge, download locking and DSR 25. RIS clears definitions and unlocks;
DECSTR preserves them. `keyboard.set_user_keys_locked(False)` is the operator
Set-Up unlock. Storage is bounded by `Model.udk_capacity` (256 bytes on VT220,
4,096 otherwise; the latter is an implementation budget, not a hardware claim).
Like xterm itself, the xterm profile sends them only from its VT220 keyboard (1061).

The bittty profile supports mintty modes 7727/7728: application Escape (`ESC O [`)
takes precedence over Escape-as-Ctrl-Backslash. Existing modifier policies apply
to normal Escape; application Escape carries no modifiers. Kitty encoding takes
precedence, as does modifyOtherKeys for modified character keys. Raw input and
paste are unchanged. Mode 7727 also maps explicitly identified keypad navigation
keys to application-keypad codes when DECKPAM is active and DECCKM is reset.

Xterm and bittty support keyboard selections 1051/1052/1053 (Sun/HP/SCO) and
1060/1061 (X11R6/VT220). One selection and one shared save slot cover all five;
resetting any selector restores the model keymap. Selection survives RIS/DECSTR
and screen switches; RIS clears the save slot. VT220 selection maps Ctrl-Fn to
Fn+10 (xterm ctrlFKeys) and Shift-Fn to UDKs, and adapts explicitly identified keypad keys.
These use xterm's default modifier formats and Ctrl-function-key offset, not
its full configurable modifier-resource family. Mode 1050 remains unsupported.

## Kitty protocol

The `BITTTY` and `KITTY` models implement all five
[Kitty keyboard enhancements](https://sw.kovidgoyal.net/kitty/keyboard-protocol/):
disambiguation, event types, alternate keys, report-all-keys, and associated text.
Negotiation uses push/pop/set/query; unknown flag bits are ignored. Each screen
has independent flags and an eight-entry stack; RIS clears both.

Alternate identities are emitted only when supplied. Associated text requires
report-all-keys; committed text uses key code zero. Paste bypasses keyboard
encoding. Releases cannot cause local echo or margin bells. Legacy encoding
and model-specific keymaps apply when enhancements are inactive; negotiated
canonical encodings take precedence over legacy function-key strings.

## Stdio frontend

`StdioTerminal` probes the outer terminal, pushes the five requested flags when
supported, queries the accepted flags, and pops its stack entry on exit. This
negotiation is independent of the child's flags and screen changes. Input is
decoded incrementally, including UTF-8, keyboard reports, mouse/focus reports,
and bracketed paste. Startup typing is retained until the child starts.

Legacy terminals and intermediaries cannot supply missing releases or layout
identities. Identifiable keys are translated; plain text remains text (key zero
when associated-text reporting is active), and ambiguous control bytes pass
through. A short legacy Escape/Alt prefix is resolved on an idle tick; disambiguated input
can remain fragmented across ticks.

Input framing retains at most 4,096 characters of a pending sequence; oversized sequences
are discarded. Pastes stream in chunks, retaining at most five characters of a
possible end marker. Embedders can stream a single paste with
`input_paste(text, phase="start" | "chunk" | "end")`; the default is `"complete"`.
