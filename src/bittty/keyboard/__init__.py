"""Keyboard facts and their wire encodings.

- keys: what the chrome reports — KeyEvent and KeyModifiers, with no wire format in them
- keymap: how a terminal model encodes its non-text keys, as KeyMap data
- styles: xterm's selectable legacy keyboards (modes 1050-1061), as KeyMaps
- kitty: the Kitty keyboard protocol both ways (encode_key for the keyboard device, decode_key
  for a chrome reading an outer terminal), and KittyStack, one screen's negotiated flags
- xterm: the XTMODKEYS/XTFMTKEYS resources and the extended keys they govern
- udk: DEC user-defined keys (DECUDK/DECPKA) and their memory
- position: DECKPM's key position reports and DECSMKR
- leds: the LEDs the host lights with DECLL
- locks: the Lock key's style (DECSLCK)
- buffer: what a terminal keeps of the keys typed while the host's XOFF stops its line

The keyboard *device* (bittty.devices.keyboard) is the card that uses them: it routes keys
and answers the host, while the state and its rules live here.
"""

from .keymap import KeyMap
from .keys import KeyEvent, KeyModifiers
from .styles import KeyboardStyle

__all__ = ["KeyEvent", "KeyMap", "KeyModifiers", "KeyboardStyle"]
