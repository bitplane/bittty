"""PNG decoding: images built here, sample by sample, and checked against what each pixel should be."""

import random
import struct
import zlib

import pytest

from bittty.graphics.png import ADAM7, MAX_SIDE, SIGNATURE, decode_png

SAMPLES = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
FORMATS = [(0, 1), (0, 2), (0, 4), (0, 8), (0, 16), (2, 8), (2, 16), (3, 1), (3, 2), (3, 4), (3, 8)]
FORMATS += [(4, 8), (4, 16), (6, 8), (6, 16)]
PALETTE = bytes(random.Random(3).randrange(256) for _ in range(256 * 3))


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def header(width, height, depth, colour, interlace=0):
    return chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace))


def pack(row, depth):
    """One row of sample values as scanline bytes, padded to a whole byte."""
    if depth == 16:
        return b"".join(struct.pack(">H", v) for v in row)
    if depth == 8:
        return bytes(row)
    bits = "".join(format(v, f"0{depth}b") for v in row)
    bits += "0" * (-len(bits) % 8)
    return bytes(int(bits[i : i + 8], 2) for i in range(0, len(bits), 8))


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def apply_filter(kind, row, prior, bpp):
    """The encoder's side: each byte as its difference from the filter's prediction."""
    out = bytearray()
    for i, x in enumerate(row):
        a = row[i - bpp] if i >= bpp else 0
        b = prior[i]
        c = prior[i - bpp] if i >= bpp else 0
        predict = (0, a, b, (a + b) // 2, paeth(a, b, c))[kind]
        out.append((x - predict) & 255)
    return bytes([kind]) + bytes(out)


def scanlines(pixels, depth, colour, filters):
    """Pixels (rows of sample tuples) as filtered scanlines; filters cycle down the rows."""
    rows = [pack([v for pixel in row for v in pixel], depth) for row in pixels]
    bpp = max(1, SAMPLES[colour] * depth // 8)
    prior = bytes(len(rows[0])) if rows else b""
    out = b""
    for i, row in enumerate(rows):
        out += apply_filter(filters[i % len(filters)], row, prior, bpp)
        prior = row
    return out


def adam7(pixels):
    """The seven passes' sub-images, empty ones left out."""
    passes = []
    for x0, y0, dx, dy in ADAM7:
        sub = [row[x0::dx] for row in pixels[y0::dy]]
        if sub and sub[0]:
            passes.append(sub)
    return passes


def make_png(pixels, depth, colour, filters=(0,), interlace=0, extra=b"", parts=1, plte=None):
    height, width = len(pixels), len(pixels[0])
    if interlace:
        raw = b"".join(scanlines(sub, depth, colour, filters) for sub in adam7(pixels))
    else:
        raw = scanlines(pixels, depth, colour, filters)
    data = zlib.compress(raw)
    step = -(-len(data) // parts)
    idats = b"".join(chunk(b"IDAT", data[i : i + step]) for i in range(0, max(len(data), 1), step))
    if plte is None and colour == 3:
        plte = PALETTE[: 3 << depth] if depth < 8 else PALETTE
    palette = chunk(b"PLTE", plte) if plte is not None else b""
    return SIGNATURE + header(width, height, depth, colour, interlace) + palette + extra + idats + chunk(b"IEND", b"")


def random_pixels(width, height, depth, colour, seed=0):
    rng = random.Random(seed)
    top = (1 << depth) - 1
    return [[tuple(rng.randint(0, top) for _ in range(SAMPLES[colour])) for _ in range(width)] for _ in range(height)]


def expected(pixels, depth, colour, alpha=None, key=None):
    """What each pixel should decode to, one pixel at a time."""
    out = bytearray()
    for row in pixels:
        for pixel in row:
            if colour == 3:
                i = pixel[0]
                rgba = (*PALETTE[i * 3 : i * 3 + 3], alpha[i] if alpha and i < len(alpha) else 255)
            else:
                v = [p >> 8 if depth == 16 else p * 255 // ((1 << depth) - 1) for p in pixel]
                if colour in (0, 4):
                    v = [v[0]] * 3 + v[1:]
                if len(v) == 3:
                    v.append(0 if key is not None and tuple(pixel) == key else 255)
                rgba = v
            out.extend(rgba)
    return bytes(out)


def rgba_at(rgba, width, x, y):
    i = (y * width + x) * 4
    return tuple(rgba[i : i + 4])


@pytest.mark.parametrize("colour, depth", FORMATS)
@pytest.mark.parametrize("width, height", [(1, 1), (7, 3), (9, 2), (16, 4)])
def test_every_colour_type_at_every_depth(colour, depth, width, height):
    pixels = random_pixels(width, height, depth, colour)
    assert decode_png(make_png(pixels, depth, colour)) == (width, height, expected(pixels, depth, colour))


@pytest.mark.parametrize("kind", [0, 1, 2, 3, 4], ids=["none", "sub", "up", "average", "paeth"])
@pytest.mark.parametrize("colour, depth", [(0, 1), (0, 8), (3, 4), (4, 8), (2, 8), (6, 8), (2, 16), (6, 16)])
def test_every_filter(kind, colour, depth):
    pixels = random_pixels(11, 5, depth, colour, seed=kind)
    assert decode_png(make_png(pixels, depth, colour, filters=(kind,)))[2] == expected(pixels, depth, colour)


@pytest.mark.parametrize("colour, depth", [(0, 8), (2, 8), (6, 8), (6, 16), (3, 2)])
def test_filters_change_from_row_to_row(colour, depth):
    pixels = random_pixels(13, 12, depth, colour)
    png = make_png(pixels, depth, colour, filters=(4, 0, 3, 1, 2, 4, 3, 3, 1, 0, 2, 2))
    assert decode_png(png)[2] == expected(pixels, depth, colour)


def test_filters_wrap_around_mod_256():
    pixels = [[(250,), (10,), (255,), (0,)], [(5,), (255,), (0,), (128,)]]
    for kind in range(5):
        assert decode_png(make_png(pixels, 8, 0, filters=(kind,)))[2] == expected(pixels, 8, 0)


def test_a_smooth_paeth_image_picks_each_neighbour():
    pixels = [[((x * 7 + y * 3) % 256, (x * y) % 256, (255 - x * 5) % 256) for x in range(20)] for y in range(20)]
    assert decode_png(make_png(pixels, 8, 2, filters=(4,)))[2] == expected(pixels, 8, 2)


@pytest.mark.parametrize("colour, depth", FORMATS)
@pytest.mark.parametrize("width, height", [(1, 1), (2, 2), (5, 5), (9, 9), (3, 10), (17, 3), (8, 8)])
def test_adam7_decodes_to_the_same_image(colour, depth, width, height):
    pixels = random_pixels(width, height, depth, colour, seed=width * height)
    plain = decode_png(make_png(pixels, depth, colour))
    assert decode_png(make_png(pixels, depth, colour, filters=(0, 1, 2, 3, 4), interlace=1)) == plain
    assert plain[2] == expected(pixels, depth, colour)


def test_adam7_puts_every_pixel_in_its_place():
    pixels = [[(y * 9 + x,) for x in range(9)] for y in range(9)]  # all different
    rgba = decode_png(make_png(pixels, 8, 0, interlace=1))[2]
    assert [rgba_at(rgba, 9, x, y)[0] for y in range(9) for x in range(9)] == list(range(81))


@pytest.mark.parametrize("depth, key", [(1, 1), (2, 2), (4, 9), (8, 77), (16, 0x1234)])
def test_trns_makes_one_grey_transparent(depth, key):
    pixels = [[(key,), (key - 1,)], [(0,), (key,)]]
    rgba = decode_png(make_png(pixels, depth, 0, extra=chunk(b"tRNS", struct.pack(">H", key))))[2]
    assert rgba == expected(pixels, depth, 0, key=(key,))
    assert [rgba[i] for i in (3, 7, 11, 15)] == [0, 255, 255, 0]


def test_a_16_bit_key_matches_all_16_bits():
    pixels = [[(0x1234,), (0x1235,), (0x1334,)]]
    rgba = decode_png(make_png(pixels, 16, 0, extra=chunk(b"tRNS", struct.pack(">H", 0x1234))))[2]
    assert rgba == bytes([0x12, 0x12, 0x12, 0, 0x12, 0x12, 0x12, 255, 0x13, 0x13, 0x13, 255])


@pytest.mark.parametrize("depth", [8, 16])
def test_trns_makes_one_rgb_colour_transparent(depth):
    key = (1, 2, 3) if depth == 8 else (0x0102, 0x0304, 0x0506)
    pixels = [[key, (key[0], key[1], 0), (3, 2, 1)], [(0, 0, 0), key, (key[2], key[1], key[0])]]
    rgba = decode_png(make_png(pixels, depth, 2, extra=chunk(b"tRNS", struct.pack(">3H", *key))))[2]
    assert rgba == expected(pixels, depth, 2, key=key)
    assert rgba[3::4] == bytes([0, 255, 255, 255, 0, 255])


def test_trns_gives_palette_entries_alpha_and_the_rest_stay_opaque():
    pixels = [[(0,), (1,), (2,), (3,)]]
    rgba = decode_png(make_png(pixels, 2, 3, extra=chunk(b"tRNS", bytes([0, 128]))))[2]
    assert rgba[3::4] == bytes([0, 128, 255, 255])
    assert rgba == expected(pixels, 2, 3, alpha=[0, 128])


def test_trns_is_ignored_for_colour_types_that_have_alpha():
    pixels = [[(10, 20)]]
    assert decode_png(make_png(pixels, 8, 4, extra=chunk(b"tRNS", b"\0\x0a")))[2] == bytes([10, 10, 10, 20])


@pytest.mark.parametrize(
    "depth, value, grey", [(1, 1, 255), (2, 1, 85), (2, 2, 170), (4, 1, 17), (4, 15, 255), (16, 0xABCD, 0xAB)]
)
def test_grey_scales_to_8_bits(depth, value, grey):
    assert decode_png(make_png([[(value,)]], depth, 0))[2] == bytes([grey, grey, grey, 255])


def test_16_bit_rgba_keeps_the_high_byte():
    assert decode_png(make_png([[(0x1234, 0x5678, 0x9ABC, 0xDEF0)]], 16, 6))[2] == bytes([0x12, 0x56, 0x9A, 0xDE])


def test_a_short_palette_is_enough_for_the_indices_used():
    rgba = decode_png(make_png([[(1,), (0,)]], 8, 3, plte=b"\1\2\3\4\5\6"))[2]
    assert rgba == bytes([4, 5, 6, 255, 1, 2, 3, 255])


@pytest.mark.parametrize("parts", [2, 3, 10, 50])
def test_image_data_split_across_idats(parts):
    pixels = random_pixels(10, 10, 8, 6)
    assert decode_png(make_png(pixels, 8, 6, parts=parts))[2] == expected(pixels, 8, 6)


def test_empty_idats_are_fine():
    pixels = [[(1, 2, 3)]]
    png = make_png(pixels, 8, 2)
    idat = png.index(b"IDAT") - 4
    png = png[:idat] + chunk(b"IDAT", b"") + png[idat:]
    assert decode_png(png)[2] == bytes([1, 2, 3, 255])


def test_ancillary_chunks_are_skipped():
    extra = chunk(b"gAMA", struct.pack(">I", 45455)) + chunk(b"tEXt", b"Comment\0hello") + chunk(b"zzZz", b"?")
    pixels = [[(1, 2, 3)]]
    assert decode_png(make_png(pixels, 8, 2, extra=extra))[2] == bytes([1, 2, 3, 255])


def test_a_suggested_palette_on_an_rgb_image_is_ignored():
    pixels = [[(1, 2, 3)]]
    assert decode_png(make_png(pixels, 8, 2, plte=b"\xff\xff\xff"))[2] == bytes([1, 2, 3, 255])


def test_a_bomb_is_inflated_only_as_far_as_the_image():
    data = zlib.compress(b"\0" * 20_000_000)
    png = SIGNATURE + header(1, 1, 8, 0) + chunk(b"IDAT", data) + chunk(b"IEND", b"")
    assert decode_png(png) == (1, 1, b"\0\0\0\xff")


def test_an_oversized_image_is_refused_before_inflating():
    png = SIGNATURE + header(MAX_SIDE + 1, 1, 8, 0) + chunk(b"IDAT", b"not zlib") + chunk(b"IEND", b"")
    with pytest.raises(ValueError, match="larger than"):
        decode_png(png)


def test_the_largest_side_is_allowed():
    png = make_png([[(7,)] * MAX_SIDE], 8, 0)
    width, height, rgba = decode_png(png)
    assert (width, height, rgba[-4:]) == (MAX_SIDE, 1, b"\7\7\7\xff")


def _good():
    return make_png([[(1, 2, 3), (4, 5, 6)]], 8, 2)


def _without(png, kind):
    i = png.index(kind) - 4
    length = struct.unpack_from(">I", png, i)[0]
    return png[:i] + png[i + 12 + length :]


def _with_ihdr(body):
    return SIGNATURE + chunk(b"IHDR", body) + _good()[33:]


def _with_header(width=2, height=1, depth=8, colour=2, compression=0, filtering=0, interlace=0):
    return _with_ihdr(struct.pack(">IIBBBBB", width, height, depth, colour, compression, filtering, interlace))


def _idat(raw, width=1, height=1, depth=8, colour=0, compressed=None):
    data = compressed if compressed is not None else zlib.compress(raw)
    return SIGNATURE + header(width, height, depth, colour) + chunk(b"IDAT", data) + chunk(b"IEND", b"")


def _flip_crc(png):
    return png[:29] + bytes([png[29] ^ 1]) + png[30:]


MALFORMED = {
    "empty": (b"", "signature"),
    "bad signature": (b"\x89PNG\r\n\x1a\r" + _good()[8:], "signature"),
    "signature only": (SIGNATURE, "IEND"),
    "IHDR not first": (SIGNATURE + chunk(b"gAMA", b"\0\0\0\1") + _good()[8:], "IHDR"),
    "no IDAT": (_without(_good(), b"IDAT"), "IDAT"),
    "no IEND": (_without(_good(), b"IEND"), "IEND"),
    "truncated chunk": (_good()[:-16], "truncated"),
    "CRC mismatch": (_flip_crc(_good()), "CRC"),
    "IHDR too short": (_with_ihdr(bytes(12)), "IHDR"),
    "zero width": (_with_header(width=0), "zero"),
    "zero height": (_with_header(height=0), "zero"),
    "too tall": (_with_header(height=MAX_SIDE + 1), "larger"),
    "unknown colour type": (_with_header(colour=5), "colour type"),
    "RGB at 4 bits": (_with_header(depth=4), "colour type"),
    "palette at 16 bits": (_with_header(colour=3, depth=16), "colour type"),
    "grey at 3 bits": (_with_header(colour=0, depth=3), "colour type"),
    "compression method": (_with_header(compression=1), "method"),
    "filter method": (_with_header(filtering=1), "method"),
    "interlace method": (_with_header(interlace=2), "method"),
    "unknown critical chunk": (make_png([[(1,)]], 8, 0, extra=chunk(b"ZZZZ", b"")), "critical"),
    "bad zlib": (_idat(b"", compressed=b"not zlib at all"), "zlib"),
    "too little data": (_idat(b"\0\1\2", width=4), "truncated"),
    "unknown filter": (_idat(b"\5\1"), "filter type"),
    "no PLTE": (_idat(b"\0\0", colour=3), "PLTE"),
    "PLTE not triples": (make_png([[(0,)]], 8, 3, plte=b"\1\2\3\4"), "PLTE"),
    "PLTE too long": (make_png([[(0,)]], 8, 3, plte=bytes(257 * 3)), "PLTE"),
    "index past palette": (make_png([[(2,)]], 8, 3, plte=bytes(6)), "palette"),
    "tRNS past palette": (make_png([[(0,)]], 8, 3, plte=bytes(3), extra=chunk(b"tRNS", b"\0\0")), "tRNS"),
    "grey tRNS length": (make_png([[(0,)]], 8, 0, extra=chunk(b"tRNS", b"\0")), "tRNS"),
    "RGB tRNS length": (make_png([[(0, 0, 0)]], 8, 2, extra=chunk(b"tRNS", b"\0\0")), "tRNS"),
    "tRNS key past depth": (make_png([[(0,)]], 2, 0, extra=chunk(b"tRNS", b"\0\4")), "tRNS"),
}


@pytest.mark.parametrize("png, message", MALFORMED.values(), ids=MALFORMED.keys())
def test_malformed_pngs_raise_value_error(png, message):
    with pytest.raises(ValueError, match=message):
        decode_png(png)
