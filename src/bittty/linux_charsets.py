"""The linux console's reading of characters, as drivers/tty/vt/vt.c and consolemap.c have it.

The console reads the host's bytes one of two ways. In UTF-8 (vc_utf, on from power-on) it decodes
characters and shows them as they are: no G-set applies. When UTF-8 is off (ESC % @), and whenever
it shows controls (vc_disp_ctrl: SO, CSI 3 h, SGR 11 and 12), it takes each byte alone and looks it
up in a map of 256 (vc_translate): the one G0 or G1 holds, or the IBM PC's that SGR 11 and 12 put
in its place. SGR 12 sets each byte's top bit first (vc_toggle_meta).

Which C0 controls act depends on the same things (vc_is_control). Showing controls, all but NUL,
BS, LF, SO, SI, CR, FF and ESC are characters; with UTF-8 off, those from BEL to SI, CAN and SUB
act too, and the rest are characters; in UTF-8 every one acts. DEL is a character only when
controls are shown. A character a map gives below 0x20 shows nothing at all (conv_uni_to_pc).

What a code shows is the font's glyph for it. The font here has every character but the controls
(C0, DEL and C1) and holds the IBM PC's set (code page 437) in its first 256 places, as the VGA's
ROM font and the kernel's own do. Reading bytes, the console shows a code the font lacks by its
place in the font (vc_get_glyph); in UTF-8 it shows the replacement character. U+F000 to U+F0FF
name a place directly (UNI_DIRECT_BASE), and the user's map (ESC ( K) is those, unless loaded.
"""

from __future__ import annotations

import re

from .charsets import LINUX_GRAPHICS

# consolemap.c, IBMPC_MAP: code page 437, with the PC's glyphs over the C0 controls and DEL.
_CP437 = "\0☺☻♥♦♣♠•◘○◙♂♀♪♫☼▶◀↕‼¶§▬↨↑↓→←∟↔▲▼" + bytes(range(0x20, 0x7F)).decode("ascii") + "⌂"
_CP437 += bytes(range(0x80, 0x100)).decode("cp437")
# The font's places, the IBM PC's; the first is blank.
FONT = " " + _CP437[1:]
PLACES = {char: place for place, char in enumerate(_CP437)}  # the place of each of the first 256

# consolemap.c's maps, by the designator vc_setGx takes for each: each byte's code.
MAPS: dict[str, tuple[int, ...]] = {
    "B": tuple(range(256)),  # LAT1_MAP
    "0": tuple(ord(LINUX_GRAPHICS.get(chr(byte), chr(byte))) if byte < 0x80 else byte for byte in range(256)),
    "U": tuple(map(ord, _CP437)),  # IBMPC_MAP
    "K": tuple(range(0xF000, 0xF100)),  # USER_MAP, as it is until a program loads one
}


def _shown_from_bytes(code: int) -> str:
    """What a code a map gives shows, the console reading bytes (vc_get_glyph)."""
    if code < 0x20:
        return ""  # not printable: nothing shows, and the cursor stays
    if 0xF000 <= code <= 0xF0FF:
        return FONT[code - 0xF000]
    if 0x7F <= code <= 0x9F:
        return FONT[code]  # no font has a glyph for it, so its place is shown
    return chr(code)


# For str.translate on the bytes as Latin-1: each map, and each with the top bit set (SGR 12).
TABLES = {name: {byte: _shown_from_bytes(code) for byte, code in enumerate(codes)} for name, codes in MAPS.items()}
META_TABLES = {name: {byte: table[byte | 0x80] for byte in range(256)} for name, table in TABLES.items()}

NUL, BEL, ESC, DEL = "\x00", "\x07", "\x1b", "\x7f"
# The controls that act (vc_is_control): in UTF-8, reading bytes, and showing controls.
UTF8_CONTROLS = "".join(map(chr, range(0x20))) + DEL
BYTE_CONTROLS = NUL + "".join(map(chr, range(0x07, 0x10))) + "\x18\x1a" + ESC + DEL  # CTRL_ACTION
SHOWN_CONTROLS = NUL + "\x08\x0a\x0e\x0f\x0d\x0c" + ESC  # CTRL_ALWAYS

_UTF8_SPECIAL = re.compile("[\x80-\x9f\ud800-\udfff-]")
_ESCAPED_BYTES = re.compile("[\udc80-\udcff]+")
_LONGEST = (0x7F, 0x7FF, 0xFFFF, 0x10FFFF)  # the largest code each length of sequence holds


def _bad_sequences(data: bytes) -> str:
    """vc_translate_unicode on bytes that are not UTF-8: a replacement character for each bad
    sequence, however long, and for one cut short by what follows."""
    shown, expected, length, code = [], 0, 0, 0
    for byte in data:
        if byte & 0xC0 == 0x80 and expected:
            code, length, expected = code << 6 | byte & 0x3F, length + 1, expected - 1
            if not expected:  # a whole one, too long for its code, past Unicode or a surrogate
                shown.append("�")
            continue
        if expected:
            shown.append("�")  # cut short: this byte is read again
        expected, length = 0, 0
        if byte & 0xE0 == 0xC0:
            expected, code = 1, byte & 0x1F
        elif byte & 0xF0 == 0xE0:
            expected, code = 2, byte & 0x0F
        elif byte & 0xF8 == 0xF0:
            expected, code = 3, byte & 0x07
        else:
            shown.append("�")
    if expected:
        shown.append("�")
    return "".join(shown)


def _shown_in_utf8(char: str) -> str:
    """What a code point the font may lack shows in UTF-8: a C1 control or a place past 256, the
    replacement character; a place in the first 256, its glyph."""
    code = ord(char)
    return FONT[code - 0xF000] if 0xF000 <= code <= 0xF0FF else "�"


def shown_in_utf8(text: str) -> str:
    """Decoded text as the console shows it in UTF-8. The bytes the decoder could not decode
    arrive escaped (U+DC80 to U+DCFF, surrogateescape) and are read as vt.c reads them."""
    if not _UTF8_SPECIAL.search(text):
        return text
    text = _ESCAPED_BYTES.sub(lambda run: _bad_sequences(run.group().encode("utf-8", "surrogateescape")), text)
    return _UTF8_SPECIAL.sub(lambda match: _shown_in_utf8(match.group()), text)


def shown_from_bytes(text: str, table: dict[int, str]) -> str:
    """Decoded text as the console shows it reading bytes: each of its bytes through the map."""
    return text.encode("utf-8", "surrogateescape").decode("latin-1").translate(table)
