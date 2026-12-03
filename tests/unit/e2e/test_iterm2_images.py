"""iTerm2's inline images (OSC 1337 ; File=), as iTerm2's own VT100InlineImageHelper.m lays them out:
an image is cells in the text's plane, its rows reached by linefeeds, and the cursor ends after
it on its last row."""

import base64
import zlib

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.model import BITTTY, XTERM
from bittty.present import FileReceived
from tests.unit.helpers import Recorder

ST = "\x1b\\"
RED = b"\xff\x00\x00\xff"


def png(width, height, pixel=RED):
    """An RGBA PNG, each row filtered with None."""

    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes((8, 6, 0, 0, 0))
    rows = b"".join(b"\x00" + pixel * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def file(data, arguments="inline=1"):
    return f"\x1b]1337;File={arguments}:{base64.b64encode(data).decode()}{ST}"


def _board(model=BITTTY):
    board = Board(width=80, height=24, model=model)
    board.set_caps(TerminalCaps(cell_px=(10, 20)))
    wire = MemoryConnection()
    board.host.attach(wire)
    return board, wire


def _feed(board, *sequences):
    board.feed_host_data("".join(sequences).encode())


def _placements(board):
    return sorted(board.blitter.current_page.placements().items(), key=lambda item: item[1])


def _report(board, wire):
    board.feed_host_data(b"\x1b[6n")
    return wire.data[-1]


def test_an_image_is_placed_at_the_cursor_in_the_texts_plane():
    board, wire = _board()
    _feed(board, "\x1b[2;3H", file(png(2, 2)))
    [(placement, top)] = _placements(board)
    assert (top, placement.column, placement.cell, placement.z) == (1, 2, (10, 20), None)
    assert (placement.image.width, placement.image.height, placement.drawn) == (2, 2, (2, 2))
    assert placement.image.rgba == RED * 4
    assert _report(board, wire) == "\x1b[2;4R"  # past it, on its last row


@pytest.mark.parametrize(
    ("arguments", "drawn", "cells"),
    [
        ("", (20, 40), (2, 2)),  # auto: its own size
        ("width=4", (40, 80), (4, 4)),  # cells, the height from the aspect ratio
        ("width=30px", (30, 60), (3, 3)),  # pixels
        ("height=50%", (120, 240), (12, 12)),  # of the screen's height, the width from the aspect ratio
        ("width=4;height=1", (10, 20), (4, 1)),  # kept in proportion, from the top left
        ("width=4;height=1;preserveAspectRatio=0", (40, 20), (4, 1)),  # stretched
    ],
)
def test_the_size_is_in_cells_pixels_percent_or_its_own(arguments, drawn, cells):
    board, wire = _board()
    _feed(board, "\x1b[1;1H", file(png(20, 40), ";".join(filter(None, ("inline=1", arguments)))))
    [(placement, _)] = _placements(board)
    assert placement.drawn == drawn
    assert _report(board, wire) == f"\x1b[{cells[1]};{cells[0] + 1}R"


def test_an_image_too_wide_for_the_line_shrinks_to_the_columns_left():
    board, wire = _board()
    _feed(board, "\x1b[1;75H", file(png(20, 40), "inline=1;width=10"))
    [(placement, _)] = _placements(board)
    assert placement.drawn == (60, 120)
    assert _report(board, wire) == "\x1b[6;80R"  # at the right edge, waiting to wrap


def test_its_rows_are_reached_by_linefeeds_which_scroll():
    board, wire = _board()
    _feed(board, "\x1b[24;1H", file(png(20, 40)))
    [(_, top)] = _placements(board)
    assert top == 22 and _report(board, wire) == "\x1b[24;3R"


def test_text_takes_cells_back_from_it():
    board, _ = _board()
    _feed(board, "\x1b[1;1H", file(png(20, 40)), "\x1b[1;1HX")
    [(placement, _)] = _placements(board)
    assert placement.erased == {(0, 0)}


def test_a_multipart_file_is_put_together_and_shown_at_its_end():
    """iTerm2 3.5: MultipartFile, FileParts, FileEnd, each within tmux's limits."""
    board, wire = _board()
    data = base64.b64encode(png(2, 2)).decode()
    _feed(board, f"\x1b]1337;MultipartFile=inline=1{ST}")
    for start in range(0, len(data), 8):
        _feed(board, f"\x1b]1337;FilePart={data[start : start + 8]}{ST}")
    _feed(board, "\x1b[3;3H", f"\x1b]1337;FileEnd{ST}")
    [(placement, top)] = _placements(board)
    assert (top, placement.column) == (2, 2)


def test_a_file_is_not_limited_by_the_size_of_a_control_string():
    board, _ = _board()
    board.parser.max_string_size = 32
    _feed(board, file(png(20, 40)))
    assert len(_placements(board)) == 1


def test_a_file_not_inline_goes_to_the_chrome():
    board, _ = _board()
    recorder = Recorder()
    board.display.attach(recorder)
    name = base64.b64encode(b"notes.txt").decode()
    _feed(board, file(b"hello", f"name={name};size=5"))
    assert _placements(board) == [] and recorder.of(FileReceived) == [FileReceived("notes.txt", b"hello")]


@pytest.mark.parametrize("ending", ["\x18", "\x1b[m"])
def test_a_cancelled_file_is_dropped(ending):
    board, _ = _board()
    _feed(board, file(png(2, 2))[:-2] + ending)
    assert _placements(board) == []


def test_what_cannot_be_read_as_an_image_is_not_shown():
    board, wire = _board()
    _feed(board, "\x1b[1;1H", file(b"GIF89a not really"))
    assert _placements(board) == [] and _report(board, wire) == "\x1b[1;1R"


def test_xterm_has_no_inline_images():
    board, _ = _board(XTERM)
    _feed(board, file(png(2, 2)))
    assert _placements(board) == []


def test_a_file_arriving_in_chunks_is_not_read_as_a_linux_palette_sequence():
    """ESC ] P and ESC ] R are the linux console's only where an OSC's data starts."""
    board, _ = _board()
    payload = base64.b64encode(png(1, 1)).decode()  # iVBORw0K...
    _feed(board, "\x1b]1337;File=inline=1:", payload[:3])
    _feed(board, payload[3:], ST)  # ORw0K..., as ESC ] R would be
    assert board.palette.table() == Board(width=80, height=24, model=BITTTY).palette.table()
    [(placement, _)] = _placements(board)
    assert (placement.image.width, placement.image.height) == (1, 1)
