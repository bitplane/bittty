# bittty Peripherals: Options, Configuration, and Connections

The board is the machine and a terminal is the chrome. This document covers the third
category: **the hardware you plug into the machine**, and how it decides what the machine
can do.

The north star is a research-grade emulator of every terminal that existed. Most of what a
real terminal could do depended on what was installed in it or hanging off it, so the
capability model is not a detail — it is the mechanism by which the rest of the history
gets implemented.

## The rule

> `devices/` is the terminal. `peripherals/` is what you plug into it.

A **device** is a card in the machine: the cursor, the blitter, the keyboard encoder, the
printer *port*. It is part of the terminal and ships with the board.

A **peripheral** is a simulation of something on the far end of a cable: a virtual LA50, a
VSXXX-AA mouse. It is not part of the terminal, and the board runs identically with nothing
plugged in.

This is enforced, not merely intended: `bittty` core imports nothing from
`bittty.peripherals`, and a test asserts that `import bittty` leaves the peripheral packages
out of `sys.modules`.

## Three tiers, not one

"Plug in hardware and it enables modes" is half right, and the wrong half would make bittty
less faithful. The distinction real hardware draws is:

| Tier | What it is | When | Affects |
| :--- | :--- | :--- | :--- |
| **1. Installed option** | what the terminal *is* — AVO, graphics board, printer port, locator port, keyboard type | power-on, static | **mode repertoire**, DA responses |
| **2. Configuration** | what the terminal *believes* is attached — printer type, baud, parity | Set-Up or host sequences | protocol variant |
| **3. Connection** | what is *actually* on the cable | runtime | **status reports only** |

The printer proves the distinction. A VT220 honours DECPFF and DECPEX, and answers
DECSPRTT, with **nothing plugged into the port**: the modes exist because the terminal has a
printer port, not because a printer is on the end of it. `CSI ? 15 n` reports 13 (no
printer) and that is the only thing the empty cable changes.

**Tier 3 must never gate the mode repertoire.** A terminal does not forget how to parse
DECPFF because you unplugged the printer.

## Tier 1: installed options

A mode is a `ModeSpec` (`devices/modes.py`), and a model's repertoire is a set of them,
composed by set union (`VT220_MODES = VT102_MODES | {...}` in `model/dec.py`). `options.py`
extends that composition to hardware:

```python
Model.settable_modes = model.modes.settable | ⋃(option.modes)
```

An `Option` carries what it contributes to the mode repertoire and, where it is a port, the
protocol repertoire that port implements. Three printer ports are defined: `DEC_PRINTER_PORT`
(media copy), `VT510_PRINTER_PORT` (adds DECSPRTT and the configuration family), and
`XTERM_PRINTER_PIPE` (media copy, reporting NOT_READY rather than OFFLINE when empty).

This subsumes what was a second, printer-shaped capability mechanism sitting beside the
general one. The two described the same fact twice — across all eleven built-in models,
carrying the print modes correlated *exactly* with `media_copy` being set — so the printer
port is one option, not two declarations. `disconnected_status` stays with the port because
it is what the port reports, and only tier 3 changes it.

**Not yet built**, deliberately, because neither has an instance to justify it:

- **DA composition.** The archetype option is the VT100 Advanced Video Option — a board
  giving 132 columns and simultaneous attributes, which changed the DA response from `?1;0c`
  to `?1;2c`. bittty still expresses that as a hardcoded string with a comment. Making
  options contribute DA parameters means composing eleven models' replies from parts, which
  risks every DA answer for no capability that anything asks for yet.
- **`requires`.** The VT340 graphics-print modes (43 DECGEPM, 44 DECGPCM, 45 DECGPCS,
  46 DECGPBM, 47 DECGRPM) need *both* a graphics option and a printer port. There is no
  graphics option, so a dependency edge would have nothing to depend on.

## Tier 2: configuration

What the terminal has been *told* is attached, independent of what is really there. For the
printer this is `PrinterConfiguration` — type, code page, baud, parity, stop bits, flow
control — set through DECSPRTT, DECSDPT, DECSPPCS, DECSCP, DECSCS, DECSFC and DECSPP, and
reported back through DECRQSS.

Configuration lives board-side, in core, because the terminal holds it whether or not a
peripheral exists to receive it. It is offered to a connected adapter through the port, and
a peripheral that understands it may act on it.

## Tier 3: connections

Ports are the jacks; connections are the cables (see `bittty.connections`). A connection changes
status reports and whether bytes go anywhere. It never changes what the terminal knows how
to parse.

`MemoryPrinter` and `StreamPrinter` are cables, not printers — an in-memory duplex byte sink
and a `BinaryIO` adapter. They live with the other connections. The thing that *simulates a
printer* is `bittty.peripherals.printer.VirtualPrinter`.

### Mechanical events do not come back up the cable

A `VirtualPrinter` produces `PrinterMechanicalEvent`s — the bell, a page ejecting, the head
stroking across the paper to print a line (left to right, or right to left on a bidirectional
head's way back). It is
tempting to route these to the chrome as present events, and that would be wrong twice over:
core cannot name the type (`test_core_never_imports_a_peripheral`), and the board would have
to inspect its `PrinterConnection` for peripheral-specific attributes to find them.

The physical reason is the better one. **A real printer's bell rings at the printer**, and a
serial cable carries no signal for it. What *does* travel back up the wire is status — paper
out, offline — which is why `PrinterUnsolicitedReports` exists and a bell event does not.

So mechanical events go to whoever plugged the printer in, through `on_actuate`, and nowhere
else. Attaching a listener stops the queue: you either poll `take_mechanical_events()` or you
subscribe, because keeping both grows an unbounded list when the child spams form feeds.

The events carry no time. A real head takes a while to cross the paper; whoever animates
the events paces them, the way a terminal quantises the screen on its own clock.

## What is still missing, by cluster

The unsupported column of `DEC_private.md` is largely an inventory of unmodelled hardware.
Grouping it that way turns a long list of orphan modes into a roadmap:

| Cluster | Modes | Count |
| :--- | :--- | ---: |
| Keyboard (LK201/401/450, national variants) | 12, 16, 23, 35, 49, 57, 68, 81, 104 | 9 |
| CRT / display hardware (VT525 colour, undocumented here) | 51, 55, 114–117 | 6 |
| Comms / transport | 11, 14, 53 | 3 |
| Graphics option | 38, 80, 1070, 8452 | 4 |
| Graphics × printer (needs both) | 43, 44, 45, 46, 47 | 5 |
| Hardcopy / plotter | 20, 24, 70 | 3 |
| ROM options | 21, 22 | 2 |

The **locator** does not appear there because it is CSI sequences rather than private modes:
DECELR, DECSLE, DECRQLP, DECLRP, DECLBD, and locator DSR. DEC shipped two locator devices on
one port — the VSXXX-AA mouse and the VSXXX-AB graphics tablet — which is the same
"one port, several device types" shape the printer port already has.

The locator is *not* peripheral #2, though: the hardware on the far end is the user's own
hand, so it is a device plus a port and leaves `peripherals/` empty. `LOCATOR_PORT` is the
option, and it is the case that proved the tier model generalises past the printer — because
DECELR, DECSLE, DECRQLP and DECEFR are **control functions, not modes**. An option therefore
carries two kinds of capability: `modes`, the mode specs it adds to the repertoire, and
`provides`, which gates whether a device registers its handlers at all.

That distinction buys a faithful three-way that a single flag could not express:

| | DECRQLP answers |
| :--- | :--- |
| no locator port (VT100, linux, tmux) | *nothing* — the sequence is not recognised |
| port fitted, no device or not enabled | `CSI 0 & w` — locator unavailable |
| port fitted, locator enabled | `CSI Pe ; Pb ; Pr ; Pc ; Pp & w` |

The **host line** is the printer's tiers applied to the other cable. `VT510_COMM_PORTS` is
the option: it contributes DECXRLM, DECMCM and DECHDPXM (modes 73, 99 and 103) and provides
the host line's settings, which DECSCS, DECSFC, DECSPP, DECSCP and DECSTRL set when they
name the comm port rather than the printer (`devices/comm.py` routes each to its port). The
terminal holds the line as a `SerialLine` whatever is on the cable, and the host port offers
it to a connection that has `configure_line()`: a serial port could apply it, and a PTY,
which has no modem, has nothing to apply.

## Printers, for the record

The axes that have architectural consequences:

- **Language** — DEC PPL and IBM PPDS are implemented, one decoder module each under
  `peripherals/printer/languages/`, with CRM (control representation) as a third. A decoder
  decides what a byte means; the machine does it. The machine is two parts:

  - the **mechanism** (`mechanism.py`): what the printer is set to, as one frozen
    `PrinterSettings` value — rendition, direction, autowrap, spacing, character sets — and
    the memory for downloaded characters;
  - the **carriage** (`carriage.py`): the print head, the paper under it, and the layout the
    language programs around them — margins, pitch, form length, tab stops. It puts text,
    control tokens and bit images on the page and announces what it does that paper does not
    show (bell, page eject, print strokes).

  A parser calls the carriage's methods directly (`set_horizontal_pitch`,
  `horizontal_absolute`, `feed`, `bell`), and `virtual.py` keeps only the cable end, the
  status reports and the mechanical events. Adding Epson ESC/P, HP PCL or PostScript means a
  new parser module that drives the same mechanism and carriage, not another branch in a
  shared feed loop.

  The settings are what make the language switch honest: DECIPEM (mode 58) parks the value
  and the DEC layout, hands the stream to the PPDS decoder, and gives both back on the way
  out, because they belong to the machine rather than to whichever language is driving it.
- **Connection** — serial EIA (RS232/RS423, 300/1200/2400/9600 baud on the VT aux port) or
  Centronics parallel. Modelled by `PrinterPortSelection`.
- **Graphics** — the LA50 prints sixels (LA50 Printer Programmer Reference Manual,
  EK-0LA50-RM-002, pages 44-47). `ESC P q` enters graphic mode, ignoring any digits before the
  `q`, and ST leaves it, putting the head's position and pitch back. A sixel is the head's top
  six dots (of nine), 72 to the inch vertically and 144 or 180 horizontally, set by a switch
  (SW1-5: a 2 to 1 or 2½ to 1 aspect ratio). `-` feeds the paper 1/12 inch, `$` returns to where
  the first sixel was printed, `!` repeats up to 65535 times, and a sixel past the right edge
  starts a new graphic line. Raster attributes (`"`) are not in that manual. The LN03 has
  sixels too, with the DCS parameters choosing the grid (EK-0LN03-RM-002, chapter 6). Not yet
  modelled, and the gate for VT340 graphics printing.
- **Some printers are terminals.** The LA36 and LA120 DECwriter are hardcopy *terminals*: a
  machine whose video memory is paper. `HardcopyTerminal` (in `peripherals/printer`, since it
  is a printer) plugs a `VirtualPrinter` into the host line through a `HostPort`, exactly where
  a board would go: the host's output prints, the printer's reports (the LA120 identifies as
  `CSI ? 2 c`) answer the host, and the keyboard transmits, printing what is typed only under
  local echo. The page store is its video.

Terminal side: effectively every real DEC terminal had a printer port (VT100 with the EIA
auxiliary port, VT102 onward as standard, through the VT510). No software emulator has one
except xterm's print-to-pipe fiction, which is why `xterm` carries media copy without
configuration and linux/screen/tmux/urxvt/gnome/kitty carry no printer at all.

## Unverified

Recorded so nobody mistakes inference for research:

- **DEC PPL levels.** `GENERIC_DEC_PPL2_PRINTER` asserts level 2. The LA50 reference names no
  level; the LA75 and LN03 references have not been checked.
- **Proportional spacing** (DECPSP, mode 27; IBM `ESC P`). The carriage sets each letter in its
  own width, but no DEC or IBM width table was to hand, so the face is a model of one: thin
  letters and the space take half a cell, the rest a whole one.
- **Pitch select mode** (DECPSM, mode 29). Modelled as "the font decides the pitch": DECSHORP's
  pitch is refused while it is set, and the one face modelled is 10 pitch. The LN03 and LA75
  references (EK-0LN03-RM-002, EK-0LA75-RM-002) should settle what the mode really does.
- **Print direction** (DECUPM, mode 41; IBM `ESC U`). Modelled as a bidirectional head printing
  on its way back and a unidirectional one always printing left to right. The LA50 chapter of
  the Terminals & Printers Handbook confirms the bidirectional, shortest-distance printhead;
  the unidirectional mode's exact behaviour is not documented there.

## References

- [Terminals & Printers Handbook, ch. 7](https://vt100.net/docs/tp83/chapter7.html) — VT aux port
- [ch. 12](https://vt100.net/docs/tp83/chapter12.html) — LA50
- [ch. 14](https://vt100.net/docs/tp83/chapter14.html) — LA120 DECwriter III
- [VT330/VT340 Programmer Reference, ch. 15](https://vt100.net/docs/vt3xx-gp/chapter15.html) — locator devices
- [DEC private control sequences](https://vt100.net/emu/ctrlseq_dec.html)
