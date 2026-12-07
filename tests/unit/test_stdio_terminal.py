"""StdioTerminal — the reference terminal, tested without a real tty except where the probe needs one.

Construction allocates no PTY and spawns no process (that happens in start_process),
so these exercise the composition and the Display hooks in isolation.
"""

import os
import shutil
import sys
import tty

from bittty import Board, MemoryConnection, TerminalCaps
from bittty.model import LINUX
from bittty.parser import Parser
from bittty.style import Color, Style
from bittty.terminals import StdioTerminal, Terminal
from bittty.video import render_cells
from bittty.terminals.probe import PROBE_QUERY


def test_is_a_terminal_composing_a_board():
    display = StdioTerminal()
    assert isinstance(display, Terminal)
    assert display.board is not None
    assert display.board.display.connected is True  # attached itself
    assert display.board.host.connection is None  # no PTY until start_process


def test_on_mouse_capture_mirrors_onto_the_host(capsys):
    display = StdioTerminal()
    display.on_mouse_capture("basic")
    assert "\033[?1000h\033[?1006h" in capsys.readouterr().out
    assert display.host_mouse_mode == "basic"

    display.on_mouse_capture("any")
    out = capsys.readouterr().out
    assert "\033[?1003h\033[?1006h" in out  # switched up to any-motion
    assert display.host_mouse_mode == "any"

    display.on_mouse_capture("off")
    assert "\033[?1000l" in capsys.readouterr().out  # disabled
    assert display.host_mouse_mode is None


def test_mouse_capture_flows_from_the_parser_through_the_seam(capsys):
    display = StdioTerminal()
    parser = Parser(display.board)
    parser.feed("\x1b[?1000h")  # child turns on mouse tracking
    # the modes device emits MouseCaptureChanged -> on_mouse_capture -> host enable printed
    assert "\033[?1000h\033[?1006h" in capsys.readouterr().out
    assert display.host_mouse_mode == "basic"


def test_alternate_scroll_captures_mouse_only_while_alt_screen_is_active(capsys):
    display = StdioTerminal()

    display.board.parser.feed("\x1b[?1007h")
    assert capsys.readouterr().out == ""

    display.board.parser.feed("\x1b[?1049h")
    assert "\033[?1000h\033[?1006h" in capsys.readouterr().out
    assert display.host_mouse_mode == "basic"

    display.board.parser.feed("\x1b[?1049l")
    assert "\033[?1000l" in capsys.readouterr().out
    assert display.host_mouse_mode is None


def test_on_bell_and_on_title(capsys):
    display = StdioTerminal()
    display.on_bell()
    assert "\a" in capsys.readouterr().out
    display.on_title("my title", "my title")
    assert "\033]2;my title\007" in capsys.readouterr().out


def test_reverse_screen_and_cursor_blink_are_mirrored(capsys):
    display = StdioTerminal()

    display.on_reverse_screen(True)
    display.on_reverse_screen(False)
    display.on_cursor_blink(True)
    display.on_cursor_blink(False)

    assert capsys.readouterr().out == "\033[?5h\033[?5l\033[?12h\033[?12l"


def test_reverse_screen_and_cursor_blink_flow_through_the_seam(capsys):
    display = StdioTerminal()

    display.board.parser.feed("\x1b[?5h\x1b[?12h")

    assert capsys.readouterr().out == "\033[?5h\033[?12h"


def test_ambiguous_width_mode_is_mirrored_and_deduplicated(capsys):
    display = StdioTerminal()
    display.on_ambiguous_width(2)
    display.on_ambiguous_width(2)
    display.on_ambiguous_width(1)

    assert capsys.readouterr().out == "\033[?8840h\033[?8840l"
    assert display.host_ambiguous_width == 1


def test_restore_terminal_restores_initial_ambiguous_width(capsys):
    display = StdioTerminal()
    display.initial_ambiguous_width = 2
    display.host_ambiguous_width = 1
    display.restore_terminal()

    assert "\033[?8840h" in capsys.readouterr().out
    assert display.host_ambiguous_width == 2


def test_grapheme_mode_is_mirrored_and_deduplicated(capsys):
    display = StdioTerminal()
    display.host_grapheme_mutable = True
    display.host_grapheme_clustering = False
    display.on_grapheme_clustering(True)
    display.on_grapheme_clustering(True)
    display.on_grapheme_clustering(False)

    assert capsys.readouterr().out == "\033[?2027h\033[?2027l"
    assert display.host_grapheme_clustering is False


def wired(display):
    """Plug a memory cable into the display's host port: its data is what the child receives."""
    wire = MemoryConnection()
    display.board.host.attach(wire)
    return wire


def test_probe_synchronizes_initially_set_grapheme_mode(monkeypatch, capsys):
    # The outer terminal is a real pty whose only answers are "2027 is set" and DA1.
    master, slave = os.openpty()
    try:
        tty.setraw(slave)
        os.write(master, b"\033[?2027;1$y\033[?62;c")
        monkeypatch.setattr(sys, "stdin", os.fdopen(slave, "rb", buffering=0, closefd=False))
        display = StdioTerminal()

        display.probe_capabilities()
    finally:
        os.close(master)
        os.close(slave)

    assert capsys.readouterr().out == PROBE_QUERY + "\033[?2027l"
    assert display.initial_grapheme_clustering is True
    assert display.host_grapheme_clustering is False
    assert display.board.modes.mode_status(True, 2027) == 2


def test_restore_terminal_restores_initial_grapheme_mode(capsys):
    display = StdioTerminal()
    display.host_grapheme_mutable = True
    display.initial_grapheme_clustering = True
    display.host_grapheme_clustering = False
    display.restore_terminal()

    assert "\033[?2027h" in capsys.readouterr().out
    assert display.host_grapheme_clustering is True


def test_unsupported_grapheme_mode_is_not_mirrored(capsys):
    display = StdioTerminal()
    display.set_caps(TerminalCaps(grapheme_mode="unsupported"))
    display.on_grapheme_clustering(True)

    assert "\033[?2027" not in capsys.readouterr().out
    assert display.board.modes.mode_status(True, 2027) == 0


def test_handle_sgr_mouse_sequence_reinjects():
    display = StdioTerminal()
    wire = wired(display)
    display.board.parser.feed("\x1b[?1000h\x1b[?1006h")  # the child asks for SGR mouse reports

    assert display.handle_sgr_mouse_sequence("\033[<0;10;5M") is True  # left press at (10,5)
    assert wire.data == ["\033[<0;10;5M"]

    assert display.handle_sgr_mouse_sequence("\033[<16;3;4m") is True  # ctrl release
    assert wire.data[1:] == ["\033[<16;3;4m"]

    assert display.handle_sgr_mouse_sequence("garbage") is False  # not a mouse report
    assert len(wire.data) == 2


def test_shell_detection_returns_something():
    display = StdioTerminal()
    assert isinstance(display.get_default_shell(), str)


def test_lone_escape_keypress_is_flushed_next_tick():
    """A bare ESC held by the input parser must reach the child on the idle tick."""
    display = StdioTerminal()
    wire = wired(display)

    display.handle_input("\033")  # could be the start of a sequence: held
    assert wire.data == []

    display.flush_pending_input()  # input loop found nothing more: it was a keypress
    assert wire.data == ["\033"]

    display.flush_pending_input()  # idempotent when empty
    assert wire.data == ["\033"]


def test_control_keystrokes_pass_through():
    """Ctrl+C, Ctrl+X, Ctrl+Z (CAN/SUB) and friends reach the child intact."""
    display = StdioTerminal()
    wire = wired(display)

    for ch in ("\x03", "\x18", "\x1a", "\t", "\r", "\x7f"):
        display.handle_input(ch)
    assert wire.data == ["\x03", "\x18", "\x1a", "\t", "\r", "\x7f"]


def test_unknown_escape_sequences_forward_verbatim():
    """Arrow keys and other host sequences we don't intercept reach the child whole."""
    display = StdioTerminal()
    wire = wired(display)

    display.handle_input("\033[A")  # up arrow, one read
    for ch in "\033[1;5C":  # ctrl+right, dribbled char by char
        display.handle_input(ch)
    assert wire.data == ["\033[A", "\033[1;5C"]


def test_split_mouse_report_still_reassembles():
    """A mouse report split across reads is held and re-injected whole."""
    display = StdioTerminal()
    wire = wired(display)
    display.board.parser.feed("\x1b[?1000h\x1b[?1006h")

    display.handle_input("\033[<0;3;")
    assert wire.data == []
    display.handle_input("4M")
    assert wire.data == ["\033[<0;3;4M"]


def test_host_focus_events_reach_the_board_and_child():
    """CSI I / CSI O from the host set the board's focus register."""
    display = StdioTerminal()
    wire = wired(display)

    display.handle_input("ab\033[Ocd")
    assert display.board.focused is False
    assert display.dirty is True
    assert wire.data == ["ab", "cd"]  # surrounding keystrokes still delivered

    display.handle_input("\033[I")
    assert display.board.focused is True


def test_render_places_the_host_hardware_cursor():
    """The chrome renders the cursor: position + show the host's own cursor."""
    display = StdioTerminal()
    display.board.parser.feed("hello")

    import io
    from contextlib import redirect_stdout

    def render():
        out = io.StringIO()
        with redirect_stdout(out):
            display.render_screen()
        return out.getvalue()

    out = render()
    assert out.endswith("\033[1;6H\033[?25h")  # after "hello", visible
    assert "\033[7m" not in out.split(f"\033[{display.height + 1}H")[0]  # no software cursor

    display.board.parser.feed("\x1b[?25l")  # child hides the cursor (DECTCEM)
    out = render()
    assert "\033[?25h" not in out


def test_handle_resize_tracks_the_outer_terminal():
    """Resize re-reads the venue's size and pushes it down to the board."""
    display = StdioTerminal()
    display.board.resize(5, 5)  # knock the board out of sync
    display.dirty = False
    display.handle_resize()
    assert (display.board.width, display.board.height) == (display.width, display.height)
    assert display.dirty


def test_resize_keeps_a_positive_viewport(monkeypatch):
    display = StdioTerminal()
    display.reserved_rows = 2
    monkeypatch.setenv("COLUMNS", "10")
    monkeypatch.setenv("LINES", "1")  # fewer lines than the chrome reserves
    display.handle_resize()
    assert (display.board.width, display.board.height) == (10, 1)


def test_render_repaints_only_dirty_rows():
    """Generation tracking: unchanged rows are not repainted."""
    display = StdioTerminal()
    display.board.parser.feed("hello\r\nworld")

    import io
    from contextlib import redirect_stdout

    def render():
        out = io.StringIO()
        with redirect_stdout(out):
            display.render_screen()
        return out.getvalue()

    first = render()  # first paint: everything
    assert "\033[1H" in first and "\033[2H" in first

    quiet = render()  # nothing changed: no rows repainted
    assert "\033[1H" not in quiet and "\033[2H" not in quiet

    display.board.parser.feed("\033[2;1HWORLD")  # touches row 1 only
    out = render()
    assert "\033[2H" in out and "\033[1H" not in out


def test_render_scrolls_the_venue_and_paints_only_the_rows_scrolled_in(capsys):
    """Output scrolling the screen scrolls the outer terminal, in a region keeping any chrome still."""
    display = StdioTerminal()
    height = display.height
    display.render_screen()
    display.board.parser.feed(f"\033[{height}Hlast\r\nnew\r\n")
    capsys.readouterr()

    display.render_screen()
    out = capsys.readouterr().out
    assert out.startswith(f"\033[?25l\033[1;{height}r\033[{height}H\n\n\033[r")
    painted = [y for y in range(1, height + 1) if f"\033[{y}H" in out.split("\033[r", 1)[1]]
    assert painted[:2] == [height - 2, height - 1]  # "last" moved up 2; "new" and a blank line came in
    assert set(painted) <= {height - 2, height - 1, height}


def test_render_scrolls_the_venue_down_with_reverse_index(capsys):
    display = StdioTerminal()
    display.render_screen()
    display.board.parser.feed("\033[H\033M\033M\033M")
    capsys.readouterr()

    display.render_screen()
    assert f"\033[1;{display.height}r\033[H\033M\033M\033M\033[r" in capsys.readouterr().out


def test_a_tick_paints_a_changed_screen_no_more_than_frame_rate_times_a_second(capsys):
    display = StdioTerminal()
    display.board.feed_host_data(b"a")
    display.tick(10.0)
    assert "a" in capsys.readouterr().out

    display.board.feed_host_data(b"b")
    display.tick(10.0 + 0.5 / display.frame_rate)
    assert capsys.readouterr().out == ""
    display.tick(10.0 + 1 / display.frame_rate)
    assert "b" in capsys.readouterr().out

    display.tick(20.0)  # nothing changed: nothing painted
    assert capsys.readouterr().out == ""


def test_the_reference_terminal_uses_the_whole_venue(capsys):
    """No status bar, no reserved rows: chrome of its own belongs to a subclass."""
    display = StdioTerminal()
    assert display.reserved_rows == 0

    size = shutil.get_terminal_size()
    assert display.height == size.lines

    display.render_screen()
    out = capsys.readouterr().out
    assert "bittty demo" not in out
    assert "\033[7m" not in out  # nothing painted in reverse video


def test_a_subclass_reserves_rows_and_paints_its_own_chrome(capsys):
    """The seam the demo's status bar uses: rows kept back, plus a paint hook."""

    class Chromed(StdioTerminal):
        reserved_rows = 2

        def draw_chrome(self) -> None:
            print("STATUS", end="")

    display = Chromed()
    size = shutil.get_terminal_size()

    assert display.height == size.lines - 2
    assert display.board.height == display.height  # the board never sees those rows

    display.render_screen()
    assert "STATUS" in capsys.readouterr().out


def _row_with(display, x: int, style: Style) -> str:
    """The first row as the terminal paints it, with the cell at x in style."""
    row = list(display.board.blitter.main_page.grid[0])
    row[x] = (style, row[x][1])
    return "\033[1H" + render_cells(row, display.width)


def test_render_draws_the_linux_soft_cursor_without_the_host_cursor(capsys):
    """CSI ? 17 ; 0 ; 64 c: no cursor of size, and the cell under it red. It moves with the cursor."""
    display = StdioTerminal(Board(model=LINUX))
    display.board.parser.feed("ab\x1b[?17;0;64c")
    display.render_screen()
    out = capsys.readouterr().out
    assert "\033[?25h" not in out
    assert _row_with(display, 2, Style(bg=Color("indexed", 1))) in out

    display.board.parser.feed("\r")
    display.render_screen()
    assert _row_with(display, 0, Style(bg=Color("indexed", 1))) in capsys.readouterr().out


def test_render_shows_the_host_cursor_over_a_linux_soft_cursor_of_a_size(capsys):
    display = StdioTerminal(Board(model=LINUX))
    display.board.parser.feed("ab\x1b[?22;0;64c")
    display.render_screen()
    assert capsys.readouterr().out.endswith("\033[1;3H\033[?25h")


def test_render_gives_the_host_cursor_the_childs_shape(capsys):
    """DECSCUSR is passed on, blink and all, and only when it changes."""
    display = StdioTerminal()
    display.render_screen()
    assert capsys.readouterr().out.endswith("\033[2 q\033[1;1H\033[?25h")  # a steady block
    display.render_screen()
    assert "\033[2 q" not in capsys.readouterr().out
    display.board.parser.feed("\x1b[5 q")
    display.render_screen()
    assert capsys.readouterr().out.endswith("\033[5 q\033[1;1H\033[?25h")  # a blinking bar
    display.board.parser.feed("\x1b[?12l")
    display.render_screen()
    assert capsys.readouterr().out.endswith("\033[6 q\033[1;1H\033[?25h")  # mode 12 stops it blinking


def test_render_gives_the_host_the_nearest_shape_to_a_linux_cursor(capsys):
    display = StdioTerminal(Board(model=LINUX))
    display.board.parser.feed("\x1b[?3c")  # a lower third
    display.render_screen()
    assert capsys.readouterr().out.endswith("\033[4 q\033[1;1H\033[?25h")


def test_restore_terminal_gives_back_the_hosts_own_cursor(capsys):
    display = StdioTerminal()
    display.restore_terminal()
    assert "\033[0 q" not in capsys.readouterr().out  # never shaped
    display.render_screen()
    display.restore_terminal()
    assert "\033[0 q\033[?1004l" in capsys.readouterr().out
