"""The parser: host text in, operations out.

The ground scanner (core) splits text into printable runs, controls and escape
sequences; each kind of sequence has its table, from sequence to operation:

- csi: control sequences (cursor movement, editing, modes, reports)
- osc: operating system commands (titles, colours, clipboard, notifications)
- escape: ESC and one or two characters (index, save cursor, charset designation)
- dcs: device control strings (status requests, macros, user-defined keys)
"""

from .core import Parser

__all__ = ["Parser"]
