"""docs/DEC_private.md is generated from the mode specs and the models; it must not go stale."""

from pathlib import Path

from bittty.mode_table import MARKER, prose_of, render

DOC = Path(__file__).parents[2] / "docs" / "DEC_private.md"


def test_the_committed_mode_table_is_current():
    text = DOC.read_text()
    assert render(prose_of(text)) == text, "stale: run python -m bittty.mode_table"


def test_the_prose_above_the_marker_is_kept():
    document = render("# Modes\n\nHand-written.\n")
    assert document.startswith(f"# Modes\n\nHand-written.\n\n{MARKER}\n")


def _row(document, number, origin):
    return next(line for line in document.splitlines() if line.startswith(f"| {number} | {origin} |"))


def test_each_terminal_column_says_how_that_terminal_has_the_mode():
    document = render("")
    header = next(line for line in document.splitlines() if line.startswith("| Mode |"))
    columns = [cell.strip() for cell in header.strip("|").split("|")]

    def cell(number, origin, model):
        cells = [cell.strip() for cell in _row(document, number, origin).strip("|").split("|")]
        return cells[columns.index(model)]

    assert cell(7, "DEC", "vt100") == "on"  # DECAWM: the host changes it, set at power-on
    assert cell(1048, "xterm", "xterm") == "✓"  # save cursor: an action, with no state
    assert cell(8, "DEC", "xterm") == "=4"  # DECARM: xterm reports it permanently reset
    assert cell(1036, "xterm", "linux") == "(on)"  # Alt sends ESC, which the host cannot see
    assert cell(1036, "xterm", "vt100") == ""
    assert _row(document, 38, "DEC").split("|")[4].strip() == "X"  # DECTEK: known, not implemented
