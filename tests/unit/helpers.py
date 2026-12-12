"""Small real objects tests plug into a board."""

from bittty.operations import Operation


class Recorder:
    """The simplest chrome: it keeps every present event the board pushes to it."""

    def __init__(self, *, keeps_scrollback=False):
        self.keeps_scrollback = keeps_scrollback
        self.events = []

    def present(self, event):
        self.events.append(event)

    def recall_rows(self, count, columns):
        return ()  # it records the rows sent, and keeps none to give back

    def of(self, kind):
        """The events of one type, in order."""
        return [event for event in self.events if isinstance(event, kind)]


class OperationLog:
    """The simplest parser sink: its registry claims no operation, so it keeps every one."""

    def __init__(self):
        self.operations = []
        self.registry = {}
        self.blitter = self  # the parser clears REP's memory here
        self.last_printed_char = None

    def print_text(self, text):
        self.operations.append(Operation("PRINT", (text,), text))

    def handle_operation(self, operation):
        self.operations.append(operation)
