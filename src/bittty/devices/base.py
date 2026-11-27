"""Base class shared by board devices."""


class Device:
    """A card on the board: the operations it handles, by name. The board merges every card's table."""

    handlers: dict
