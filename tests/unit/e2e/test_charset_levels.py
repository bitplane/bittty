"""Which character sets a designation takes at each DECSCL level.

xterm 407's are captured under Xvfb (decTerminalID 420): each set designated into G1 over DEC
Special Graphics, shifted into GL and printed. xterm reads a designation from a level (charproc.c,
CASE_GSETS*), and one it reads but has no set for at that level (scs_table) designates ASCII.

DEC's VT100 mode has "only ASCII, national replacement characters, and DEC special graphics"
(VT220 RM table 4-3, EK-VT3XX-TP-002 "Level 1"), and on the VT220 "you cannot designate a G2 and
G3 set in VT100 mode".
"""

import pytest

from bittty import Board
from bittty.model import VT100, VT220, VT320, VT340, VT420, VT510, XTERM

E = "\x1b"
GL = "".join(chr(c) for c in range(0x21, 0x7F))
DESIGNATIONS = (
    *("B", "A", "0", "1", "2", "<", "4", "5", "C", "R", "f", "Q", "K", "Y", "E", "6", "Z", "7", "H", "="),
    *("9", "`", ">", "I", "J", "%5", "%6", "%0", "%2", "%=", "%3", '">', '"?', '"4', "&4", "&5"),
    *("96A", "96B", "96F", "96H", "96L", "96M", "96<"),
)
# What xterm made of each designation, in that order: "-" left DEC Special Graphics, "B" designated
# ASCII, "S" the set. By level and whether national mode (DECNRCM) was set.
XTERM_DESIGNATIONS = {
    ("61", False): "BS-BB--------------------------------------",
    ("61", True): "BS-BB--------------------------------------",
    ("62", False): "BB-BBSBBBBBBBBBBBBBB---BB------------------",
    ("62", True): "BS-BBSSSSSSSSSSSSSSS---BB------------------",
    ("63", False): "BB-BBBBBBBBBBBBBBBBBBBSSSSBBBBB-----B------",
    ("63", True): "BS-BBSSSSSSSSSSSSSSSSSSSSSSBBBB-----S------",
    ("64", False): "BB-BBBBBBBBBBBBBBBBBBBSBBSBBBBB-----B------",
    ("64", True): "BS-BBSSSSSSSSSSSSSSSSSSBBSSBBBB-----S------",
}


def _shown(model, level, national, designations):
    """Each designation into G1 over DEC Special Graphics, shifted into GL: the line it shows."""
    board = Board(width=100, height=len(designations) + 1, model=model)
    data = f'{E}[{level};1"p' + (f"{E}[?42h" if national else "")
    for designation in designations:
        final = f"-{designation[2:]}" if designation.startswith("96") else f"){designation}"
        data += f"{E})0{E}{final}\x0e{GL}\x0f\r\n"
    board.feed_host_data(data.encode())
    return [board.blitter.current_page.get_line_text(row).rstrip() for row in range(len(designations))]


def _kinds(lines, graphics):
    return ["-" if line == graphics else "B" if line == GL else "S" for line in lines]


@pytest.mark.parametrize(("level", "national"), XTERM_DESIGNATIONS)
def test_what_xterm_designates_at_each_level(level, national):
    graphics = _shown(XTERM, level, national, ["0"])[0]
    got = _kinds(_shown(XTERM, level, national, DESIGNATIONS), graphics)
    want = list(XTERM_DESIGNATIONS[level, national])
    # From level 3, xterm's "<" is ISO Latin-1, and it draws a GL-invoked ISO set as ASCII, or British in
    # national mode, where bittty follows ISO 2022 (see test_96_character_sets).
    skip = {"<", "96A"} if level >= "63" else set()
    assert [k for d, k in zip(DESIGNATIONS, got) if d not in skip] == [
        k for d, k in zip(DESIGNATIONS, want) if d not in skip
    ]


def test_xterm_designates_dec_supplemental_at_level_2():
    """Below level 3 there is no user-preferred set: "<" is DEC Supplemental."""
    assert _shown(XTERM, "62", False, ["<"]) == _shown(VT510, "64", False, ["%5"])


# Captured from xterm 407 at level 3: the VT382's JIS Katakana (ESC ( I), with nothing past 0x5F
# but the tilde, and JIS Roman (ESC ( J), in national mode or out of it.
JIS_KATAKANA = "".join(chr(c) for c in range(0xFF61, 0xFFA0)) + "\u2426" * 30 + "~"
JIS_ROMAN = GL.replace("\\", "\u00a5").replace("~", "\u203e")


@pytest.mark.parametrize("national", [False, True])
def test_xterm_has_the_jis_sets_at_level_3_alone(national):
    assert _shown(XTERM, "63", national, ["I", "J"]) == [JIS_KATAKANA, JIS_ROMAN]
    assert _shown(XTERM, "64", national, ["I", "J"]) == [GL, GL]


def test_xterm_shows_the_uk_set_at_level_1_out_of_national_mode():
    assert _shown(XTERM, "61", False, ["A"])[0][2] == "£"


@pytest.mark.parametrize(
    ("model", "level", "designations", "kinds"),
    [
        (VT220, "62", ["<", "K"], "SS"),
        (VT220, "61", ["<", "K", "B"], "-SB"),
        (VT340, "61", ["<", ">", "96A", "K", "B"], "---SB"),
        (VT510, "61", ["<", ">", "96A", "&4", "K", "B"], "----SB"),
        (VT510, "64", ["<", ">", "96A", "&4", "K", "B"], "SSSSSB"),
    ],
)
def test_vt100_mode_has_ascii_the_national_sets_and_dec_special_graphics(model, level, designations, kinds):
    graphics = _shown(model, level, True, ["0"])[0]
    assert "".join(_kinds(_shown(model, level, True, designations), graphics)) == kinds


@pytest.mark.parametrize(("level", "shown"), [("62", "ä"), ("61", "{")])
def test_the_vt220_designates_no_g2_in_vt100_mode(level, shown):
    """German into G2, then SS2 {."""
    board = Board(width=20, height=2, model=VT220)
    board.feed_host_data(f'{E}[{level};1"p{E}[?42h{E}*K{E}N{{'.encode())
    assert board.blitter.current_page.get_line_text(0).rstrip() == shown


@pytest.mark.parametrize(
    ("model", "kinds"),
    [(VT100, "BB-"), (VT220, "---"), (VT320, "--S"), (VT340, "--S"), (VT420, "--S"), (VT510, "--S")],
)
def test_the_alternate_roms_are_the_vt100s_and_portuguese_the_vt3xxs(model, kinds):
    """The VT220 RM's table 4-4 has neither the VT100's alternate ROMs (1 and 2) nor Portuguese (%6). The
    VT3xx's table 5-2, the VT420's 5-3 and the VT510's SCS have Portuguese and no alternate ROM. The
    VT100 has its ROMs, which bittty draws as ASCII."""
    level = str(model.conformance_level)
    graphics = _shown(model, level, True, ["0"])[0]
    assert "".join(_kinds(_shown(model, level, True, ["1", "2", "%6"]), graphics)) == kinds
