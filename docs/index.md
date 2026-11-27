# bittty

A pure Python terminal emulator library. `Board` is an embeddable, headless
emulator core; the demo and `textual-tty` provide terminals (the chrome).

It was written as an alternative to `pyte`, and currently does not have a
graphical front-end.

## Demo

Run the standalone demo:

```bash
python ./demo/terminal.py
```

Or use the textual demo to see it in a TUI:

```bash
uvx textual-tty
```

## Links

* [🏠 home](https://bitplane.net/dev/python/bittty)
  * [📖 pydoc](https://bitplane.net/dev/python/bittty/pydoc)
  * [🚦 terminal mode support](https://bitplane.net/dev/python/bittty/DEC_private.html)
* [🐍 pypi](https://pypi.org/project/bittty)
* [🐱 github](https://github.com/bitplane/bittty)

## License

WTFPL with one additional clause

1. Don't blame me

Do wtf you want, but don't blame me when it rips a hole in your trousers.

## Known limitations

- Under S8C1T (or DECSCL selecting 8-bit controls) replies are sent as 8-bit C1, but keys still go 7-bit; xterm 407 sends cursor and function keys as 8-bit too (Up as 0x9B A).
- Printer pages retain DEC PPL and IBM PPDS text, packed bit images, downloaded glyphs, forms, reports, status, and untimed mechanical events; DEC graphics and real-time mechanism simulation remain unsupported.
