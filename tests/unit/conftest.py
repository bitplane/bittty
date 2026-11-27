"""Fixtures shared by the unit tests."""

import pytest

from bittty import Board


@pytest.fixture
def board():
    """A real 80x24 board."""
    return Board(width=80, height=24)


@pytest.fixture
def parser(board):
    """The board's own parser."""
    return board.parser


@pytest.fixture
def real_pty():
    """A real platform-appropriate PTY."""
    pty = Board.get_pty_handler(24, 80)
    yield pty
    pty.close()
