"""Small real objects tests plug into a board."""


class Recorder:
    """The simplest chrome: it keeps every present event the board pushes to it."""

    def __init__(self, *, keeps_scrollback=False):
        self.keeps_scrollback = keeps_scrollback
        self.events = []

    def present(self, event):
        self.events.append(event)

    def of(self, kind):
        """The events of one type, in order."""
        return [event for event in self.events if isinstance(event, kind)]
