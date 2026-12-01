# CLAUDE.md

bittty is a terminal emulator written as a model of the hardware: a **board** with
**devices** plugged into it, **ports** to the outside world, and a **terminal** (the chrome)
a human looks at. It is also an education project: the code and `docs/` should teach how
ttys worked, so each fact lives in one obvious place.

## Commands

```bash
make dev                    # install and prepare
make test                   # run the tests
make perf                   # parser benchmarks (tests/performance)
pre-commit run --all-files  # lint and format (ruff)
```

`make docs` publishes to bitplane.net. It is not a build step.

## Where things are

- The vocabulary, below. Read it before naming anything.
- `docs/DEC_private.md`: the mode inventory, generated from the `ModeSpec`s in
  `devices/modes.py` and the models' repertoires. Edit those, then run
  `python -m bittty.mode_table`. A test fails when the doc is stale.
- `docs/peripherals.md`: options, configuration and connections, and the virtual printer.
- Core never imports `bittty.peripherals`. `tests/unit/test_peripheral_boundary.py` enforces it.

## Rules

- Zen of Python. Branches sparingly. Branches at boundaries are fine.
- Guards belong at trust boundaries (the child's bytes, the chrome's input, files). Don't
  defend against our own code.
- A feature exists when a test shows its observable behaviour. A stored flag is not a
  feature: give it behaviour or remove it.
- For a bug, write the failing test first.
- No mocks or monkeypatched methods. Use real objects: `MemoryConnection` for the host wire,
  `tests/unit/helpers.Recorder` for present events, a real `os.openpty()` for ttys.
  `setenv` is fine.
- No compat aliases. The public API may break. Downstream projects (textual-tty, plansi,
  textual-asciinema, tvmux, ansi-stdio) are released alongside, so list breaking changes.
- Keep the parser's hot paths fast (`print_text`, memoized CSI dispatch). Run `make perf`
  before and after touching them.
- When behaviour is in doubt, check the real thing. xterm 407 is installed and runs
  headless under `xvfb-run`; use it to investigate, then commit what it did as a fixture.
  Tests never depend on an external binary.
- Imports at module level. Python 3.10+. Line length 120. pytest functional style.
- Don't guess. Read the code, the docs, or the sources in `.venv`.
- Propose simplifications when you see the code drifting toward spaghetti.

## Vocabulary

| Term | Means | Never means |
|---|---|---|
| board | the emulator machine | the chrome |
| device | a card in the terminal | something you plug in |
| peripheral | a simulation of what's on the far end of a cable | a device |
| terminal | the chrome a human looks at | the emulator core |
| video | the cell-grid memory (pages) | — |
| blitter | the device that writes video | a renderer |
| model | the model number (XTERM, VT220) | MVC-model |
| renderer | chrome-side output production | anything board-side |
| connection | a cable implementation (PTY, pipe, socket, stream) | — |
| port | a full-duplex jack on the board | — |

- "display" survives only in `DisplayPort`, the video-connector pun.
- "frontend" and "backend" are not used: say the chrome and the board.
- `bittty.Terminal` is deliberately not exported at top level; import chrome classes from
  `bittty.terminals`.
