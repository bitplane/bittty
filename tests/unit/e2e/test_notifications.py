"""Desktop notifications, as kitty's notifications.py reads them: iTerm2's OSC 9 (a title), rxvt's
OSC 777 ; notify (a title and body), and kitty's own OSC 99, in chunks, with ids, replies and icons.
And ConEmu's progress, OSC 9 ; 4, as kitty's progress.py keeps it."""

import base64

import pytest

from bittty import Board, MemoryConnection, TerminalCaps
from bittty.model import BITTTY, KITTY, XTERM
from bittty.present import CwdChanged, Notification, NotificationClosed, ProgressChanged
from tests.unit.helpers import Recorder

ST = "\x1b\\"


def _board(model=KITTY):
    board = Board(width=20, height=3, model=model)
    wire = MemoryConnection()
    board.host.attach(wire)
    recorder = Recorder()
    board.display.attach(recorder)
    return board, wire, recorder


def _osc(board, *commands):
    board.feed_host_data("".join(f"\x1b]{command}{ST}" for command in commands).encode())


def _b64(text):
    return base64.b64encode(text.encode() if isinstance(text, str) else text).decode()


def _shown(*commands, model=KITTY):
    board, _, recorder = _board(model)
    _osc(board, *commands)
    return recorder.of(Notification)


def test_iterm2s_osc_9_is_a_title():
    assert _shown("9;Build finished") == [Notification("Build finished")]


def test_rxvts_osc_777_is_a_title_and_body():
    assert _shown("777;notify;Done;All good; really") == [Notification("Done", "All good; really")]


@pytest.mark.parametrize("text", ["4;1;50", "9;C:\\src", "12", "1;500", "5"])  # progress, cwd, prompt, sleep
def test_conemus_osc_9_commands_are_not_notifications(text):
    """ConEmu numbers its OSC 9 commands 1 to 12; kitty and Windows Terminal take them from it."""
    assert _shown(f"9;{text}") == []


def test_osc_777_is_a_notification_only_for_notify():
    """VTE's precmd, preexec and container commands are not notifications."""
    assert _shown("777;precmd", "777;preexec", "777;container;push;fedora") == []


def test_kittys_simplest_notification():
    assert _shown("99;;Hello world") == [Notification("Hello world")]


def test_a_title_and_body_in_two_chunks():
    assert _shown("99;i=1:d=0;Hello world", "99;i=1:p=body;This is cool") == [
        Notification("Hello world", "This is cool", id="1")
    ]


def test_chunks_of_one_payload_are_joined():
    assert _shown("99;i=1:d=0;Hel", "99;i=1:d=0;lo ", "99;i=1;world") == [Notification("Hello world", id="1")]


@pytest.mark.parametrize("split", ["before", "after"])
def test_base64_chunked_before_or_after_encoding(split):
    """kitty: base64 may be cut before encoding (each chunk padded) or after (anywhere)."""
    if split == "before":
        chunks = [_b64("Hel"), _b64("lo")]
    else:
        whole = _b64("Hello")
        chunks = [whole[:3], whole[3:]]
    commands = [f"99;i=1:d=0:e=1;{chunks[0]}", f"99;i=1:e=1;{chunks[1]}"]
    assert _shown(*commands) == [Notification("Hello", id="1")]


def test_a_body_with_no_title_is_the_title():
    assert _shown("99;i=1:p=body;Only a body") == [Notification("Only a body", id="1")]


def test_a_notification_with_nothing_to_say_is_not_shown():
    assert _shown("99;i=1:p=body;") == []


def test_control_characters_are_taken_out_of_the_text():
    text = _b64("two\nlines\x07")
    assert _shown(f"99;e=1;{text}") == [Notification("twolines")]


def test_a_different_id_drops_the_unfinished_one():
    """The spec chunks by id. (kitty's set_payload carries the text over whatever the id.)"""
    assert _shown("99;i=1:d=0;Lost", "99;i=2;Kept") == [Notification("Kept", id="2")]


def test_the_metadata():
    application, kind, other, icon, sound = (_b64(text) for text in ("vim", "im.received", "x.y", "error", "silent"))
    metadata = f"i=1:u=2:o=unfocused:a=report,-focus:w=5000:c=1:f={application}:t={kind}:t={other}:n={icon}:s={sound}"
    assert _shown(f"99;{metadata};Hi") == [
        Notification(
            "Hi",
            id="1",
            urgency=2,
            occasion="unfocused",
            actions=frozenset({"report"}),
            expires=5000,
            application="vim",
            types=("im.received", "x.y"),
            icon_names=("error",),
            sound="silent",
            reports_close=True,
        )
    ]


def test_an_id_is_cleaned_before_it_is_sent_back():
    """kitty: only a-z A-Z 0-9 - _ + . survive in an id, as it goes back to the child in replies."""
    assert _shown("99;i=a/b$c;Hi")[0].id == "abc"


def test_unknown_keys_and_values_are_ignored():
    assert _shown("99;i=1:z=9:u=7:o=never;Hi") == [Notification("Hi", id="1")]


def test_buttons():
    shown = _shown("99;i=1:d=0;Pick", "99;i=1:p=buttons;Yes\u2028No\u2028")
    assert shown[0].buttons == ("Yes", "No")


def test_an_icons_data_is_kept_by_its_key_for_later_notifications():
    png = b"\x89PNG not really"
    shown = _shown(f"99;i=1:d=0:g=logo:p=icon:e=1;{_b64(png)}", "99;i=1;With an icon", "99;i=2:g=logo;Again")
    assert [n.icon for n in shown] == [png, png]


def test_the_query_says_what_the_protocol_does():
    board, wire, recorder = _board()
    _osc(board, "99;i=q:p=?;")
    assert recorder.of(Notification) == []
    assert wire.data == [
        "\x1b]99;i=q:p=?;a=focus,report:o=always,unfocused,invisible:u=0,1,2:p=title,body,?,close,icon,alive,buttons"
        ":w=1:s=system,silent,error,info,question,warn,warning\x1b\\"
    ]


def test_the_query_offers_close_reports_when_the_chrome_tracks_closing():
    board, wire, _ = _board()
    board.set_caps(TerminalCaps(notification_closes=True))
    _osc(board, "99;p=?;")
    assert ":c=1:" in wire.data[-1] and wire.data[-1].startswith("\x1b]99;i=0:p=?;")


@pytest.mark.parametrize(
    ("metadata", "button", "reply"),
    [
        ("i=1:a=report", 0, ["\x1b]99;i=1;\x1b\\"]),
        ("i=1:a=report", 2, ["\x1b]99;i=1;2\x1b\\"]),
        ("a=report", 0, ["\x1b]99;i=0;\x1b\\"]),  # no id: kitty answers i=0
        ("i=1", 0, []),  # focus only, the default
    ],
)
def test_activating_a_notification_is_reported_when_asked(metadata, button, reply):
    board, wire, recorder = _board()
    _osc(board, f"99;{metadata};Hi")
    board.display.notification_activated(recorder.of(Notification)[0], button)
    assert wire.data == reply


def test_closing_is_reported_when_asked():
    board, wire, recorder = _board()
    board.set_caps(TerminalCaps(notification_closes=True))
    _osc(board, "99;i=1:c=1;Asked", "99;i=2;Not asked")
    for notification in recorder.of(Notification):
        board.display.notification_closed(notification)
    assert wire.data == ["\x1b]99;i=1:p=close;\x1b\\"]


def test_a_chrome_that_cannot_see_closing_says_so_at_once():
    board, wire, _ = _board()
    _osc(board, "99;i=1:c=1;Hi")
    assert wire.data == ["\x1b]99;i=1:p=close;untracked\x1b\\"]


def test_the_child_closes_a_notification_by_its_id():
    board, _, recorder = _board()
    _osc(board, "99;i=1;Hi", "99;i=1:p=close;", "99;p=close;")
    assert recorder.of(NotificationClosed) == [NotificationClosed("1")]


def test_the_alive_query_lists_what_is_still_open():
    board, wire, recorder = _board()
    board.set_caps(TerminalCaps(notification_closes=True))
    _osc(board, "99;i=1;One", "99;i=2;Two", "99;Three")
    board.display.notification_closed(recorder.of(Notification)[0])
    _osc(board, "99;i=q:p=alive;")
    assert wire.data == ["\x1b]99;i=q:p=alive;2\x1b\\"]


def test_xterm_has_no_osc_99():
    board, wire, recorder = _board(XTERM)
    _osc(board, "99;;Hello", "99;i=q:p=?;")
    assert recorder.of(Notification) == [] and wire.data == []


def _progress(*commands):
    board, _, recorder = _board(BITTTY)
    _osc(board, *commands)
    return recorder.of(ProgressChanged)


@pytest.mark.parametrize(
    ("commands", "progress"),
    [
        (["9;4;1;50"], ("normal", 50)),
        (["9;4;1;150"], ("normal", 100)),
        (["9;4;1;50", "9;4;4"], ("paused", 50)),  # paused keeps the percent unless given one
        (["9;4;1;50", "9;4;4;70"], ("paused", 70)),
        (["9;4;1;50", "9;4;2"], ("error", 0)),
        (["9;4;3"], ("indeterminate", 0)),
        (["9;4;1;50", "9;4;0"], ("none", 0)),
    ],
)
def test_conemus_progress(commands, progress):
    assert _progress(*commands)[-1] == ProgressChanged(*progress)


@pytest.mark.parametrize("command", ["9;4", "9;4;x", "9;4;9;10"])
def test_progress_that_cannot_be_read_is_ignored(command):
    assert _progress(command) == []


@pytest.mark.parametrize(
    ("path", "uri"),
    [("/home/me/src", "file:///home/me/src"), ('"/tmp/a b"', "file:///tmp/a%20b"), ("C:\\src", "file:///C:/src")],
)
def test_conemus_working_directory_is_a_file_uri(path, uri):
    board, _, recorder = _board(BITTTY)
    _osc(board, f"9;9;{path}")
    assert recorder.of(CwdChanged) == [CwdChanged(uri)]


def test_a_relative_working_directory_means_nothing():
    board, _, recorder = _board(BITTTY)
    _osc(board, "9;9;src")
    assert recorder.of(CwdChanged) == []
