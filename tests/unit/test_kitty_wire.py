"""The Kitty protocol both ways: what encode_key writes, decode_key reads back as the same key."""

import pytest

from bittty.keyboard.keys import KeyEvent, KeyModifiers
from bittty.keyboard.kitty import ALL_FLAGS, ALTERNATE_FORMS, FUNCTIONAL, decode_key, encode_key

_CHORDS = [KeyModifiers.NONE, KeyModifiers.SHIFT, KeyModifiers.CTRL | KeyModifiers.ALT]


@pytest.mark.parametrize("key", FUNCTIONAL)
def test_every_functional_key_round_trips(key):
    for modifiers in _CHORDS:
        for event_type in ("press", "repeat", "release"):
            event = KeyEvent(key, modifiers, event_type)
            assert decode_key(encode_key(event, ALL_FLAGS)) == event


@pytest.mark.parametrize(
    "event",
    [
        KeyEvent("a", KeyModifiers.SHIFT, text="A", shifted_key="A", base_layout_key="a"),
        KeyEvent("kp_1", text="1"),
        KeyEvent("é", KeyModifiers.ALT, "repeat"),
    ],
)
def test_text_and_alternate_keys_round_trip(event):
    assert decode_key(encode_key(event, ALL_FLAGS)) == event


@pytest.mark.parametrize("key", ALTERNATE_FORMS)
def test_the_specs_alternate_forms_decode(key):
    code, final = ALTERNATE_FORMS[key]
    assert decode_key(f"\x1b[{code}{final}") == KeyEvent(key)


@pytest.mark.parametrize(("raw", "key"), [("\x1bOA", "up"), ("\x1bOH", "home"), ("\x1bOR", "f3")])
def test_xterm_ss3_keys_decode(raw, key):
    assert decode_key(raw) == KeyEvent(key)


def test_ss3_keys_the_protocol_cannot_name_are_not_decoded():
    assert decode_key("\x1bOE") is None  # xterm's Begin: Kitty has only the keypad's


@pytest.mark.parametrize("raw", ["\x1b[97;999u", "\x1b[1114112u", "\x1b[97;1:4u", "\x1b[97;;10u"])
def test_invalid_wire_events_do_not_become_key_events(raw):
    assert decode_key(raw) is None
