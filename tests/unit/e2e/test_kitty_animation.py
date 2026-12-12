"""kitty's animation (graphics-protocol.rst, and graphics.c where it says more): frames laid over
each other (a=f), played (a=a), composed (a=c) and deleted (d=f). The board keeps the frames and
how they play; a chrome plays them by its own clock (`Animation.frame`)."""

import base64

import pytest

from bittty import Board, MemoryConnection
from bittty.caps import TerminalCaps
from bittty.graphics.image import Animation, Image
from bittty.model import KITTY, XTERM
from bittty.terminals import StdioTerminal

ST = "\x1b\\"
RED, GREEN, BLUE, WHITE = b"\xff\x00\x00\xff", b"\x00\xff\x00\xff", b"\x00\x00\xff\xff", b"\xff\xff\xff\xff"
HALF_RED = b"\xff\x00\x00\x80"


def g(controls, payload=b""):
    return f"\x1b_G{controls}{';' + base64.b64encode(payload).decode() if payload else ''}{ST}"


def _board():
    """A board showing image 1, red and green, two pixels in a row."""
    board = Board(width=20, height=6, model=KITTY)
    board.set_caps(TerminalCaps(cell_px=(10, 20)))
    wire = MemoryConnection()
    board.host.attach(wire)
    board.feed_host_data(g("a=T,i=1,s=2,v=1,q=2", RED + GREEN).encode())
    return board, wire


def _feed(board, *sequences):
    board.feed_host_data("".join(sequences).encode())


def _shown(board):
    [placement] = board.blitter.current_page.placements()
    return placement


def _frames(board):
    return [frame.rgba for frame in _shown(board).animation.frames]


def test_a_frame_makes_the_image_an_animation_showing_its_first_frame():
    board, wire = _board()
    _feed(board, g("a=f,i=1,s=2,v=1", BLUE + WHITE))
    placement = _shown(board)
    assert _frames(board) == [RED + GREEN, BLUE + WHITE] and placement.image.rgba == RED + GREEN
    animation = placement.animation
    assert (animation.gaps, animation.current, animation.state) == ((0, 40), 0, "stopped")
    assert wire.data == [f"\x1b_Gi=1;OK{ST}"]


def test_an_image_of_one_frame_has_no_animation():
    board, _ = _board()
    assert _shown(board).animation is None


def test_part_of_a_frame_is_laid_over_its_background_colour_blended():
    """kitty's straight-alpha over: half red over opaque blue."""
    board, _ = _board()
    _feed(board, g("a=f,i=1,x=1,s=1,v=1,Y=65535", HALF_RED))
    assert _frames(board)[1] == BLUE + bytes((128, 0, 127, 255))


def test_the_background_is_clear_black_unless_given():
    board, _ = _board()
    _feed(board, g("a=f,i=1,x=1,s=1,v=1", HALF_RED))
    assert _frames(board)[1] == bytes(4) + bytes((255, 0, 0, 128))


def test_x_1_replaces_the_pixels_instead_of_blending():
    board, _ = _board()
    _feed(board, g("a=f,i=1,x=1,s=1,v=1,Y=65535,X=1", HALF_RED))
    assert _frames(board)[1] == BLUE + HALF_RED


def test_a_frame_may_be_laid_over_another():
    board, _ = _board()
    _feed(board, g("a=f,i=1,c=1,x=1,s=1,v=1", BLUE))
    assert _frames(board)[1] == RED + BLUE


def test_r_edits_a_frame_there_is_and_the_screen_shows_it():
    board, _ = _board()
    _feed(board, g("a=f,i=1,r=1,s=1,v=1", BLUE))
    assert _shown(board).image.rgba == BLUE + GREEN and _shown(board).animation is None


@pytest.mark.parametrize(("gap", "kept"), [("z=100,", 100), ("z=-1,", 0), ("", 40)])
def test_a_frames_gap_is_z_none_when_negative_and_40_milliseconds_untold(gap, kept):
    board, _ = _board()
    _feed(board, g(f"a=f,i=1,{gap}s=2,v=1", BLUE + WHITE))
    assert _shown(board).animation.gaps == (0, kept)


def test_a_frame_comes_in_chunks_as_an_image_does():
    board, _ = _board()
    payload = base64.b64encode(BLUE + WHITE).decode()
    _feed(board, f"\x1b_Ga=f,i=1,s=2,v=1,m=1;{payload[:4]}{ST}", f"\x1b_Gm=0;{payload[4:]}{ST}")
    assert _frames(board)[1] == BLUE + WHITE


@pytest.mark.parametrize(
    ("command", "error"),
    [
        ("a=f,i=9,s=1,v=1", "ENOENT:Animation command refers to non-existent image with id: 9 and number: 0"),
        ("a=f,i=1,s=3,v=1", "EINVAL:Frame width 3 larger than image width: 2"),
        ("a=f,i=1,s=1,v=1,c=5", "EINVAL:No frame with number: 5 found"),
    ],
)
def test_a_frame_that_cannot_be_is_refused(command, error):
    board, wire = _board()
    _feed(board, g(command, BLUE * 3))
    assert wire.data[-1].endswith(f";{error}{ST}")


def test_an_indexed_image_cannot_be_animated():
    board, wire = _board()
    _feed(board, g("a=t,i=2,f=8,s=1,v=1", b"\x01"), g("a=f,i=2,s=1,v=1", BLUE))
    assert wire.data[-1] == f"\x1b_Gi=2;EINVAL:Animation is not supported for indexed color images{ST}"


# --- control --- #


def _animated(board):
    _feed(board, g("a=f,i=1,s=2,v=1,q=2", BLUE + WHITE), g("a=f,i=1,s=2,v=1,q=2", WHITE + RED))


def test_c_shows_a_frame():
    board, _ = _board()
    _animated(board)
    _feed(board, g("a=a,i=1,c=2"))
    assert _shown(board).image.rgba == BLUE + WHITE and _shown(board).animation.current == 1


def test_s_plays_it_and_v_says_how_many_times():
    board, _ = _board()
    _animated(board)
    _feed(board, g("a=a,i=1,s=3,v=3"))
    animation = _shown(board).animation
    assert (animation.state, animation.loops, animation.run) == ("looping", 2, 1)
    _feed(board, g("a=a,i=1,s=2"))
    assert (_shown(board).animation.state, _shown(board).animation.run) == ("loading", 1)  # the same run
    _feed(board, g("a=a,i=1,s=1"), g("a=a,i=1,s=3"))
    assert _shown(board).animation.run == 2


def test_a_frame_shown_while_it_plays_starts_a_run_from_there():
    board, _ = _board()
    _animated(board)
    _feed(board, g("a=a,i=1,s=3"), g("a=a,i=1,c=3"))
    assert (_shown(board).animation.current, _shown(board).animation.run) == (2, 2)


def test_r_and_z_set_a_frames_gap():
    board, _ = _board()
    _animated(board)
    _feed(board, g("a=a,i=1,r=1,z=50"), g("a=a,i=1,r=2,z=-5"))
    assert _shown(board).animation.gaps == (50, 0, 40)


# --- composition and deletion --- #


def test_a_c_lays_a_rectangle_of_one_frame_over_anothers():
    board, wire = _board()
    _animated(board)
    _feed(board, g("a=c,i=1,r=1,c=2,w=1,h=1,X=0,x=1,C=1"))
    assert _frames(board)[1] == BLUE + RED and wire.data == [f"\x1b_Gi=1;OK{ST}"]


@pytest.mark.parametrize(
    ("command", "error"),
    [
        ("a=c,i=1,r=5,c=2", "ENOENT:No source frame number 5 exists in image id: 1"),
        ("a=c,i=1,r=1,c=0", "ENOENT:No destination frame number 0 exists in image id: 1"),
        ("a=c,i=1,r=1,c=2,w=1,h=1,x=2", "EINVAL:The destination rectangle is out of bounds"),
        ("a=c,i=1,r=1,c=2,w=2,X=1", "EINVAL:The source rectangle is out of bounds"),
        (
            "a=c,i=1,r=2,c=2,w=2,h=1",
            "EINVAL:The source and destination rectangles overlap and the src and destination frames are the same",
        ),
    ],
)
def test_a_composition_that_cannot_be_is_refused(command, error):
    board, wire = _board()
    _animated(board)
    _feed(board, g(command))
    assert wire.data == [f"\x1b_Gi=1;{error}{ST}"]


def test_d_f_deletes_a_frame_and_the_shown_one_stays_shown():
    board, _ = _board()
    _animated(board)
    _feed(board, g("a=a,i=1,c=3"), g("a=d,d=f,i=1,r=2"))
    assert _frames(board) == [RED + GREEN, WHITE + RED] and _shown(board).animation.current == 1


def test_deleting_the_first_frame_makes_the_next_the_first():
    board, _ = _board()
    _feed(board, g("a=f,i=1,s=2,v=1,q=2", BLUE + WHITE), g("a=d,d=f,i=1"))
    assert _shown(board).image.rgba == BLUE + WHITE and _shown(board).animation is None


def test_an_image_of_one_frame_keeps_it():
    board, _ = _board()
    _feed(board, g("a=d,d=F,i=1"))
    assert _shown(board).image.rgba == RED + GREEN


def test_frames_count_toward_the_quota():
    board, _ = _board()
    _animated(board)
    assert board.kitty_graphics.images[1].size == 3 * 8


# --- playing --- #


def _animation(gaps, state="looping", current=0, loops=0):
    frame = Image(1, 1, RED)
    return Animation((frame,) * len(gaps), gaps, current, state, loops)


@pytest.mark.parametrize(
    ("elapsed", "frame"),
    [(0, 0), (99, 0), (100, 1), (250, 2), (300, 0), (100_000, 1)],
)
def test_a_looping_animation_shows_each_frame_for_its_gap(elapsed, frame):
    assert _animation((100, 100, 100)).frame(elapsed) == frame


def test_a_frame_without_a_gap_is_never_shown_while_it_plays():
    animation = _animation((100, 0, 100))
    assert [animation.frame(t) for t in (0, 100, 199, 200)] == [0, 2, 2, 0]


def test_a_stopped_animation_shows_its_current_frame():
    assert _animation((100, 100), state="stopped", current=1).frame(1000) == 1


def test_loading_waits_at_the_last_frame():
    assert _animation((100, 100), state="loading").frame(1000) == 1


def test_it_stops_on_the_last_frame_the_loopsth_time_it_gets_there():
    """v=3: kitty's max_loops of 2, so it plays through twice."""
    animation = _animation((100, 100), loops=2)
    assert [animation.frame(t) for t in (150, 250, 350, 450, 10_000)] == [1, 0, 1, 1, 1]


def test_it_plays_on_from_its_current_frame():
    assert [_animation((100, 100, 100), current=1).frame(t) for t in (0, 100, 200)] == [1, 2, 0]


def test_an_animation_with_no_gaps_does_not_play():
    assert not _animation((0, 0)).plays and _animation((0, 0)).frame(500) == 0


def test_the_stdio_terminal_plays_an_animation_by_its_clock(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "10")
    monkeypatch.setenv("LINES", "3")
    board = Board(width=10, height=3, model=KITTY)
    terminal = StdioTerminal(board)
    terminal.set_caps(TerminalCaps(color_depth="truecolor", cell_px=(1, 2)))
    board.feed_host_data(g("a=T,i=1,s=1,v=2,q=2", RED * 2).encode())
    board.feed_host_data(g("a=f,i=1,s=1,v=2,z=100,q=2", BLUE * 2).encode())
    board.feed_host_data(g("a=a,i=1,r=1,z=100,s=3").encode())
    venue = Board(width=10, height=3, model=XTERM)
    colours = []
    for now in (0.0, 0.15, 0.25):
        capsys.readouterr()
        terminal.dirty = True
        terminal.next_frame = 0.0
        terminal.tick(now)
        venue.feed_host_data(capsys.readouterr().out.encode())
        style, _ = venue.blitter.current_page.grid[0][0]
        colours.append(style.bg.value)
    assert colours == [(255, 0, 0), (0, 0, 255), (255, 0, 0)]
