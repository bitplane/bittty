"""The parser: host text in, operations out.

The ground scanner (core) splits text into printable runs, controls and escape
sequences; each kind of sequence has its table, from sequence to operation:

- csi: control sequences (cursor movement, editing, modes, reports)
- osc: operating system commands (titles, colours, clipboard, notifications)
- escape: ESC and one or two characters (index, save cursor, charset designation)
- dcs: device control strings (status requests, macros, user-defined keys, sixel)
- apc: application program commands (kitty graphics)

A control string is kept whole until its end, up to the parser's `max_string_size`,
and then becomes one operation, unless its header hooks a function whose data goes to
its device as it arrives, as sixel's does (`operations.StringReceiver`): DEC's hook, put
and unhook. Such data has no size limit, as it is never kept.
"""

from .core import Parser

__all__ = ["Parser"]
