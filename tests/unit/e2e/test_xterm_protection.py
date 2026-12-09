"""ISO and DEC protection, captured from xterm 407 by print-screen.

SPA and DECSCA set the same protected bit on the characters they cover, but each also chooses which
erases honour it. After SPA (ISO), ED, EL and ECH skip protected characters and DECSERA does not.
After DECSCA (DEC), only the selective erases DECSED, DECSEL and DECSERA skip them. DECSTR forgets
the choice, and then every erase erases everything.
"""

import pytest

from bittty import Board
from bittty.model import BITTTY, XTERM

ISO = "ab\x1bVc\x1bWde"  # c is protected by SPA/EPA
DEC = 'ab\x1b[1"qc\x1b[0"qde'  # c is protected by DECSCA
PROTECTIONS = {
    "iso": ISO,
    "dec": DEC,
    "iso then dec": ISO + '\x1b[0"q',
    "dec then iso": DEC + "\x1bV\x1bW",
    "iso then decstr": ISO + "\x1b[!p",
    "dec then decstr": DEC + "\x1b[!p",
}
SKIPPING = {  # the erases that skip protected characters, by the last protection used
    "iso": {"ED", "EL", "ECH", "DECSED", "DECSEL"},
    "dec": {"DECSED", "DECSEL", "DECSERA"},
    "iso then dec": {"DECSED", "DECSEL", "DECSERA"},
    "dec then iso": {"ED", "EL", "ECH", "DECSED", "DECSEL"},
    "iso then decstr": set(),
    "dec then decstr": set(),
}
ERASES = [  # (name, sequence, the line if c survives, the line if it does not)
    ("EL", "\x1b[1;1H\x1b[2K", "  c", ""),
    ("EL", "\x1b[1;1H\x1b[K", "  c", ""),
    ("EL", "\x1b[1;5H\x1b[1K", "  c", ""),
    ("ED", "\x1b[1;1H\x1b[2J", "  c", ""),
    ("ED", "\x1b[1;2H\x1b[J", "a c", "a"),
    ("ED", "\x1b[1;5H\x1b[1J", "  c", ""),
    ("ECH", "\x1b[1;1H\x1b[5X", "  c", ""),
    ("DECSED", "\x1b[1;1H\x1b[?2J", "  c", ""),
    ("DECSEL", "\x1b[1;1H\x1b[?2K", "  c", ""),
    ("DECSERA", "\x1b[1;1;1;5${", "  c", ""),
]


@pytest.mark.parametrize("protection", PROTECTIONS)
@pytest.mark.parametrize(("erase", "sequence", "kept", "erased"), ERASES)
def test_which_erases_skip_protected_characters(protection, erase, sequence, kept, erased):
    board = Board(width=80, height=24, model=XTERM)
    board.feed_host_data((PROTECTIONS[protection] + sequence).encode())
    line = board.blitter.current_page.get_line_text(0).rstrip()
    assert line == (kept if erase in SKIPPING[protection] else erased)


@pytest.mark.parametrize("sequence", [sequence for erase, sequence, _, _ in ERASES if erase == "ED"])
def test_kittys_erase_into_scrollback_leaves_ed_honouring_iso_protection(sequence):
    board = Board(width=80, height=24, model=BITTTY)  # BITTTY has kitty's CSI 22 J as well
    board.feed_host_data((ISO + sequence).encode())
    assert "c" in board.blitter.current_page.get_line_text(0)


def test_iso_erase_display_keeps_protected_characters_and_writing_goes_on():
    board = Board(width=80, height=24, model=XTERM)
    board.feed_host_data(b"ab\x1bVc\x1bW\x1b[1;1H\x1b[2J\x1b[1;1Hx\x1bVy\x1bW\x1b[1;1H\x1b[2K")
    assert board.blitter.current_page.get_line_text(0).rstrip() == " yc"
