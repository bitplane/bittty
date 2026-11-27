"""Inert-select cluster: raw 8-bit C1, SPA/EPA, S7C1T/S8C1T, and ANSI level."""

import pytest

from bittty import Board


def _term(width=10, height=3):
    board = Board(width=width, height=height)
    return board, board.parser


# --- raw 8-bit C1 format controls --- #


def test_raw_8bit_c1_index_and_reverse_index():
    board, parser = _term()
    board.cursor.set_position(0, 1)
    parser.feed("\x84")  # IND (8-bit) — line feed
    assert board.cursor.y == 2
    parser.feed("\x8d")  # RI (8-bit) — reverse index
    assert board.cursor.y == 1


def test_raw_8bit_c1_hts_sets_tab_stop():
    board, parser = _term(width=20)
    board.cursor.set_position(5, 0)
    parser.feed("\x88")  # HTS (8-bit)
    board.cursor.set_position(0, 0)
    parser.feed("\t")
    assert board.cursor.x == 5


# --- SPA / EPA protected area --- #


def test_spa_epa_toggle_protection():
    board, parser = _term()
    parser.feed("\x1bV")  # SPA (ESC V) — start protected area
    assert board.style.current.protected is True
    parser.feed("\x1bW")  # EPA (ESC W) — end protected area
    assert board.style.current.protected is None


def test_spa_8bit_form():
    board, parser = _term()
    parser.feed("\x96")  # SPA (8-bit)
    assert board.style.current.protected is True


# --- S7C1T / S8C1T and ANSI conformance --- #


def test_c1_transmission_select():
    board, parser = _term()
    parser.feed("\x1b G")  # ESC SP G — S8C1T
    assert board.c1_eightbit is True
    parser.feed("\x1b F")  # ESC SP F — S7C1T
    assert board.c1_eightbit is False


@pytest.mark.parametrize(("level", "text"), [("L", "ñ"), ("M", "ñ"), ("N", "─")])
def test_ansi_conformance_level_designates_and_invokes(level, text):
    """Every level puts ASCII in G0 and invokes it into GL; levels 1 and 2 put Latin-1 in G1, into GR."""
    board, parser = _term()
    parser.feed("\x1b(0\x1b)0\x0e")  # DEC Special Graphics in G0 and G1, G1 invoked into GL
    parser.feed(f"\x1b {level}q\x0eq")  # the level; then G1 into GL again
    assert board.blitter.current_page.get_line_text(0).rstrip() == "q" + text
    assert board.charset.gr == (1 if level in "LM" else 2)
