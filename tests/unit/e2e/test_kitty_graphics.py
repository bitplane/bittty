"""The kitty graphics protocol on a kitty board: kitty's graphics-protocol.rst, with kitty's own
graphics.c and screen.c where the two disagree (scaling to both c and r stretches)."""

import base64
import zlib
from dataclasses import replace

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.model import BITTTY, KITTY, XTERM, KittyGraphics

ST = "\x1b\\"
RED, GREEN, BLUE, WHITE = b"\xff\x00\x00", b"\x00\xff\x00", b"\x00\x00\xff", b"\xff\xff\xff"
SQUARE = RED + GREEN + BLUE + WHITE  # 2 x 2, RGB


def g(controls, payload=b""):
    """A graphics command: the control data, and the payload base64 encoded."""
    return f"\x1b_G{controls}{';' + base64.b64encode(payload).decode() if payload else ''}{ST}"


def _board(model=KITTY):
    board = Board(width=80, height=24, model=model)
    board.set_caps(TerminalCaps(cell_px=(10, 20)))
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _feed(board, *sequences):
    board.feed_host_data("".join(sequences).encode())


def _placements(board):
    return sorted(board.blitter.current_page.placements().items(), key=lambda item: (item[1], item[0].column))


def _report(board, wire):
    board.feed_host_data(b"\x1b[6n")
    return wire.data[-1]


def _rgb(placement):
    return bytes(b for i, b in enumerate(placement.image.rgba) if i % 4 != 3)


def test_transmit_and_display_places_the_image_at_the_cursor_and_says_ok():
    board, wire = _board()
    _feed(board, "\x1b[5;5H", g("a=T,f=24,s=2,v=2,i=7", SQUARE))
    [(placement, top)] = _placements(board)
    assert (top, placement.column, placement.cell, placement.z) == (4, 4, (10, 20), 0)
    assert (placement.image.width, placement.image.height) == (2, 2) and _rgb(placement) == SQUARE
    assert wire.data == [f"\x1b_Gi=7;OK{ST}"]


def test_rgba_is_the_default_format():
    board, _ = _board()
    _feed(board, g("a=T,s=1,v=1", b"\x01\x02\x03\x80"))
    [(placement, _)] = _placements(board)
    assert placement.image.rgba == b"\x01\x02\x03\x80"


def test_png_is_read_for_its_own_size():
    board, _ = _board()
    raw = b"\x00" + RED + GREEN + b"\x00" + BLUE + WHITE  # two rows, each with filter type 0
    header = (2).to_bytes(4, "big") * 2 + bytes((8, 2, 0, 0, 0))

    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    _feed(board, g("a=T,f=100", png))
    [(placement, _)] = _placements(board)
    assert (placement.image.width, placement.image.height) == (2, 2) and _rgb(placement) == SQUARE


def test_indexed_colour_is_the_palettes_and_changes_with_it():
    """f=8: each byte an index, 0-247 the 256-colour table's, 248 on its roles (248 the default
    background, 249 the foreground); f=16 adds an alpha to each."""
    board, _ = _board()
    _feed(board, g("a=T,f=8,s=3,v=1,C=1", bytes((1, 248, 249))), g("a=T,f=16,s=1,v=1,C=1,z=1", bytes((2, 128))))
    eight, sixteen = (placement for placement, _ in _placements(board))
    assert eight.image.rgba == bytes((205, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255, 255))
    assert sixteen.image.rgba == bytes((0, 205, 0, 128))
    _feed(board, "\x1b]4;1;rgb:12/34/56\x07\x1b]11;rgb:01/02/03\x07")
    eight = next(placement for placement, _ in _placements(board) if placement.z == 0)
    assert eight.image.rgba[:8] == bytes((0x12, 0x34, 0x56, 255, 1, 2, 3, 255))


def test_compressed_data_is_inflated():
    board, _ = _board()
    _feed(board, g("a=T,f=24,s=2,v=2,o=z", zlib.compress(SQUARE)))
    [(placement, _)] = _placements(board)
    assert _rgb(placement) == SQUARE


def test_chunks_make_one_image_shown_where_the_cursor_is_at_the_last():
    board, wire = _board()
    data = base64.b64encode(SQUARE).decode()
    _feed(board, f"\x1b_Ga=T,f=24,s=2,v=2,i=3,m=1;{data[:8]}{ST}", "\x1b[3;3H", f"\x1b_Gm=0;{data[8:]}{ST}")
    [(placement, top)] = _placements(board)
    assert (top, placement.column) == (2, 2) and _rgb(placement) == SQUARE
    assert wire.data == [f"\x1b_Gi=3;OK{ST}"]


def test_a_chunk_past_the_data_s_room_is_too_much_and_the_rest_are_dropped():
    """kitty's load_image_data: pixels have room for their size and 10 bytes more."""
    board, wire = _board()
    first, second = base64.b64encode(RED * 4).decode(), base64.b64encode(RED).decode()
    _feed(board, f"\x1b_Ga=T,f=24,s=1,v=1,i=3,m=1;{first}{ST}", f"\x1b_Gm=1;{second}{ST}")
    assert wire.data == [f"\x1b_Gi=3;EFBIG:Too much data{ST}"]
    _feed(board, f"\x1b_Gm=0;{second}{ST}")
    assert _placements(board) == [] and len(wire.data) == 1


def test_ten_bytes_past_the_data_s_size_are_ignored():
    board, wire = _board()
    _feed(board, g("a=T,f=24,s=1,v=1,i=3", RED + bytes(10)))
    [(placement, _)] = _placements(board)
    assert _rgb(placement) == RED and wire.data == [f"\x1b_Gi=3;OK{ST}"]


def test_a_chunked_transmission_s_header_is_answered_at_its_first_chunk():
    board, wire = _board()
    _feed(board, f"\x1b_Ga=T,f=7,s=1,v=1,i=3,m=1;{base64.b64encode(RED).decode()}{ST}")
    assert wire.data == [f"\x1b_Gi=3;EINVAL:Unknown image format: 7{ST}"]


def test_the_cursor_moves_past_the_image_to_its_last_row():
    board, wire = _board()
    _feed(board, "\x1b[5;5H", g("a=T,f=24,s=25,v=45", RED * 25 * 45))
    assert _report(board, wire) == "\x1b[7;8R"


def test_c1_keeps_the_cursor_still():
    board, wire = _board()
    _feed(board, "\x1b[5;5H", g("a=T,f=24,s=25,v=45,C=1", RED * 25 * 45))
    assert _report(board, wire) == "\x1b[5;5R"


def test_past_the_right_edge_the_cursor_goes_to_the_next_line():
    board, wire = _board()
    _feed(board, "\x1b[5;79H", g("a=T,f=24,s=25,v=45", RED * 25 * 45))
    assert _report(board, wire) == "\x1b[8;1R"


def test_past_the_bottom_the_screen_scrolls_with_the_image():
    board, wire = _board()
    _feed(board, "\x1b[23;1H", g("a=T,f=24,s=25,v=45", RED * 25 * 45))
    assert _report(board, wire) == "\x1b[24;4R"
    [(_, top)] = _placements(board)
    assert top == 21


def test_an_image_transmitted_is_shown_by_a_put_as_often_as_wanted():
    board, wire = _board()
    _feed(board, g("a=t,f=24,s=2,v=2,i=9", SQUARE))
    assert _placements(board) == [] and wire.data == [f"\x1b_Gi=9;OK{ST}"]
    _feed(board, "\x1b[2;2H", g("a=p,i=9"), "\x1b[4;4H", g("a=p,i=9,p=1"))
    assert [(top, placement.column) for placement, top in _placements(board)] == [(1, 1), (3, 3)]
    assert wire.data[1:] == [f"\x1b_Gi=9;OK{ST}", f"\x1b_Gi=9,p=1;OK{ST}"]


def test_a_put_with_the_same_placement_id_moves_it():
    board, _ = _board()
    _feed(board, g("a=t,f=24,s=2,v=2,i=9", SQUARE))
    _feed(board, "\x1b[2;2H", g("a=p,i=9,p=4"), "\x1b[6;6H", g("a=p,i=9,p=4"))
    assert [(top, placement.column) for placement, top in _placements(board)] == [(5, 5)]


def test_a_put_of_no_such_image_fails():
    board, wire = _board()
    _feed(board, g("a=p,i=5"))
    assert _placements(board) == [] and wire.data[0].startswith("\x1b_Gi=5;ENOENT:")


def test_transmitting_an_id_again_takes_the_old_images_placements_away():
    board, _ = _board()
    _feed(board, g("a=T,f=24,s=2,v=2,i=9", SQUARE), g("a=t,f=24,s=1,v=1,i=9", RED))
    assert _placements(board) == []


def test_an_image_number_gets_an_id_from_the_terminal():
    board, wire = _board()
    _feed(board, g("a=t,f=24,s=2,v=2,I=13", SQUARE), g("a=p,I=13"))
    [answer, put] = wire.data
    assert answer.startswith("\x1b_Gi=") and answer.endswith(f",I=13;OK{ST}") and put == answer
    assert len(_placements(board)) == 1


def test_an_id_and_a_number_together_are_an_error():
    board, wire = _board()
    _feed(board, g("a=T,f=24,s=1,v=1,i=1,I=2", RED))
    assert _placements(board) == [] and wire.data[0].startswith("\x1b_Gi=1,I=2;EINVAL:")


@pytest.mark.parametrize(
    ("controls", "payload", "code"),
    [
        ("a=T,f=24,s=2,v=2,i=1", RED, "ENODATA"),
        ("a=T,f=24,s=0,v=2,i=1", RED, "EINVAL"),
        ("a=T,f=7,s=1,v=1,i=1", RED, "EINVAL"),
        ("a=T,f=24,s=1,v=1,o=x,i=1", RED, "EINVAL"),
        ("a=T,f=24,s=1,v=1,o=z,i=1", RED, "EINVAL"),  # not deflated
        ("a=T,f=24,s=1,v=1,i=1", RED * 5, "EFBIG"),  # more than 10 bytes past its size
        ("a=T,f=24,s=1,v=1,o=z,i=1", zlib.compress(RED * 2), "EINVAL"),  # inflating to more than its size
        ("a=T,f=24,s=2,v=1,o=z,i=1", zlib.compress(RED), "EINVAL"),  # or less, which is not ENODATA
        ("a=T,f=100,S=400000001,i=1", b"x", "EINVAL"),  # a PNG past kitty's MAX_DATA_SZ
        ("a=T,f=100,s=10001,i=1", b"x", "EINVAL"),  # too wide, whatever its format
        ("a=T,f=100,i=1", b"not a png", "EBADPNG"),
    ],
)
def test_bad_data_is_an_error(controls, payload, code):
    board, wire = _board()
    _feed(board, g(controls, payload))
    assert _placements(board) == [] and wire.data[0].startswith(f"\x1b_Gi=1;{code}:")


@pytest.mark.parametrize("medium", ["f", "t", "s"])
def test_a_board_reads_no_files(medium):
    """The spec's one identical answer for every file that cannot be read."""
    board, wire = _board()
    _feed(board, g(f"a=T,t={medium},i=1", b"/tmp/tty-graphics-protocol.png"))
    assert wire.data == [f"\x1b_Gi=1;EBADF:Failed to read image file{ST}"]


@pytest.mark.parametrize(("quiet", "answers"), [(0, 2), (1, 1), (2, 0)])
def test_q_quiets_the_answers(quiet, answers):
    board, wire = _board()
    _feed(board, g(f"a=T,f=24,s=1,v=1,i=1,q={quiet}", RED), g(f"a=p,i=2,q={quiet}"))
    assert len(wire.data) == answers


def test_no_answer_without_an_id_or_number():
    board, wire = _board()
    _feed(board, g("a=T,f=24,s=1,v=1", RED), g("a=T,f=24,s=2,v=2", RED))
    assert wire.data == []


def test_a_query_answers_without_storing_or_showing():
    board, wire = _board()
    _feed(board, g("a=q,i=31,s=1,v=1,t=d,f=24", b"\0\0\0"), g("a=p,i=31"), "\x1b[c")
    assert wire.data[0] == f"\x1b_Gi=31;OK{ST}" and wire.data[1].startswith("\x1b_Gi=31;ENOENT:")
    assert _placements(board) == []


@pytest.mark.parametrize(
    ("query", "answer"),
    [
        ("a=q,i=31,e=T,U=1,C=1,P=2,Q=3,H=-1,V=4", "i=31,e=T,U=1,C=1,P=2,Q=3,H=-1,V=4"),
        ("a=q,i=31,e=T,U=2", "i=31,e=T"),  # U=1 only
        ("a=q,i=31,e=T,f=24,o=z,t=f", "i=31,e=T,f=24,o=z"),  # no files
        ("a=q,i=31,e=T,f=8", "i=31,e=T,f=8"),
        ("a=q,i=31,e=f,f=8,r=1,c=2,X=1,Y=255,z=-1", "i=31,e=f,r=1,c=2,X=1,Y=255,z=-1"),  # frames are never indexed
        ("a=q,i=31,e=a,s=3,v=2,r=1,c=2,z=40", "i=31,e=a,s=3,v=2,r=1,c=2,z=40"),
        ("a=q,i=31,e=a,s=4", "i=31,e=a"),
        ("a=q,i=31,e=c,r=1,c=2,x=1,y=2,w=3,h=4,X=5,Y=6,C=1", "i=31,e=c,r=1,c=2,x=1,y=2,w=3,h=4,X=5,Y=6,C=1"),
        ("a=q,i=31,e=d,d=Z", "i=31,e=d,d=Z"),
        ("a=q,i=31,e=d,d=f", "i=31,e=d,d=f"),
    ],
)
def test_a_feature_query_says_what_is_supported(query, answer):
    board, wire = _board()
    _feed(board, g(query))
    assert wire.data == [f"\x1b_G{answer};OK{ST}"]


def test_the_source_rectangle_picks_part_of_the_image():
    board, _ = _board()
    _feed(board, g("a=T,f=24,s=2,v=2,x=1,y=0,w=5,h=1", SQUARE))
    [(placement, _)] = _placements(board)
    assert placement.shown == (1, 0, 1, 1)  # cut to the image


@pytest.mark.parametrize(
    ("controls", "size", "cells"),
    [
        ("", (25, 45), (3, 3)),
        ("c=5", (50, 90), (5, 5)),  # the rows from the aspect ratio
        ("r=1", (11, 20), (2, 1)),
        ("c=4,r=1", (40, 20), (4, 1)),  # both: stretched, as kitty does, though its spec says letterboxed
        ("X=8,Y=3", (25, 45), (4, 3)),
    ],
)
def test_the_image_is_scaled_to_the_cells_asked_for(controls, size, cells):
    board, _ = _board()
    _feed(board, g(f"a=T,f=24,s=25,v=45,{controls}".rstrip(","), RED * 25 * 45))
    [(placement, _)] = _placements(board)
    assert (placement.drawn, (placement.columns, placement.rows)) == (size, cells)


def test_z_puts_the_image_over_or_under_the_text():
    board, _ = _board()
    _feed(
        board, g("a=T,f=24,s=1,v=1,z=-5,C=1", RED), g("a=T,f=24,s=1,v=1,z=3,C=1", RED), g("a=T,f=24,s=1,v=1,C=1", RED)
    )
    assert [band.placement.z for band in board.blitter.current_page.bands[0]] == [-5, 0, 3]


def test_text_leaves_the_images_alone_but_clearing_the_screen_takes_them():
    board, _ = _board()
    _feed(board, g("a=T,f=24,s=25,v=45,C=1", RED * 25 * 45), "over\x1b[2;1H\x1b[K\x1b[1J")
    [(placement, _)] = _placements(board)
    assert placement.erased == frozenset()
    _feed(board, "\x1b[2J")
    assert _placements(board) == []


def test_a_reset_takes_the_images_and_their_data():
    board, wire = _board()
    _feed(board, g("a=T,f=24,s=1,v=1,i=4,q=1", RED), "\x1bc", g("a=p,i=4"))
    assert _placements(board) == [] and wire.data[0].startswith("\x1b_Gi=4;ENOENT:")


def test_the_alternate_screen_starts_without_images():
    board, _ = _board()
    _feed(board, "\x1b[?1049h", g("a=T,f=24,s=1,v=1", RED), "\x1b[?1049l\x1b[?1049h")
    assert _placements(board) == []


def _three(board):
    """Images 1, 2 and 3 at rows 1, 3 and 5, columns 1, 3 and 5, z 1, 2 and 3; 2 with two placements."""
    for n in (1, 2, 3):
        _feed(board, f"\x1b[{2 * n - 1};{2 * n - 1}H", g(f"a=T,f=24,s=10,v=20,i={n},p=1,z={n},q=2", RED * 200))
    _feed(board, "\x1b[10;10H", g("a=p,i=2,p=2,z=2,q=2"))


def _shown(board):
    return sorted((placement.name, top) for placement, top in _placements(board))


@pytest.mark.parametrize(
    ("delete", "left"),
    [
        ("", []),
        ("d=a", []),
        ("d=i,i=2", [1, 3]),
        ("d=i,i=2,p=2", [1, 2, 3]),
        ("d=p,x=3,y=3", [1, 2, 3]),  # one of 2's two placements
        ("d=q,x=3,y=3,z=1", [1, 2, 2, 3]),
        ("d=x,x=5", [1, 2, 2]),
        ("d=y,y=1", [2, 2, 3]),
        ("d=z,z=2", [1, 3]),
        ("d=r,x=2,y=3", [1]),
    ],
)
def test_deleting_takes_the_placements_it_names(delete, left):
    board, _ = _board()
    _three(board)
    _feed(board, g(f"a=d,{delete}".rstrip(",")))
    assert sorted(name[0] for name, _ in _shown(board)) == left


def test_deleting_at_the_cursor():
    board, _ = _board()
    _three(board)
    _feed(board, "\x1b[5;5H", g("a=d,d=c"))
    assert sorted(name[0] for name, _ in _shown(board)) == [1, 2, 2]


def test_lower_case_keeps_the_data_and_upper_case_frees_it():
    board, wire = _board()
    _feed(board, g("a=T,f=24,s=1,v=1,i=8,q=1", RED), g("a=d,d=i,i=8"), g("a=p,i=8,C=1,q=1"))
    assert wire.data == [] and len(_placements(board)) == 1  # a delete is never answered
    _feed(board, g("a=d,d=I,i=8"), g("a=p,i=8"))
    assert _placements(board) == [] and wire.data[-1].startswith("\x1b_Gi=8;ENOENT:")


def test_deleting_by_number_takes_the_newest_with_it():
    board, wire = _board()
    _feed(board, g("a=T,f=24,s=1,v=1,I=5,q=1,C=1", RED), g("a=T,f=24,s=1,v=1,I=5,q=1,C=1", BLUE))
    _feed(board, g("a=d,d=n,I=5"))
    [(placement, _)] = _placements(board)
    assert _rgb(placement) == RED


def test_a_delete_aborts_a_chunked_upload():
    board, wire = _board()
    data = base64.b64encode(SQUARE).decode()
    _feed(board, f"\x1b_Ga=T,f=24,s=2,v=2,i=3,m=1;{data[:8]}{ST}", g("a=d"), f"\x1b_Gm=0;{data[8:]}{ST}")
    assert _placements(board) == []


def test_images_scroll_with_their_rows():
    board, _ = _board()
    _feed(board, "\x1b[24;1H", g("a=T,f=24,s=1,v=1,C=1", RED), "\n\n")
    [(_, top)] = _placements(board)
    assert top == 21


def test_the_oldest_images_go_when_storage_runs_out():
    board, wire = _board(replace(KITTY, kitty_graphics=KittyGraphics(quota=10 * 10 * 4 * 2)))  # two 10 x 10 images
    for n in (1, 2, 3):
        _feed(board, g(f"a=t,f=24,s=10,v=10,i={n},q=1", RED * 100))
    _feed(board, g("a=p,i=1,q=1"), g("a=p,i=3,q=1"))
    assert wire.data[0].startswith("\x1b_Gi=1;ENOENT:") and len(_placements(board)) == 1


def test_bittty_has_kitty_graphics_and_xterm_does_not():
    board, wire = _board(BITTTY)
    _feed(board, g("a=q,i=1,s=1,v=1,f=24", RED))
    assert wire.data == [f"\x1b_Gi=1;OK{ST}"]
    board, wire = _board(XTERM)
    _feed(board, g("a=q,i=1,s=1,v=1,f=24", RED))
    assert wire.data == []


def test_an_indexed_image_is_shown_in_the_palette_as_it_is_when_placed():
    board, _ = _board()
    _feed(board, g("a=t,f=8,s=1,v=1,i=5,q=2", bytes((1,))), "\x1b]4;1;rgb:12/34/56\x07", g("a=p,i=5,q=2"))
    [(placement, _)] = _placements(board)
    assert placement.image.rgba == bytes((0x12, 0x34, 0x56, 255))
