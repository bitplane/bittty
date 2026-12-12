"""The VT340's colour table report and restore (DECRQTSR 2, DECCTR, DECRSTS 2; TP ch. 12, pp. 205-209),
checked against a real VT340's reports from hackerb9's vt340test (colormap/getcolortable.*.txt),
and its page memory (TP ch. 6)."""

import pytest

from bittty import Board, MemoryConnection
from bittty.model import BITTTY, VT340, XTERM
from bittty.graphics.sixel import VT340_REGISTERS, eight_bit

# A real VT340's colour map at power-on, as its DECCTR gives it in RGB, then in HLS.
REAL_RGB = (
    "0;2;0;0;0/1;2;20;20;79/2;2;79;13;13/3;2;20;79;20/4;2;79;20;79/5;2;20;79;79/6;2;79;79;20/7;2;46;46;46/"
    "8;2;26;26;26/9;2;33;33;59/10;2;59;26;26/11;2;33;59;33/12;2;59;33;59/13;2;33;59;59/14;2;59;59;33/15;2;79;79;79"
)
REAL_HLS = (
    "0;1;0;0;0/1;1;0;49;59/2;1;120;46;71/3;1;240;49;59/4;1;60;49;59/5;1;300;49;59/6;1;180;49;59/7;1;0;46;0/"
    "8;1;0;26;0/9;1;0;46;28/10;1;120;42;38/11;1;240;46;28/12;1;60;46;28/13;1;300;46;28/14;1;180;46;28/15;1;0;79;0"
)


def _run(*sequences, model=VT340):
    board = Board(width=80, height=24, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data("".join(sequences).encode())
    return board, wire


def _restore(data):
    return f"\x1bP2$p{data}\x1b\\"


@pytest.mark.parametrize(
    ("request_", "report"), [("\x1b[2;2$u", REAL_RGB), ("\x1b[2;1$u", REAL_HLS), ("\x1b[2$u", REAL_HLS)]
)
def test_the_report_of_a_restored_map_is_the_real_vt340s(request_, report):
    """Restored from the real VT340's RGB report, the map reports as the real one did, in either."""
    _, wire = _run(_restore(REAL_RGB), request_)
    assert wire.data == [f"\x1bP2$s{report}\x1b\\"]


@pytest.mark.parametrize(("request_", "report"), [("\x1b[2;2$u", REAL_RGB), ("\x1b[2;1$u", REAL_HLS)])
def test_the_map_at_power_on_is_the_real_vt340s(request_, report):
    """Not the manual's (EK-VT3XX-GP table 2-3, xterm's): a factory-reset VT340 reports each colour a
    point or so lower, its text's grey 46% and not 53%."""
    _, wire = _run(request_)
    assert wire.data == [f"\x1bP2$s{report}\x1b\\"]


def test_a_map_restored_in_hls_reports_in_rgb():
    _, wire = _run(_restore("1;1;0;49;59"), "\x1b[2;2$u")
    assert wire.data[0].startswith("\x1bP2$s0;2;0;0;0/1;2;20;20;78/")  # xterm's hls2rgb, as the decoder's


def test_restoring_changes_the_texts_colours():
    """The map is the text's colours (the palette's first 16 entries)."""
    board, _ = _run(_restore("7;2;100;0;0"))
    assert board.palette.colors[7] == (255, 0, 0)
    assert board.palette.colors[:7] == eight_bit(VT340_REGISTERS)[:7]


@pytest.mark.parametrize(
    "bad",
    [
        "16;2;0;0;0",  # no register 16
        "2;3;0;0;0",  # no coordinate system 3
        "2;2;101;0;0",  # past 100 percent
        "2;1;361;0;0",  # past 360 degrees
        "2;2;0;0",  # too few values
        "2;2;x;0;0",
    ],
)
def test_a_bad_group_ends_the_restore_keeping_what_came_before(bad):
    board, _ = _run(_restore(f"1;2;0;0;100/{bad}/3;2;100;100;100"))
    assert board.graphics.registers[1] == (0, 0, 100)
    assert board.graphics.registers[2:4] == list(VT340_REGISTERS[2:4])


def test_an_unknown_coordinate_system_is_not_reported():
    _, wire = _run("\x1b[2;3$u")
    assert wire.data == []


@pytest.mark.parametrize("model", [XTERM, BITTTY])
def test_terminals_without_a_shared_colour_map_do_not_report_one(model):
    _, wire = _run("\x1b[2;2$u", model=model)
    assert wire.data == []


@pytest.mark.parametrize(("lines", "pages"), [(24, 6), (36, 4), (72, 2), (144, 1)])
def test_the_vt340s_page_memory(lines, pages):
    board, _ = _run(f"\x1b[{lines}t", "\x1b[9U")
    assert board.height == lines
    assert board.blitter.page_number == pages  # NP as far as it goes: the last page
