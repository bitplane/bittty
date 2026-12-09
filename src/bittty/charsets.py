"""Character set mappings for terminal emulation.

Each set maps the code a G-set is invoked for to the character it shows, written as a row of
its chart: a string of positions zipped with a string of what each one shows. A position left
showing itself is left out, so text passes through it unchanged.
"""

_RESERVED = "␦"  # a reserved position, shown as a reversed "?" (as xterm's charsets.h renders them)
_GL94 = "".join(chr(code) for code in range(0x21, 0x7F))  # the 94 positions of a 94-character set


def _chart(positions: str, shown: str) -> dict[str, str]:
    """A set from its chart row: the character each position shows, leaving out those that show themselves."""
    return {code: char for code, char in zip(positions, shown, strict=True) if code != char}


# DEC Special Graphics (ESC ( 0): box drawing and symbols over 5/15-7/14. The scan lines are
# 1, 3, 5 and 7 (o-s), and the HT, FF, CR, LF, NL and VT indicators (b-e, h, i) show as blocks.
DEC_SPECIAL_GRAPHICS = _chart("_`abcdefghijklmnopqrstuvwxyz{|}~", " ◆▒████°±██┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·") | {"0": "█"}

# The Linux console's (consolemap.c, GRAF_MAP): arrows over + , - ., a block over 0 as DEC's, a
# no-break space over _, the indicators as control pictures, and a light shade over h.
LINUX_GRAPHICS = _chart("+,-.0_`abcdefghijklmnopqrstuvwxyz{|}~", "→←↑↓█\xa0◆▒␉␌␍␊°±░␋┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·")

# rxvt-unicode's (screen.C, vt100_0): arrows, a block, a checkerboard and a snowman over A-G, which
# ncurses' acsc for rxvt-unicode draws its arrows and blocks with; the indicators as control
# pictures; and 0 as itself.
RXVT_SPECIAL_GRAPHICS = _chart("ABCDEFG_`abcdefghijklmnopqrstuvwxyz{|}~", "↑↓→←█▚☃ ◆▒␉␌␍␊°±␤␋┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·")

# DEC Supplemental Graphic (ESC ( %5): the upper half of the DEC multinational set, so GL
# code c shows c + 0x80, save DEC's own glyphs and the reserved positions.
DEC_SUPPLEMENTAL = {chr(code): chr(code + 0x80) for code in range(0x21, 0x7F)} | {
    "(": "¤",
    "W": "Œ",
    "]": "Ÿ",
    "w": "œ",
    "}": "ÿ",
    **dict.fromkeys("$&,-./48>P^p~", _RESERVED),
}


def _iso_upper_half(codec: str) -> dict:
    """An ISO 8859 upper half as a 96-character set: GL code c shows the codepage's c + 0x80."""
    return {
        chr(code): bytes([code + 0x80]).decode(codec, errors="replace").replace("�", _RESERVED)
        for code in range(0x20, 0x80)
    }


# ISO 2022 96-character sets (ESC - F, ESC . F, ESC / F). Their designators are stored
# prefixed with "96", since "A" and "B" also name 94-character sets.
ISO_SETS = {
    "96A": _iso_upper_half("latin_1"),  # ISO Latin-1 Supplemental
    "96B": _iso_upper_half("iso8859_2"),  # ISO Latin-2 Supplemental
    "96F": _iso_upper_half("iso8859_7"),  # ISO Greek Supplemental
    "96H": _iso_upper_half("iso8859_8"),  # ISO Hebrew Supplemental
    "96L": _iso_upper_half("iso8859_5"),  # ISO Latin-Cyrillic
    "96M": _iso_upper_half("iso8859_9"),  # ISO Latin-5 Supplemental
}

# The VT5xx sets, from xterm's charsets.h (checked against xterm 407 at VT525 level).

# DEC Cyrillic (ESC ( & 4)
DEC_CYRILLIC = _chart(
    _GL94, "␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦юабцдефгхийклмнопярстужвьызшэщчъЮАБЦДЕФГХИЙКЛМНОПЯРСТУЖВЬЫЗШЭЩЧ"
)

# DEC Greek Supplemental (ESC ( " ?)
DEC_GREEK_SUPPLEMENTAL = _chart(
    _GL94, "¡¢£␦¥␦§¤©ª«␦␦␦␦°±²³␦µ¶·␦¹º»¼½␦¿ϊΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟ␦ΠΡΣΤΥΦΧΨΩάέήί␦όϋαβγδεζηθικλμνξο␦πρστυφχψωςύώ΄␦"
)

# DEC Hebrew Supplemental (ESC ( " 4)
DEC_HEBREW_SUPPLEMENTAL = _chart(
    _GL94, "¡¢£␦¥␦§¨©×«␦␦␦␦°±²³␦µ¶·␦¹÷»¼½␦¿␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦␦אבגדהוזחטיךכלםמןנסעףפץצקרשת␦␦␦␦"
)

# DEC Turkish Supplemental (ESC ( % 0)
DEC_TURKISH_SUPPLEMENTAL = _chart(
    _GL94, "¡¢£␦¥␦§¨©ª«␦␦İ␦°±²³␦µ¶·␦¹º»¼½ı¿ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏĞÑÒÓÔÕÖŒØÙÚÛÜŸŞßàáâãäåæçèéêëìíîïğñòóôõöœøùúûüÿş"
)

# DEC Technical (ESC ( >), a row of its chart per line; a position showing itself (3/8-3/11,
# 5/2, 5/4, 5/5, 6/13 and 7/5) is undefined.
DEC_TECHNICAL = _chart(
    _GL94,
    "√┌─⌠⌡│⌈⌊⌉⌋⎛⎝⎞⎠⎨"  # 2/1-2/15
    "⎬⎲⎳╲╱┐┘❭89:;≤≠≥∫"  # 3/0-3/15
    "∴∝∞÷Δ∇ΦΓ∼≃Θ×Λ⇔⇒≡"  # 4/0-4/15
    "ΠΨRΣTU√ΩΞΥ⊂⊃∩∪∧∨"  # 5/0-5/15
    "¬αβχδεφγηιθκλmν∂"  # 6/0-6/15
    "πψρστuƒωξυζ←↑→↓",  # 7/0-7/14
)

# The VT52 graphics set, as xterm 407 renders it (ESC F in VT52 mode); the 3/, 5/ and 7/
# fractions and the reserved codes have no character and show as blanks.
VT52_GRAPHICS = _chart("_`abcdefghijklmnopqrstuvwxyz{|}~", "  ▮⅟   °±→…÷↓⎺⎺⎻⎻⎼⎼⎽⎽₀₁₂₃₄₅₆₇₈₉¶")

# National replacement character sets (NRCS): ASCII with some of the twelve ISO 646 national
# positions redrawn, so each set is its row of this chart.
_ISO646_NATIONAL = "#@[\\]^_`{|}~"
UK_NATIONAL = _chart(_ISO646_NATIONAL, "£@[\\]^_`{|}~")  # ESC ( A
DUTCH_NATIONAL = _chart(_ISO646_NATIONAL, "£¾ĳ½|^_`¨ƒ¼´")  # ESC ( 4
FINNISH_NATIONAL = _chart(_ISO646_NATIONAL, "#@ÄÖÅÜ_éäöåü")  # ESC ( C or 5
FRENCH_NATIONAL = _chart(_ISO646_NATIONAL, "£à°ç§^_`éùè¨")  # ESC ( R or f
FRENCH_CANADIAN = _chart(_ISO646_NATIONAL, "#àâçêî_ôéùèû")  # ESC ( Q or 9
GERMAN_NATIONAL = _chart(_ISO646_NATIONAL, "#§ÄÖÜ^_`äöüß")  # ESC ( K
ITALIAN_NATIONAL = _chart(_ISO646_NATIONAL, "£§°çé^_ùàòèì")  # ESC ( Y
DANISH_NORWEGIAN = _chart(_ISO646_NATIONAL, "#ÄÆØÅÜ_äæøåü")  # ESC ( E, 6 or `
PORTUGUESE_NATIONAL = _chart(_ISO646_NATIONAL, "#@ÃÇÕ^_`ãçõ~")  # ESC ( % 6
SPANISH_NATIONAL = _chart(_ISO646_NATIONAL, "£§¡Ñ¿^_`°ñç~")  # ESC ( Z
SWEDISH_NATIONAL = _chart(_ISO646_NATIONAL, "#ÉÄÖÅÜ_éäöåü")  # ESC ( H or 7
SWISS_NATIONAL = _chart(_ISO646_NATIONAL, "ùàéçêîèôäöüû")  # ESC ( =
SCS_NATIONAL = _chart(_ISO646_NATIONAL, "#ŽŠĐĆČ_žšđćč")  # Serbo-Croatian, ESC ( % 3
TURKISH_NATIONAL = _chart(_ISO646_NATIONAL, "#İŞÖÇÜ_Ğşöçü") | {"&": "ğ"}  # ESC ( % 2

# The VT510's other national sets redraw the lowercase letters instead.
GREEK_NATIONAL = _chart("abcdefghijklmnopqrstuvwxyz", "ΑΒΓΔΕΖΗΘΙΚΛΜΝΧΟΠΡΣΤΥΦΞΨΩ␦␦")  # ESC ( " >
HEBREW_NATIONAL = _chart("`abcdefghijklmnopqrstuvwxyz", "אבגדהוזחטיךכלםמןנסעףפץצקרשת")  # ESC ( % =
RUSSIAN_NATIONAL = _chart("`abcdefghijklmnopqrstuvwxyz{|}~", "ЮАБЦДЕФГХИЙКЛМНОПЯРСТУЖВЬЫЗШЭЩЧ")  # ESC ( & 5

# SCS designators of the national sets: on terminals with DECNRCM (mode 42) it controls
# whether they are recognized. Older profiles such as the VT100 have no DECNRCM switch and
# retain their model-specific SCS behaviour.
NATIONAL_SETS = {
    "A": UK_NATIONAL,
    "4": DUTCH_NATIONAL,
    "C": FINNISH_NATIONAL,
    "5": FINNISH_NATIONAL,
    "R": FRENCH_NATIONAL,
    "f": FRENCH_NATIONAL,
    "Q": FRENCH_CANADIAN,
    "9": FRENCH_CANADIAN,
    "K": GERMAN_NATIONAL,
    "Y": ITALIAN_NATIONAL,
    "E": DANISH_NORWEGIAN,
    "6": DANISH_NORWEGIAN,
    "`": DANISH_NORWEGIAN,
    "%6": PORTUGUESE_NATIONAL,
    "Z": SPANISH_NATIONAL,
    "H": SWEDISH_NATIONAL,
    "7": SWEDISH_NATIONAL,
    "=": SWISS_NATIONAL,
    "%3": SCS_NATIONAL,
    "%2": TURKISH_NATIONAL,
    '">': GREEK_NATIONAL,
    "%=": HEBREW_NATIONAL,
    "&5": RUSSIAN_NATIONAL,
}

# The VT382's JIS X 0201 sets, as xterm 407 has them (charsets.h; it takes neither for a national set).
# Katakana has nothing past 0x5F but the tilde, which xterm shows as reserved (␦), as it does DEC's.
JIS_ROMAN = {"\\": "¥", "~": "\u203e"}  # ESC ( J
JIS_KATAKANA = {chr(code): chr(code - 0x21 + 0xFF61) for code in range(0x21, 0x60)} | dict.fromkeys(
    map(chr, range(0x60, 0x7E)), "\u2426"
)  # ESC ( I

CHARSETS = {
    "B": {},  # US ASCII (no changes)
    "0": DEC_SPECIAL_GRAPHICS,
    "1": {},  # Alternate ROM (same as ASCII usually)
    "2": {},  # Alternate ROM Special Graphics
    "U": {},  # Linux console: IBM PC ROM / CP437 (passthrough under Unicode)
    "%5": DEC_SUPPLEMENTAL,  # ("<", the user-preferred set, resolves to a set)
    ">": DEC_TECHNICAL,
    "vt52": VT52_GRAPHICS,  # no designator: VT52 mode selects it with ESC F
    "&4": DEC_CYRILLIC,
    '"?': DEC_GREEK_SUPPLEMENTAL,
    '"4': DEC_HEBREW_SUPPLEMENTAL,
    "%0": DEC_TURKISH_SUPPLEMENTAL,
    "I": JIS_KATAKANA,
    "J": JIS_ROMAN,
    **NATIONAL_SETS,
    **ISO_SETS,
}


# Sets DECAUPSS can make the user-preferred supplemental set, by (DECAUPSS Pn, designator):
# Pn 0 names a 94-character set and 1 a 96-character set.
SUPPLEMENTAL_SETS = {(0, name): name for name in ("%5", '"?', '"4', "%0", "&4")} | {
    (1, name.removeprefix("96")): name for name in ISO_SETS
}


# Keyboard languages (DECKBD and the keyboard DSR), and the national replacement set each
# selects for national mode: the VT510 manual's table 8-9 lists. Dutch has none on the VT510,
# though the VT220's had.
KEYBOARD_LANGUAGES = frozenset({*range(17), 19, 22, *range(28, 32), 33, 34, 35, 36, 38, 39, 40})
KEYBOARD_NATIONAL_SETS = {
    2: "A",  # British
    3: "R",  # Flemish
    4: "Q",  # French Canadian
    5: "E",  # Danish
    6: "5",  # Finnish
    7: "K",  # German
    9: "Y",  # Italian
    10: "=",  # Swiss (French)
    11: "=",  # Swiss (German)
    12: "7",  # Swedish
    13: "E",  # Norwegian
    14: "R",  # French/Belgian
    15: "Z",  # Spanish
    16: "%6",  # Portuguese
    19: "%=",  # Hebrew
    22: '">',  # Greek
    29: "%2",  # Turkish Q
    30: "%2",  # Turkish F
    38: "%3",  # SCS
    39: "&5",  # Russian
    28: "Q",  # Canadian (English)
    40: "Z",  # Latin American
}


def get_charset(designator: str) -> dict:
    """Get character set mapping for a designator."""
    return CHARSETS.get(designator, {})
