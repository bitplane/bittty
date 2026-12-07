"""VTE's termprops (OSC 666), as vteseq.cc's vte_termprop and parse_termprop read them (VTE 0.84).

OSC 666 ; name=value ; name! ; name ; prefix. ; name? ST sets, signals, resets, resets by prefix
and queries properties of the terminal from a registry (termpropsregistry.cc). A value that does
not parse resets its property. BEL ends nothing: the whole control is ignored.
"""

import pytest

from bittty import Board, MemoryConnection
from bittty.marks import Mark
from bittty.model import GNOME, XTERM
from bittty.present import CwdChanged, MarkPlaced, ProgressChanged, TermpropChanged, TitleChanged
from tests.unit.helpers import Recorder

ST = "\x1b\\"


def _board(model=GNOME):
    board = Board(width=20, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    return board, wire, recorder


def _osc(board, *commands, end=ST):
    board.feed_host_data("".join(f"\x1b]{command}{end}" for command in commands).encode())


def _props(*commands, end=ST):
    board, _, recorder = _board()
    _osc(board, *commands, end=end)
    return recorder.of(TermpropChanged)


@pytest.mark.parametrize(
    ("commands", "events"),
    [
        (["666;vte.container.name=box"], [("vte.container.name", "box")]),
        ([r"666;vte.container.name=a\sb\nc\\d"], [("vte.container.name", "a;b\nc\\d")]),
        # an escape it has not is no value: a reset, of nothing yet
        ([r"666;vte.container.name=a\tb"], []),
        (
            ["666;vte.container.name=box", r"666;vte.container.name=a\tb"],
            [("vte.container.name", "box"), ("vte.container.name", None)],
        ),
        (["666;vte.container.name=box", "666;vte.container.name=box"], [("vte.container.name", "box")]),  # unchanged
        (["666;vte.container.name=" + "x" * 1025], []),  # longer than 1024 characters
        (
            ["666;vte.container.name=box", "666;vte.container.name"],
            [("vte.container.name", "box"), ("vte.container.name", None)],
        ),
        (
            ["666;vte.container.name=box;vte.container.runtime=podman", "666;vte.container."],
            [
                ("vte.container.name", "box"),
                ("vte.container.runtime", "podman"),
                ("vte.container.name", None),
                ("vte.container.runtime", None),
            ],
        ),
        (["666;vte.container.name=box", "666;vte.cont."], [("vte.container.name", "box")]),  # not a prefix of a name
        (["666;vte.container.uid=1000"], [("vte.container.uid", 1000)]),
        (["666;vte.container.uid=-1"], []),
        (["666;vte.container.uid=+1"], []),
        (["666;vte.container.uid=18446744073709551616"], []),  # past 64 bits
        (["666;vte.ext.mine=1"], []),  # only an embedder installs vte.ext names
        (["666;vte.cwd=file:///tmp"], []),  # not settable by OSC
    ],
)
def test_properties(commands, events):
    assert _props(*commands) == [TermpropChanged(*event) for event in events]


@pytest.mark.parametrize(
    ("spec", "rgb"),
    [
        ("#abc", (0xAA, 0xBB, 0xCC)),
        ("#a1b2c3", (0xA1, 0xB2, 0xC3)),
        ("#a1b2c3d4", (0xA1, 0xB2, 0xC3)),  # CSS's alpha, which an RGB termprop drops
        ("#123456789", (18, 69, 120)),  # X11's 12 bits a channel
        ("rgb:ff/80/00", (255, 128, 0)),
        ("rgb(255, 0, 50%)", (255, 0, 128)),
        ("rgba(10,20,30,0.5)", (10, 20, 30)),
        ("hsl(120, 100%, 50%)", (0, 255, 0)),
        ("hsl(0, 0%, 25%)", (64, 64, 64)),
        ("#1234", (0x11, 0x22, 0x33)),  # CSS's #rgba
        ("rgb:f/8/0", (255, 136, 0)),
        ("teal", (0, 128, 128)),  # rgb.txt's names, VTE's color-names.hh
        ("Alice Blue", (240, 248, 255)),
        ("gray", (190, 190, 190)),
    ],
)
def test_the_icon_colour(spec, rgb):
    assert _props(f"666;vte.icon.color={spec}") == [TermpropChanged("vte.icon.color", rgb)]


@pytest.mark.parametrize("spec", ["#ab", "rgb:f/80/0", "rgb(1,2)", "rgb(1,2,3,4)", "rgbx(1,2,3)", "nosuch", "teal "])
def test_an_icon_colour_that_cannot_be_read_resets_it(spec):
    assert _props("666;vte.icon.color=#fff", f"666;vte.icon.color={spec}")[-1] == TermpropChanged(
        "vte.icon.color", None
    )


def test_bel_ends_nothing():
    assert _props("666;vte.container.name=box", end="\x07") == []


def test_a_query_is_answered_once_and_empty():
    board, wire, _ = _board()
    _osc(board, "666;vte.container.name?;vte.made.up?;vte.container.uid?x")
    assert wire.data == ["\x1b]666\x1b\\"]


def test_a_query_of_nothing_is_not_answered():
    board, wire, _ = _board()
    _osc(board, "666;vte.container.name?x")
    assert wire.data == []


def test_ris_and_decstr_reset_them():
    board, _, recorder = _board()
    _osc(board, "666;vte.container.name=box")
    board.feed_host_data(b"\x1b[!p")
    _osc(board, "666;vte.container.uid=7")
    board.feed_host_data(b"\x1bc")
    assert recorder.of(TermpropChanged) == [
        TermpropChanged("vte.container.name", "box"),
        TermpropChanged("vte.container.name", None),
        TermpropChanged("vte.container.uid", 7),
        TermpropChanged("vte.container.uid", None),
    ]


def test_other_terminals_have_no_termprops():
    board, wire, recorder = _board(XTERM)
    _osc(board, "666;vte.container.name=box;vte.foo?")
    assert recorder.of(TermpropChanged) == [] and wire.data == []


# --- the shell's signals, which vte.sh sends: marks where they are made --- #


def _marks(*commands):
    board, _, recorder = _board()
    board.feed_host_data(b"ab")
    _osc(board, *commands)
    return [(event.mark, event.column) for event in recorder.of(MarkPlaced)]


@pytest.mark.parametrize(
    ("commands", "marks"),
    [
        # vte.sh's PROMPT_COMMAND: the last command's status, then a prompt to come
        (["666;vte.shell.postexec=1", "666;vte.shell.precmd!"], [Mark("end", status="1"), Mark("prompt")]),
        (["666;vte.shell.preexec!"], [Mark("output")]),  # PS0's, as the command starts
        # postexec is ephemeral: gone once seen, so the same status again is another command's
        (["666;vte.shell.postexec=0", "666;vte.shell.postexec=0"], [Mark("end", status="0"), Mark("end", status="0")]),
        (["666;vte.shell.precmd!;vte.shell.precmd!"], [Mark("prompt")]),  # signalled once
        # a name alone resets only a property with a value, which a signal has not
        (["666;vte.shell.precmd!;vte.shell.precmd"], [Mark("prompt")]),
        (["666;vte.shell.precmd=1"], []),  # it has no value to set
        (["666;vte.shell.precmd!x"], []),
        (["666;vte.shell.postexec=x"], []),
    ],
)
def test_the_shells_signals_are_marks(commands, marks):
    assert _marks(*commands) == [(mark, 2) for mark in marks]


# --- progress: vte.progress.hint and vte.progress.value, which OSC 9 ; 4 sets too --- #


def _progress(*commands, end=ST):
    board, _, recorder = _board()
    _osc(board, *commands, end=end)
    return [(event.state, event.percent) for event in recorder.of(ProgressChanged)]


@pytest.mark.parametrize(
    ("commands", "progress"),
    [
        (["666;vte.progress.value=50"], [("normal", 50)]),
        (["666;vte.progress.hint=2"], []),  # no value, no progress
        (["666;vte.progress.value=50;vte.progress.hint=2"], [("error", 50)]),
        (["666;vte.progress.value=50", "666;vte.progress.hint=4"], [("normal", 50), ("paused", 50)]),
        (["666;vte.progress.value=50", "666;vte.progress.value=101"], [("normal", 50), ("none", 0)]),
        (
            ["666;vte.progress.value=50;vte.progress.hint=3", "666;vte.progress.hint=5"],
            [("indeterminate", 50), ("normal", 50)],
        ),
        (["666;vte.progress.value=50", "666;vte.progress."], [("normal", 50), ("none", 0)]),
        # OSC 9 ; 4 ; state ; percent sets both, as conemu_extension does: error keeps its percent
        (["9;4;1;50"], [("normal", 50)]),
        (["9;4;2;20"], [("error", 20)]),
        (["9;4;1;150"], [("normal", 150)]),  # unbounded, unlike the termprop
        (["9;4;3;50"], [("indeterminate", 0)]),
        (["9;4;4"], [("paused", 0)]),
        (["9;4;1;50", "9;4"], [("normal", 50), ("none", 0)]),  # no state: 0, a reset
        (["9;4;1;50", "9;4;x"], [("normal", 50), ("none", 0)]),
        (["9;4;1;50", "9;4;;7"], [("normal", 50)]),  # an empty state: -1, which is no state
        (["9;4;1;50", "9;4;9;10"], [("normal", 50)]),
        (["9;4;1;50", "9;4;1;50"], [("normal", 50)]),
    ],
)
def test_progress(commands, progress):
    assert _progress(*commands) == progress


def test_bel_ends_no_progress():
    assert _progress("9;4;1;50", end="\x07") == []


# --- vte.cwd, vte.cwf and xterm.title: OSC 7, OSC 6 and the title, which OSC 666 resets --- #


@pytest.mark.parametrize(
    ("uri", "read"),
    # as GLib 2.84's g_uri_parse read them, with G_URI_FLAGS_ENCODED
    [
        ("file:///tmp", True),
        ("FILE:///tmp", True),
        ("file://host/tmp", True),
        ("file:tmp", True),
        ("file:///a b", True),
        ("file://a@b@c/x", True),  # the user ends at the first @
        ("file://h:00065535/x", True),
        ("file://host:/x", True),
        ("file://[fe80::1%25eth0]/x", True),
        ("file://[::1]:5/x", True),
        ("http://host/", False),
        ("/tmp", False),
        ("file:///a%zzb", False),
        ("file:///x%2", False),
        ("file://host:65536/x", False),
        ("file://h:1:2/x", False),  # the port begins at the first :
        ("file://h:+1/x", False),
        ("file://[::1/x", False),
        ("file://[1.2.3.4]/x", False),
        ("file://[::1]x/x", False),
        ("file://[fe80::1%eth0]/x", False),
    ],
)
def test_osc_7_takes_a_file_uri(uri, read):
    board, _, _ = _board()
    _osc(board, "7;" + uri)
    assert board.console.cwd == (uri if read else "")


@pytest.mark.parametrize(
    ("commands", "told"),
    [
        (["7;file:///tmp"], ["file:///tmp"]),
        (["7;file:///tmp", "7;file:///tmp"], ["file:///tmp"]),  # unchanged
        (["7;file:///tmp", "7;"], ["file:///tmp", ""]),
        (["7;file:///tmp", "7"], ["file:///tmp", ""]),
        (["7;file:///tmp", "7;http://x/"], ["file:///tmp", ""]),
        (["7;http://x/", "7;http://x/"], ["", ""]),  # a URI it cannot take resets, told each time
        (["7;"], []),
        (["7;file:///tmp", "666;vte.cwd"], ["file:///tmp", ""]),
        (["7;file:///tmp", "666;vte."], ["file:///tmp", ""]),
        (["7;file:///tmp", "666;vte.cwd=file:///"], ["file:///tmp"]),  # not settable by OSC 666
        (["7;file:///tmp", "666;vte.cwd!"], ["file:///tmp"]),
    ],
)
def test_the_working_directory(commands, told):
    board, _, recorder = _board()
    _osc(board, *commands)
    assert recorder.of(CwdChanged) == [CwdChanged(cwd) for cwd in told]


@pytest.mark.parametrize(
    ("commands", "events"),
    [
        (["6;file:///a.txt"], [("vte.cwf", "file:///a.txt")]),
        (["6;file:///a.txt", "6;"], [("vte.cwf", "file:///a.txt"), ("vte.cwf", None)]),
        (["6;file:///a.txt", "666;vte.cwf"], [("vte.cwf", "file:///a.txt"), ("vte.cwf", None)]),
        (["106;file:///a.txt"], []),
        (["666;vte.cwf=file:///a.txt"], []),
    ],
)
def test_osc_6_is_the_current_file(commands, events):
    assert _props(*commands) == [TermpropChanged(*event) for event in events]


@pytest.mark.parametrize("reset", ["\x1b]666;xterm.title\x1b\\", "\x1b]666;xterm.\x1b\\", "\x1bc", "\x1b[!p"])
def test_the_title_is_reset(reset):
    board, _, recorder = _board()
    _osc(board, "2;mine")
    board.feed_host_data(reset.encode())
    assert board.title.title == "Terminal" and recorder.of(TitleChanged)[-1].title == "Terminal"


def test_ris_and_decstr_reset_the_working_directory_and_file():
    board, _, recorder = _board()
    _osc(board, "7;file:///tmp", "6;file:///a.txt")
    board.feed_host_data(b"\x1b[!p")
    assert board.console.cwd == "" and recorder.of(TermpropChanged)[-1] == TermpropChanged("vte.cwf", None)


def test_xterms_osc_6_is_its_colour_switch():
    board, _, recorder = _board(XTERM)
    _osc(board, "6;1;1")
    assert board.palette.enabled["underline"] and not recorder.of(TermpropChanged)
