"""LockKeys: what the terminal knows of the chrome's locks and of a PC keyboard's lock keys."""

from bittty import KeyEvent, KeyModifiers
from bittty.keyboard.locks import LockKeys, with_locks

M = KeyModifiers


def test_the_terminal_follows_only_a_change_of_the_chromes_lock():
    keys = LockKeys()
    assert keys.follow(KeyEvent("a", M.CAPS_LOCK), pc_keyboard=False) == M.CAPS_LOCK
    assert keys.follow(KeyEvent("b", M.CAPS_LOCK), pc_keyboard=False) == M.NONE
    assert keys.follow(KeyEvent("c"), pc_keyboard=False) == M.CAPS_LOCK


def test_once_the_chrome_reports_a_lock_key_that_key_sets_the_lock_and_not_the_chromes_lock():
    keys = LockKeys()
    keys.saw(KeyEvent("caps_lock"))
    assert keys.follow(KeyEvent("a", M.CAPS_LOCK | M.NUM_LOCK), pc_keyboard=True) == M.NUM_LOCK


def test_caps_lock_tapped_toggles_and_held_over_an_extension_does_not():
    keys = LockKeys()
    keys.caps_lock_key(KeyEvent("caps_lock", event_type="press"))
    assert keys.caps_held
    assert keys.caps_lock_key(KeyEvent("caps_lock", event_type="release"))
    keys.caps_lock_key(KeyEvent("caps_lock", event_type="press"))
    keys.extended = True
    assert not keys.caps_lock_key(KeyEvent("caps_lock", event_type="release")) and not keys.caps_held


def test_a_key_carries_the_terminals_locks_in_place_of_the_chromes():
    event = with_locks(KeyEvent("a", M.SHIFT | M.CAPS_LOCK), M.NUM_LOCK)
    assert event.modifiers == M.SHIFT | M.NUM_LOCK
