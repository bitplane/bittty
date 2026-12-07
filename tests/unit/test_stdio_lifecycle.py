"""StdioTerminal's lifecycle, on a real PTY: raw mode, probe, run loop, teardown.

The outer terminal is played by this test: sys.stdin becomes the slave side of a
real pseudo-terminal, the probe's DA1-terminated handshake is answered with
canned replies (so it returns immediately, no timeout), and keystrokes are typed
through the master exactly as a terminal emulator would deliver them.
"""

import asyncio
import os
import sys

import pytest

from bittty import MemoryConnection
from bittty.terminals import StdioTerminal

termios = pytest.importorskip("termios", reason="the lifecycle runs on a real Unix pty")

# What a cooperative outer terminal answers to PROBE_QUERY, in reply order:
# CPR pairs measuring ambiguous width (1) and grapheme width (2), background
# colour, cell and window pixel sizes, mode 2027 reset (mutable), and the
# Primary DA reply that terminates the handshake.
_PROBE_REPLIES = (
    b"\033[1;1R\033[1;2R"
    b"\033[1;1R\033[1;3R"
    b"\033]11;rgb:1111/2222/3333\007"
    b"\033[6;20;10t"
    b"\033[4;480;800t"
    b"\033[?2027;2$y"
    b"\033[?62;1c"
)


class _PtyStdin:
    """Swap sys.stdin for the slave side of a real pseudo-terminal."""

    def __init__(self):
        self.master, self.slave = os.openpty()
        self._old_stdin = sys.stdin
        sys.stdin = os.fdopen(self.slave, "rb", buffering=0, closefd=False)

    def close(self):
        sys.stdin = self._old_stdin
        os.close(self.slave)
        os.close(self.master)


def test_run_loop_end_to_end_on_a_real_pty(capsys):
    """Setup, shell, keystrokes, render, exit, restore — the whole life.

    The probe cannot be answered here: run() calls setup and probe
    synchronously, so no task on this loop runs until they finish — the probe
    times out exactly as under a real terminal that answers nothing. The
    answered-probe path has its own test below.
    """
    stdin = _PtyStdin()
    try:
        term = StdioTerminal()
        term.board.command = "/bin/sh"  # hermetic: not the developer's login shell

        async def outer_terminal_user():
            while term.board.process is None:  # setup + probe done, shell spawned
                await asyncio.sleep(0.01)
            os.write(stdin.master, b"echo MARKER\r")
            while "MARKER" not in term.board.capture_text():  # round-tripped
                await asyncio.sleep(0.01)
            os.write(stdin.master, b"exit\r")

        async def main():
            await asyncio.gather(term.run(), outer_terminal_user())

        asyncio.run(asyncio.wait_for(main(), timeout=10))
    finally:
        stdin.close()

    # Raw mode really engaged on the tty and was really restored.
    assert term.old_termios is not None
    assert term.host_grapheme_mutable is False  # nobody answered the probe

    out = capsys.readouterr().out
    assert "\033[?1004h" in out  # setup asked the host for focus reports
    assert "MARKER" in out  # the child's output was rendered
    assert "\033[?1004l" in out and "\033[0q" in out  # teardown restored the host
    assert term.board.process is None  # cleanup reaped the child
    assert term.running is False


def test_probe_parses_a_cooperative_terminals_replies(capsys):
    """The DA1-terminated handshake, answered like a real terminal would.

    The slave is put in raw mode first (setup_terminal's job in real life), so
    the pre-buffered replies survive to be read — in canonical mode they would
    sit unread in the line buffer.
    """
    import tty

    stdin = _PtyStdin()
    try:
        tty.setraw(stdin.slave)
        os.write(stdin.master, _PROBE_REPLIES)
        term = StdioTerminal()
        term.probe_capabilities()
    finally:
        stdin.close()

    assert term.initial_ambiguous_width == 1
    assert term.host_grapheme_mutable is True
    assert term.initial_grapheme_clustering is False  # 2027;2 = reset
    assert term.board.caps.cell_px == (10, 20)
    assert "\033[c" in capsys.readouterr().out  # the DA query went out


def test_keyboard_probe_preserves_input_and_restores_its_stack(capsys):
    import tty

    stdin = _PtyStdin()
    try:
        tty.setraw(stdin.slave)
        # Typing arrives interleaved with replies; a UTF-8 codepoint straddles
        # the boundary between the startup probe and the normal read loop.
        os.write(stdin.master, b"typed" + _PROBE_REPLIES.removesuffix(b"\x1b[?62;1c") + b"\x1b[?5u\x1b[?62;1c\xf0\x9f")
        term = StdioTerminal()
        term.probe_capabilities()
        assert term.host_keyboard_pushed
        assert term.host_keyboard_flags == 5
        connection = MemoryConnection()
        term.board.host.attach(connection)
        term.handle_input(term.startup_input)
        term.handle_input(b"\x99\x82\x1b[?31u\x1b[97;5u\x1b[97;5:3u")
        assert "".join(connection.data) == "typed🙂\x01"
        term.restore_terminal()
        term.restore_terminal()
    finally:
        stdin.close()
    out = capsys.readouterr().out
    assert out.count("\x1b[>31u") == 1
    assert out.count("\x1b[<u") == 1


def test_input_loop_stops_on_stdin_eof():
    """A closed stdin (read returns empty) ends the loop rather than spinning."""
    read_fd, write_fd = os.pipe()
    old_stdin = sys.stdin
    sys.stdin = os.fdopen(read_fd, "rb", buffering=0, closefd=False)
    try:
        term = StdioTerminal()
        os.close(write_fd)  # EOF pending on first read
        asyncio.run(asyncio.wait_for(term.input_loop(), timeout=5))
        assert term.running is False
    finally:
        sys.stdin = old_stdin
        os.close(read_fd)


class FaultyKeys(StdioTerminal):
    """A chrome that fails on the first key it is given, as one with a bug would."""

    def __init__(self):
        super().__init__()
        self.keys = []

    def handle_input(self, data):
        self.keys.append(data)
        if len(self.keys) == 1:
            raise RuntimeError(data)


def test_input_loop_reads_on_after_a_key_fails():
    """A key that fails is the chrome's bug: the keyboard stays live, as a terminal's would."""
    read_fd, write_fd = os.pipe()
    old_stdin = sys.stdin
    sys.stdin = os.fdopen(read_fd, "rb", buffering=0, closefd=False)
    try:
        term = FaultyKeys()

        async def type_two_keys():
            loop = asyncio.create_task(term.input_loop())
            os.write(write_fd, b"a")
            while len(term.keys) < 1:
                await asyncio.sleep(0.01)
            os.write(write_fd, b"b")
            os.close(write_fd)
            await loop

        asyncio.run(asyncio.wait_for(type_two_keys(), timeout=5))
        assert term.keys[:2] == [b"a", b"b"]  # then the end of input flushes
    finally:
        sys.stdin = old_stdin
        os.close(read_fd)


def test_real_input_loop_decodes_fragmented_keys_and_utf8(capsys):
    import tty

    stdin = _PtyStdin()
    try:
        tty.setraw(stdin.slave)
        term = StdioTerminal()
        term.host_keyboard_flags = 31
        connection = MemoryConnection()
        term.board.host.attach(connection)
        term.board.parser.feed("\x1b[=31u")

        async def type_keys():
            for chunk in (b"\x1b", b"[97;1:2;97u", b"\xf0\x9f", b"\x99\x82"):
                os.write(stdin.master, chunk)
                await asyncio.sleep(0.03)  # at least one idle tick between fragments
            term.running = False

        async def main():
            await asyncio.gather(term.input_loop(), type_keys())

        asyncio.run(asyncio.wait_for(main(), timeout=5))
        assert "".join(connection.data) == "\x1b[97;1:2;97u\x1b[0;;128578u"
    finally:
        stdin.close()


def test_setup_without_a_tty_degrades_gracefully(capsys):
    """No tty on stdin: raw mode is skipped, the setup sequence still goes out."""
    term = StdioTerminal()
    term.setup_terminal()  # pytest's stdin has no usable fileno
    assert term.old_termios is None
    assert "\033[?1004h" in capsys.readouterr().out


def test_probe_without_a_tty_yields_env_caps_only():
    """fd-less probe: no queries written, grapheme mode unknown, not mutable."""
    term = StdioTerminal()
    term.probe_capabilities()
    assert term.host_grapheme_mutable is False
    assert term.initial_grapheme_clustering is None


def test_windows_shell_fallbacks_name_a_known_shell():
    term = StdioTerminal()
    term.is_windows = True
    assert term.get_default_shell() in ("pwsh", "powershell", "cmd")


def test_unix_shell_falls_back_when_env_shell_is_bogus(monkeypatch):
    term = StdioTerminal()
    monkeypatch.setenv("SHELL", "/nonexistent/shell")
    shell = term.get_default_shell()
    assert shell != "/nonexistent/shell"
    assert os.path.exists(shell) or shell == "sh"


def test_keyboard_indicator_leds_mirror_via_decll(capsys):
    term = StdioTerminal()
    term.on_keyboard_indicator(True, False, True)
    assert capsys.readouterr().out == "\033[0q\033[1q\033[3q"
    term.on_keyboard_indicator(False, False, False)
    assert capsys.readouterr().out == "\033[0q"


def test_repeated_mouse_capture_mode_is_not_reenabled(capsys):
    term = StdioTerminal()
    term.on_mouse_capture("basic")
    capsys.readouterr()
    term.on_mouse_capture("basic")  # same mode again: nothing to do
    assert capsys.readouterr().out == ""


def test_malformed_sgr_mouse_report_is_not_intercepted():
    term = StdioTerminal()
    assert term.handle_sgr_mouse_sequence("\033[<a;b;cM") is False


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("\033[<8;2;3M", "\033[<8;2;3M"),  # meta press, re-encoded as it came
        ("\033[<32;4;5M", "\033[<35;4;5M"),  # motion with no button held: a move, not a press
    ],
)
def test_sgr_mouse_meta_and_motion_decode(sequence, expected):
    term = StdioTerminal()
    wire = MemoryConnection()
    term.board.host.attach(wire)
    term.board.parser.feed("\x1b[?1003h\x1b[?1006h")  # any-motion tracking, SGR reports
    assert term.handle_sgr_mouse_sequence(sequence) is True
    assert wire.data == [expected]
