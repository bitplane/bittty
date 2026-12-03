"""Focus events (1004), synchronized output (2026), left/right margins (69 + DECSLRM),
XTVERSION, the SGR/colour stacks, and DECBI/DECFI."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, KITTY, XTERM


def _term(width=10, height=4):
    board = Board(width=width, height=height)
    transport = MemoryConnection()
    board.host.attach(transport)
    return board, board.parser, transport


def _sent(t):
    return "".join(t.data)


def _line(board, y=0):
    return board.blitter.current_page.get_line_text(y).rstrip()


# --- focus events (mode 1004) --- #


def test_focus_events_only_report_when_enabled():
    board, parser, transport = _term()
    board.display.set_focus(True)  # disabled by default -> nothing
    assert _sent(transport) == ""
    parser.feed("\x1b[?1004h")  # enable focus reporting
    board.display.set_focus(True)
    board.display.set_focus(False)
    assert _sent(transport) == "\x1b[I\x1b[O"


# --- synchronized output (mode 2026) --- #


def test_synchronized_output_flag_tracks_mode_2026():
    board, parser, _ = _term()
    assert board.modes.synchronized_output is False
    parser.feed("\x1b[?2026h")
    assert board.modes.synchronized_output is True
    parser.feed("\x1b[?2026l")
    assert board.modes.synchronized_output is False


def test_synchronized_output_reports_supported():
    _, parser, transport = _term()
    parser.feed("\x1b[?2026$p")
    assert transport.data[-1] == "\x1b[?2026;2$y"


# --- left/right margins (mode 69 DECLRMM + DECSLRM) --- #


def test_decslrm_needs_margin_mode_else_saves_cursor():
    board, parser, _ = _term()
    # Without DECLRMM, CSI Pl;Pr s is SCOSC (save cursor), not a margin set.
    board.cursor.set_position(3, 2)
    parser.feed("\x1b[2;6s")
    assert board.blitter.left_margin == 0  # unchanged
    board.cursor.set_position(0, 0)
    parser.feed("\x1b[u")  # restore -> the saved (3, 2)
    assert (board.cursor.x, board.cursor.y) == (3, 2)


def test_decslrm_sets_margins_when_mode_enabled():
    board, parser, _ = _term()
    parser.feed("\x1b[?69h")  # DECLRMM on
    parser.feed("\x1b[3;7s")  # margins to columns 3..7 (0-based 2..6)
    assert (board.blitter.left_margin, board.blitter.right_margin) == (2, 6)


def test_bare_csi_s_resets_margins_when_mode_enabled():
    """With DECLRMM on, CSI s is DECSLRM with default margins, not SCOSC (xterm ctlseqs)."""
    board, parser, _ = _term()
    parser.feed("\x1b[?69h\x1b[3;7s")
    board.cursor.set_position(3, 2)
    parser.feed("\x1b[s")  # full width again, cursor homed
    assert (board.blitter.left_margin, board.blitter.right_margin) == (0, 9)
    assert (board.cursor.x, board.cursor.y) == (0, 0)
    board.cursor.set_position(5, 1)
    parser.feed("\x1b[u")  # nothing was saved: restore goes to the power-on home
    assert (board.cursor.x, board.cursor.y) == (0, 0)


def test_disabling_declrmm_resets_margins():
    board, parser, _ = _term()
    parser.feed("\x1b[?69h\x1b[3;7s")
    parser.feed("\x1b[?69l")  # disabling DECLRMM restores full width
    assert (board.blitter.left_margin, board.blitter.right_margin) == (0, 9)


def test_declrmm_reports_supported():
    _, parser, transport = _term()
    parser.feed("\x1b[?69$p")
    assert transport.data[-1] == "\x1b[?69;2$y"


def test_sl_pans_within_the_left_right_margins():
    board, parser, _ = _term()
    board.blitter.current_page.set(0, 0, "ABCDEFGHIJ")
    parser.feed("\x1b[?69h\x1b[3;6s")  # margins columns 3..6 (indices 2..5): C D E F
    parser.feed("\x1b[1 @")  # SL 1 — only cols 2..5 pan left: C D E F -> D E F <blank>
    assert _line(board) == "ABDEF GHIJ"  # index 5 blanked, cols outside margins untouched


# --- XTVERSION --- #


def test_xtversion_reports_name_and_version():
    board, parser, transport = _term()
    parser.feed("\x1b[>0q")
    reply = _sent(transport)
    assert reply.startswith("\x1bP>|bittty(") and reply.endswith("\x1b\\")


# --- SGR / colour stacks --- #


def test_xtpush_xtpop_sgr_restores_attributes():
    board, parser, _ = _term()
    parser.feed("\x1b[1;31m")  # bold red
    parser.feed("\x1b[#{")  # XTPUSHSGR
    parser.feed("\x1b[0m\x1b[34m")  # reset then blue
    parser.feed("\x1b[#}")  # XTPOPSGR -> back to bold red
    style = board.style.current
    assert style.bold is True
    assert style.fg is not None and style.fg.value == 1


def test_xtpush_xtpop_colors_restores_palette():
    board, parser, _ = _term()
    before = board.palette.colors[1]
    parser.feed("\x1b[#P")  # XTPUSHCOLORS
    parser.feed("\x1b]4;1;rgb:0102/0304/0506\x07")  # change palette entry 1
    assert board.palette.colors[1] != before
    parser.feed("\x1b[#Q")  # XTPOPCOLORS
    assert board.palette.colors[1] == before


def test_sgr_pushes_past_ten_are_counted_but_not_kept():
    """xterm 407 (xtermPushSGR): the eleventh push is counted and its pop restores nothing."""
    board, parser, _ = _term()
    for n in range(12):
        parser.feed(f"\x1b[38;5;{n}m\x1b[#{{")  # set colour n, push it
    parser.feed("\x1b[38;5;99m\x1b[#}\x1b[#}")  # the twelfth and eleventh pops
    assert board.style.current.fg.value == 99
    parser.feed("\x1b[#}")  # the tenth restores the tenth push
    assert board.style.current.fg.value == 9
    for _ in range(10):
        parser.feed("\x1b[#}")  # down to the first, and then nothing
    assert board.style.current.fg.value == 0


@pytest.mark.parametrize(
    ("pushed", "kept"),
    [
        ("1", {"bold"}),  # each item is the SGR that sets it
        ("2;3", {"dim", "italic"}),
        ("4", {"underline"}),
        ("21", set()),  # the double underline, which xterm keeps apart from the others
        ("5;7;8;9", {"blink", "reverse", "conceal", "strike"}),
        ("30", {"fg"}),
        ("10", {"fg"}),  # the old numbers for the colours
        ("31;11", {"bg"}),
        ("6", set()),  # not one of xterm's
        (";", set()),  # empty items, which are 0
    ],
)
def test_xtpushsgr_with_items_restores_only_those(pushed, kept):
    board, parser, _ = _term()
    every = {"bold", "dim", "italic", "underline", "blink", "reverse", "conceal", "strike", "fg", "bg"}
    parser.feed(f"\x1b[1;2;3;4;5;7;8;9;31;42m\x1b[{pushed}#{{\x1b[0m\x1b[#}}")
    style = board.style.current
    assert {name for name in every if getattr(style, name) is not None} == kept


@pytest.mark.parametrize(
    ("sgr", "pushed", "underline"),
    [
        ("21", "21", "double"),
        ("4", "4", "single"),
        ("4:3", "4", "curly"),
        ("4", "21", None),  # xterm 407, captured: a single underline is not 21's
        ("21", "4", None),  # nor a double one 4's
    ],
)
def test_xtpushsgr_keeps_the_double_underline_apart(sgr, pushed, underline):
    board, parser, _ = _term()
    parser.feed(f"\x1b[{sgr};31m\x1b[{pushed}#{{\x1b[0m\x1b[#}}")
    style = board.style.current
    assert (style.underline_style or "single" if style.underline else None) == underline


def test_xtpopsgr_takes_away_an_underline_of_the_kind_pushed():
    board, parser, _ = _term()
    parser.feed("\x1b[4#{\x1b[21m\x1b[#}")
    assert board.style.current.underline_style == "double"
    parser.feed("\x1b[21#{\x1b[0;21m\x1b[#}")
    assert board.style.current.underline_style == "double"
    parser.feed("\x1b[0m\x1b[21#{\x1b[21m\x1b[#}")
    assert not board.style.current.underline


def test_xtpopsgr_leaves_the_protection_and_the_link():
    """xterm's pop restores the SGR attributes alone; DECSCA and OSC 8 are not among them."""
    board, parser, _ = _term()
    parser.feed('\x1b[#{\x1b[1"q\x1b]8;;http://x\x07\x1b[#}')
    assert board.style.current.protected is True and board.style.current.hyperlink == "http://x"


@pytest.mark.parametrize(("push", "pop"), [("p", "q"), ("{", "}")])
def test_csi_hash_p_and_q_push_and_pop_sgr(push, pop):
    board, parser, _ = _term()
    parser.feed(f"\x1b[1m\x1b[#{push}\x1b[0m\x1b[#{pop}")
    assert board.style.current.bold is True


def test_colour_pushes_past_ten_are_dropped():
    """xterm 407 (xtermPushColors): with ten saved, another push does nothing."""
    board, parser, _ = _term()
    saved = []
    for n in range(12):
        parser.feed(f"\x1b]4;1;#0000{n:02x}\x07")  # recolour palette entry 1
        saved.append(board.palette.colors[1])
        parser.feed("\x1b[#P")
    parser.feed("\x1b[#Q")
    assert board.palette.colors[1] == saved[9]
    for _ in range(10):
        parser.feed("\x1b[#Q")
    assert board.palette.colors[1] == saved[0]


def test_colours_go_in_numbered_slots_and_stay_there():
    """XTPUSHCOLORS Pm puts the palette in slot Pm (1-10) and makes the stack that deep; XTPOPCOLORS
    Pm takes it back from there, as often as asked."""
    board, parser, _ = _term()
    parser.feed("\x1b]4;1;#010101\x07\x1b[3#P\x1b]4;1;#020202\x07\x1b[3#Q")
    assert board.palette.colors[1] == (1, 1, 1)
    parser.feed("\x1b]4;1;#020202\x07\x1b[3#Q")
    assert board.palette.colors[1] == (1, 1, 1)


@pytest.mark.parametrize(
    ("sequence", "report"),
    [
        ("", "\x1b[?0;0#Q"),  # the depth, and the deepest it has been
        ("\x1b[#P\x1b[#P\x1b[#Q", "\x1b[?1;2#Q"),
        ("\x1b[5#P", "\x1b[?5;0#Q"),  # a slot sets the depth, but not the deepest
        ("\x1b[5#P\x1b[#P", "\x1b[?6;6#Q"),
        ("\x1b[2#P\x1b[2#Q", "\x1b[?1;0#Q"),  # popping a slot leaves the depth below it
    ],
)
def test_xtreportcolors_reports_the_colour_stack(sequence, report):
    board, parser, transport = _term()
    parser.feed(sequence + "\x1b[#R")
    assert _sent(transport) == report


# --- DECBI / DECFI --- #


def test_decfi_moves_right_but_stops_at_page_border():
    board, parser, _ = _term()
    board.cursor.set_position(4, 0)
    parser.feed("\x1b9")  # DECFI below the right margin -> just move right
    assert board.cursor.x == 5
    board.blitter.current_page.set(0, 0, "ABCDEFGHIJ")
    board.cursor.set_position(9, 0)
    parser.feed("\x1b9")  # the physical page border takes precedence over the margin
    assert _line(board) == "ABCDEFGHIJ"


def test_decbi_moves_left_but_stops_at_page_border():
    board, parser, _ = _term()
    board.cursor.set_position(3, 0)
    parser.feed("\x1b6")  # DECBI: not at left margin -> move left
    assert board.cursor.x == 2
    board.blitter.current_page.set(0, 0, "ABCDEFGHIJ")
    board.cursor.set_position(0, 0)
    parser.feed("\x1b6")  # the physical page border takes precedence over the margin
    assert _line(board) == "ABCDEFGHIJ"


@pytest.mark.parametrize("model", [KITTY, BITTTY])
def test_dcs_equals_one_and_two_s_begin_and_end_synchronized_output(model):
    """iTerm2's form of mode 2026, which kitty takes (vt-parser.c: pending mode)."""
    board = Board(width=10, height=4, model=model)
    board.feed_host_data(b"\x1bP=1s\x1b\\")
    assert board.modes.synchronized_output
    board.feed_host_data(b"\x1bP=2s\x1b\\")
    assert not board.modes.synchronized_output


def test_dcs_synchronized_output_is_not_xterms():
    board = Board(width=10, height=4, model=XTERM)
    board.feed_host_data(b"\x1bP=1s\x1b\\")
    assert not board.modes.synchronized_output
