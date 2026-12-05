"""Each model does the controls its terminal does, and nothing for the rest (options.CONTROLS).

From each terminal's source: vt.c, screen 4.9.1's ansi.c, tmux 3.6a's input.c, rxvt-unicode 9.31's
command.C, VTE 0.84's vteseq.cc, kitty 0.40's vt-parser.c, xterm 407's charproc.c and misc.c; and
for the DEC terminals their manuals."""

import pytest

from bittty import Board, MemoryConnection, constants
from bittty.model import (
    BITTTY,
    GNOME,
    KITTY,
    LINUX,
    SCREEN,
    TMUX,
    URXVT,
    VT100,
    VT102,
    VT220,
    VT320,
    VT340,
    VT420,
    VT510,
    XTERM,
)

E, ST, BEL = "\x1b", "\x1b\\", "\x07"
MODELS = (XTERM, BITTTY, KITTY, LINUX, SCREEN, TMUX, URXVT, GNOME, VT100, VT102, VT220, VT320, VT340, VT420, VT510)


def _run(model, text):
    board = Board(width=20, height=4, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(text.encode())
    return board, wire


def _rows(board):
    return [board.blitter.current_page.get_line_text(y).rstrip() for y in range(board.height)]


def _answering(query, *models):
    """Each model with whether it answers the query."""
    return [(model, query, model in models) for model in MODELS]


@pytest.mark.parametrize(
    ("model", "query", "answers"),
    _answering(E + "[>q", XTERM, BITTTY, KITTY, TMUX, GNOME)  # XTVERSION
    + _answering(E + "[4$p", XTERM, BITTTY, KITTY, GNOME, VT320, VT340, VT420, VT510)  # DECRQM, ANSI
    + _answering(E + "[?7$p", XTERM, BITTTY, KITTY, URXVT, GNOME, VT320, VT340, VT420, VT510)  # DECRQM, DEC
    + _answering(E + "P$qm" + ST, XTERM, BITTTY, KITTY, TMUX, GNOME, VT320, VT340, VT420, VT510)  # DECRQSS
    + _answering(E + "[1$w", XTERM, BITTTY, GNOME, VT320, VT340, VT420, VT510)  # DECRQPSR
    + _answering(E + "[1;1;1;1;2;2*y", BITTTY, GNOME, VT420, VT510)  # DECRQCRA
    + _answering(E + "[18t", XTERM, BITTTY, KITTY, TMUX, URXVT, GNOME)  # the text area in characters
    + _answering(E + "[11t", XTERM, BITTTY, SCREEN, URXVT, GNOME)  # iconified or not
    + _answering(E + "[21t", BITTTY, SCREEN, URXVT, GNOME)  # the title
    + _answering(E + "[#R", XTERM, BITTTY, KITTY)  # the colour stack
    + _answering(E + "]4;1;?" + BEL, XTERM, BITTTY, KITTY, TMUX, URXVT, GNOME)
    + _answering(E + "]10;?" + BEL, XTERM, BITTTY, KITTY, TMUX, URXVT, GNOME)
    + _answering(E + "]13;?" + BEL, XTERM, BITTTY, URXVT)
    + _answering(E + "]5;0;?" + BEL, XTERM, BITTTY, GNOME)
    + _answering(E + "]50;?" + BEL, XTERM, BITTTY, URXVT)
    + _answering(E + "]52;c;?" + BEL, BITTTY, KITTY)
    + _answering(E + "[?15n", XTERM, BITTTY, GNOME, VT102, VT220, VT320, VT340, VT420, VT510)  # the printer
    + _answering(E + "Z", XTERM, BITTTY, LINUX, SCREEN, URXVT, VT100, VT102, VT220, VT320, VT340, VT420, VT510),
)
def test_a_model_answers_what_its_terminal_answers(model, query, answers):
    _, wire = _run(model, query)
    assert bool(wire.data) == answers


@pytest.mark.parametrize(
    ("model", "version"),
    [
        (XTERM, "XTerm(407)"),
        (KITTY, "kitty(0.40.0)"),
        (TMUX, "tmux 3.6a"),
        (GNOME, "VTE(8400)"),
    ],
)
def test_xtversion_names_the_terminal(model, version):
    _, wire = _run(model, E + "[>q")
    assert wire.data == [f"{E}P>|{version}{ST}"]


def test_tmux_reports_five_modes():
    _, wire = _run(TMUX, E + "[?25$p" + E + "[?2004h" + E + "[?2004$p")
    assert wire.data == [E + "[?2004;1$y"]


def test_tmux_reports_only_the_cursor_style_setting():
    _, wire = _run(TMUX, E + "P$qm" + ST + E + "P$q q" + ST)
    assert wire.data == [E + "P0$r" + ST, E + "P1$r2 q" + ST]


@pytest.mark.parametrize(
    ("model", "request_", "known"),
    [
        (GNOME, '"q', False),  # no DECSCA
        (GNOME, '"p', False),  # no DECSCL
        (GNOME, "*x", True),
        (KITTY, "s", False),  # no left and right margins
        (VT320, " q", False),  # DECSCUSR is the VT510's
        (VT510, " q", True),
    ],
)
def test_decrqss_reports_the_settings_of_the_controls_a_model_has(model, request_, known):
    _, wire = _run(model, E + "P$q" + request_ + ST)
    assert wire.data[0].startswith(E + "P" + str(int(known == model.decrqss_valid_is_one)) + "$r")


def test_vte_answers_with_its_stubs():
    """vteseq.cc: DECRQCRA's checksum is 0000 outside its tests, DECRQPSR always an error, and no
    printer is there."""
    _, wire = _run(GNOME, E + "[7;1;1;1;2;2*y" + E + "[1$w" + E + "[?15n")
    assert wire.data == [E + "P7!~0000" + ST, E + "P0$u" + ST, E + "[?13n"]


def test_urxvt_reports_its_title_empty():
    _, wire = _run(URXVT, E + "]2;secret" + BEL + E + "[21t")
    assert wire.data == [E + "]l" + ST]


@pytest.mark.parametrize(
    ("model", "text", "rows"),
    [
        # REP: in no DEC terminal, nor vt.c, screen or urxvt.
        (XTERM, "a" + E + "[3b", ["aaaa", "", "", ""]),
        (TMUX, "a" + E + "[3b", ["aaaa", "", "", ""]),
        (LINUX, "a" + E + "[3b", ["a", "", "", ""]),
        (SCREEN, "a" + E + "[3b", ["a", "", "", ""]),
        (VT510, "a" + E + "[3b", ["a", "", "", ""]),
        # SU: vt.c has none.
        (LINUX, "a" + E + "[S", ["a", "", "", ""]),
        (SCREEN, "a" + E + "[S", ["", "", "", ""]),
        # CHA: the VT510's first, and vt.c's.
        (VT220, "ab" + E + "[1Gc", ["abc", "", "", ""]),
        (LINUX, "ab" + E + "[1Gc", ["cb", "", "", ""]),
        # CHT: tmux 3.6a has CBT but not CHT.
        (TMUX, E + "[Ia", ["a", "", "", ""]),
        (SCREEN, E + "[Ia", ["        a", "", "", ""]),
        # DECSED: tmux, screen and vt.c erase nothing; VTE and kitty, with nothing protected, erase all.
        (TMUX, "ab" + E + "[?2J", ["ab", "", "", ""]),
        (LINUX, "ab" + E + "[?2J", ["ab", "", "", ""]),
        (GNOME, "ab" + E + "[?2J", ["", "", "", ""]),
        (KITTY, "ab" + E + "[?2J", ["", "", "", ""]),
        # G2 and SS2: the VT220's; screen has them, tmux, VTE and kitty only G0 and G1.
        (SCREEN, E + "*0" + E + "Nq", ["─", "", "", ""]),
        (TMUX, E + "*0" + E + "Nq", ["q", "", "", ""]),
        (VT220, E + "*0" + E + "Nq", ["─", "", "", ""]),
        (VT100, E + "*0" + E + "Nq", ["q", "", "", ""]),
        # DECFRA: the VT420's, and VTE's; not kitty's, which has only DECCARA.
        (VT420, E + "[120;1;1;1;2$x", ["xx", "", "", ""]),
        (GNOME, E + "[120;1;1;1;2$x", ["xx", "", "", ""]),
        (VT340, E + "[120;1;1;1;2$x", ["", "", "", ""]),
        (KITTY, E + "[120;1;1;1;2$x", ["", "", "", ""]),
        # DECIC: the VT420's.
        (VT420, "ab\r" + E + "['}", [" ab", "", "", ""]),
        (URXVT, "ab\r" + E + "['}", ["ab", "", "", ""]),
    ],
)
def test_a_model_does_the_controls_its_terminal_does(model, text, rows):
    board, _ = _run(model, text)
    assert _rows(board) == rows


@pytest.mark.parametrize(
    ("model", "titled"),
    [(XTERM, True), (TMUX, True), (LINUX, False), (VT510, False)],
)
def test_a_title_needs_a_terminal_with_one(model, titled):
    """The VT330 and later parse an OSC and ignore it; vt.c swallows it."""
    board, _ = _run(model, E + "]2;vim" + BEL)
    assert (board.title.title == "vim") == titled


@pytest.mark.parametrize(("model", "icon"), [(XTERM, "py"), (TMUX, "Terminal"), (GNOME, "Terminal")])
def test_only_some_have_an_icon_title(model, icon):
    board, _ = _run(model, E + "]1;py" + BEL)
    assert board.title.icon_title == icon


@pytest.mark.parametrize(("model", "kept"), [(XTERM, True), (VT220, True), (LINUX, False), (KITTY, False)])
def test_decstr_is_the_vt220s(model, kept):
    board, _ = _run(model, E + "[4h" + E + "[!p")
    assert board.modes.insert_mode is not kept


@pytest.mark.parametrize(("model", "doubled"), [(VT100, True), (XTERM, True), (GNOME, False), (TMUX, False)])
def test_double_width_lines_are_decs(model, doubled):
    board, _ = _run(model, E + "#6")
    assert (board.blitter.current_page.line_attributes[0] == constants.LINE_DOUBLE_WIDTH) == doubled
