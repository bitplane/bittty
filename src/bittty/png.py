"""PNG: the image format the kitty graphics protocol carries as f=100, decoded in pure Python.

A PNG file is an 8-byte signature followed by chunks: a 4-byte length, a 4-byte type, the
body, and a CRC-32 of the type and body. A chunk whose type starts with a capital letter is
critical (a decoder that doesn't know it must give up); a lower-case one is ancillary and can
be skipped. Three chunks are mandatory: IHDR first (size, bit depth, colour type, interlace),
one or more IDATs (the pixels, as one zlib stream split across them), and IEND last.

The pixels are scanlines, each a filter byte then the row's samples packed big-endian at the
bit depth. The filter turns each byte into its difference from a neighbour (left, above,
their average, or the Paeth predictor's pick of left, above and above-left), so that smooth
images compress well; decoding adds the neighbour back. Adam7 interlacing sends the image as
seven sub-images, each a sparser grid of the pixels, so that a slow download fills in coarse
first and sharpens. Every pass is filtered as an image of its own.

`decode_png` returns 8-bit RGBA whatever the source: 16-bit samples keep their high byte,
grey below 8 bits scales up to the full range, palettes are looked up, and tRNS (a colour key
for grey and RGB, or an alpha per palette entry) becomes the alpha channel. The image size is
checked before anything is inflated, and only as many bytes as that size needs are inflated,
so a small file can't expand into a huge one.
"""

import struct
import zlib
from itertools import accumulate

SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Kitty's MAX_IMAGE_DIMENSION: no side may be longer, so no image is over 10000 * 10000 pixels.
MAX_SIDE = 10000

# Colour type: (samples per pixel, the bit depths it may have).
COLOUR_TYPES = {
    0: (1, (1, 2, 4, 8, 16)),  # grey
    2: (3, (8, 16)),  # RGB
    3: (1, (1, 2, 4, 8)),  # palette index
    4: (2, (8, 16)),  # grey, alpha
    6: (4, (8, 16)),  # RGB, alpha
}

# Adam7's seven passes: the first pixel's column and row, then the step between pixels.
ADAM7 = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)

# For each depth below 8, each byte value -> the samples packed in it, one per byte.
UNPACK = {
    depth: [
        bytes((byte >> shift) & ((1 << depth) - 1) for shift in range(8 - depth, -1, -depth)) for byte in range(256)
    ]
    for depth in (1, 2, 4)
}

# For each grey depth below 8, a translate table stretching 0..max to 0..255: 2-bit 1 is 85.
SCALE = {
    depth: bytes(v * 255 // ((1 << depth) - 1) for v in range(1 << depth)).ljust(256, b"\0") for depth in (1, 2, 4)
}

# Translate tables for the colour key: the key's byte -> 1, any other -> 0; then 1 -> 0 alpha.
KEY_MATCH = [bytes(256)[:k] + b"\1" + bytes(255 - k) for k in range(256)]
MATCH_ALPHA = b"\xff\0" + bytes(254)

BYTE = (255).__and__


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Decode a PNG to (width, height, rgba): rows top to bottom, 4 bytes per pixel.

    Raises ValueError for anything that isn't a well-formed still PNG.
    """
    header, palette, transparency, idat = _read_chunks(data)
    width, height, depth, colour, interlaced = header
    samples = COLOUR_TYPES[colour][0]
    bits = samples * depth
    bpp = max(1, bits // 8)  # the filters' "left" neighbour is this many bytes back

    key = None
    if colour == 3:
        palette = _palette(palette, transparency)
    elif transparency is not None and colour in (0, 2):
        key = _colour_key(transparency, samples, depth)

    passes = [_pass(width, height, *grid) for grid in ADAM7] if interlaced else [(0, 0, 1, 1, width, height)]
    passes = [p for p in passes if p[4] and p[5]]  # a pass with no pixels sends no scanlines
    size = sum(h * (1 + (w * bits + 7) // 8) for _, _, _, _, w, h in passes)
    if not idat:
        raise ValueError("PNG has no IDAT")
    stream = _inflate(idat, size)

    def subimage(stream: bytes, w: int, h: int) -> bytes:
        rowbytes = (w * bits + 7) // 8
        return _to_rgba(_unfilter(stream, rowbytes, bpp), w, h, rowbytes, depth, colour, palette, key)

    if not interlaced:
        return width, height, subimage(stream, width, height)
    image = bytearray(width * height * 4)
    pos = 0
    for x0, y0, dx, dy, w, h in passes:
        end = pos + h * (1 + (w * bits + 7) // 8)
        rgba = subimage(stream[pos:end], w, h)
        pos = end
        for j in range(h):  # each of the pass's pixels to every dx-th pixel of its row
            start = ((y0 + j * dy) * width + x0) * 4
            stop = (y0 + j * dy + 1) * width * 4
            row = rgba[j * w * 4 : (j + 1) * w * 4]
            for channel in range(4):
                image[start + channel : stop : dx * 4] = row[channel::4]
    return width, height, bytes(image)


def _read_chunks(data: bytes) -> tuple[tuple, bytes | None, bytes | None, list[bytes]]:
    """Walk the chunks: the header, PLTE and tRNS bodies, and the IDAT bodies in order."""
    if data[:8] != SIGNATURE:
        raise ValueError("not a PNG: bad signature")
    header = palette = transparency = None
    idat = []
    pos = 8
    while True:
        if pos + 8 > len(data):
            raise ValueError("PNG ends without IEND")
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + length
        if end > len(data):
            raise ValueError(f"PNG {kind.decode('latin-1')} chunk is truncated")
        body = data[pos + 8 : end - 4]
        if zlib.crc32(body, zlib.crc32(kind)) != struct.unpack_from(">I", data, end - 4)[0]:
            raise ValueError(f"PNG {kind.decode('latin-1')} chunk fails its CRC")
        pos = end
        if header is None:
            if kind != b"IHDR":
                raise ValueError("PNG does not start with IHDR")
            header = _header(body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            transparency = body
        elif kind == b"IEND":
            return header, palette, transparency, idat
        elif not kind[0] & 0x20:  # bit 5 clear: a capital letter, so critical
            raise ValueError(f"PNG has unknown critical chunk {kind.decode('latin-1')}")


def _header(body: bytes) -> tuple[int, int, int, int, bool]:
    """IHDR: width, height, bit depth, colour type, and whether it's interlaced."""
    if len(body) != 13:
        raise ValueError("PNG IHDR is the wrong length")
    width, height, depth, colour, compression, filtering, interlace = struct.unpack(">IIBBBBB", body)
    if not width or not height:
        raise ValueError("PNG has zero size")
    if width > MAX_SIDE or height > MAX_SIDE:
        raise ValueError(f"PNG is larger than {MAX_SIDE} pixels a side")
    if depth not in COLOUR_TYPES.get(colour, (0, ()))[1]:
        raise ValueError(f"PNG colour type {colour} at bit depth {depth} is not allowed")
    if compression or filtering or interlace > 1:
        raise ValueError("PNG uses an unknown compression, filter or interlace method")
    return width, height, depth, colour, interlace == 1


def _palette(palette: bytes | None, transparency: bytes | None) -> list[bytes]:
    """PLTE's RGB triples as RGBA, alpha from tRNS: entries tRNS doesn't reach are opaque."""
    if palette is None:
        raise ValueError("PNG palette image has no PLTE")
    entries = len(palette) // 3
    if len(palette) % 3 or not 1 <= entries <= 256:
        raise ValueError("PNG PLTE is the wrong length")
    alpha = transparency or b""
    if len(alpha) > entries:
        raise ValueError("PNG tRNS is longer than the palette")
    alpha = alpha.ljust(entries, b"\xff")
    return [palette[i * 3 : i * 3 + 3] + alpha[i : i + 1] for i in range(entries)]


def _colour_key(transparency: bytes, samples: int, depth: int) -> bytes:
    """tRNS for grey or RGB: the one colour that is transparent, as its pixels' bytes.

    tRNS always stores 16-bit values; at depth 8 or below the key is the low byte of each.
    """
    if len(transparency) != 2 * samples:
        raise ValueError("PNG tRNS is the wrong length")
    values = struct.unpack(f">{samples}H", transparency)
    if max(values) >> depth:
        raise ValueError("PNG tRNS colour is out of range")
    return transparency if depth == 16 else bytes(values)


def _pass(width: int, height: int, x0: int, y0: int, dx: int, dy: int) -> tuple[int, int, int, int, int, int]:
    """An Adam7 pass's grid and its size in pixels, which is 0 when the image is too small."""
    return x0, y0, dx, dy, (width - x0 + dx - 1) // dx, (height - y0 + dy - 1) // dy


def _inflate(idat: list[bytes], size: int) -> bytes:
    """Inflate the IDATs' zlib stream, stopping at the size the header says the image is."""
    try:
        stream = zlib.decompressobj().decompress(b"".join(idat), size)
    except zlib.error as error:
        raise ValueError(f"PNG image data is not valid zlib: {error}") from None
    if len(stream) < size:
        raise ValueError("PNG image data is truncated")
    return stream


def _unfilter(stream: bytes, rowbytes: int, bpp: int) -> bytes:
    """Undo each scanline's filter, which predicts it from the row above (zeros for the first)."""
    prior = bytes(rowbytes)
    rows = []
    for pos in range(0, len(stream), rowbytes + 1):
        kind = stream[pos]
        if kind > 4:
            raise ValueError(f"PNG scanline has unknown filter type {kind}")
        prior = FILTERS[kind](stream[pos + 1 : pos + 1 + rowbytes], prior, bpp)
        rows.append(prior)
    return b"".join(rows)


def _none(row: bytes, prior: bytes, bpp: int) -> bytes:
    """Filter 0, None: the bytes are the samples."""
    return row


def _sub(row: bytes, prior: bytes, bpp: int) -> bytes:
    """Filter 1, Sub: add the byte to the left. Each channel is a running sum, mod 256."""
    out = bytearray(len(row))
    for channel in range(bpp):
        out[channel::bpp] = bytes(map(BYTE, accumulate(row[channel::bpp])))
    return bytes(out)


def _up(row: bytes, prior: bytes, bpp: int) -> bytes:
    """Filter 2, Up: add the byte above. Done on the whole row at once as one big integer.

    Adding the low 7 bits of every byte can't carry into the next byte; the top bit of each
    is then the XOR of the two top bits and that carry, so no byte's sum spills into another.
    """
    low = int.from_bytes(b"\x7f" * len(row), "big")
    x, y = int.from_bytes(row, "big"), int.from_bytes(prior, "big")
    return (((x & low) + (y & low)) ^ ((x ^ y) & ~low)).to_bytes(len(row), "big")


def _average(row: bytes, prior: bytes, bpp: int) -> bytes:
    """Filter 3, Average: add the mean of the byte to the left and the byte above, rounded down."""
    out = bytearray(len(row))
    for channel in range(bpp):
        left = 0
        out[channel::bpp] = bytes(
            [left := (x + ((left + up) >> 1)) & 255 for x, up in zip(row[channel::bpp], prior[channel::bpp])]
        )
    return bytes(out)


def _paeth(row: bytes, prior: bytes, bpp: int) -> bytes:
    """Filter 4, Paeth: add whichever of left, above and above-left is nearest left + above - above-left.

    With p = a + b - c, the distances |p - a|, |p - b|, |p - c| are |b - c|, |a - c| and
    |(b - c) + (a - c)|; ties go to left, then above.
    """
    out = bytearray(len(row))
    for channel in range(bpp):
        a = c = 0
        decoded = []
        append = decoded.append
        for x, b in zip(row[channel::bpp], prior[channel::bpp]):
            pa = b - c
            pb = a - c
            pc = pa + pb
            pa = -pa if pa < 0 else pa
            pb = -pb if pb < 0 else pb
            pc = -pc if pc < 0 else pc
            if pa <= pb and pa <= pc:
                a = (x + a) & 255
            elif pb <= pc:
                a = (x + b) & 255
            else:
                a = (x + c) & 255
            append(a)
            c = b
        out[channel::bpp] = bytes(decoded)
    return bytes(out)


FILTERS = (_none, _sub, _up, _average, _paeth)


def _to_rgba(rows: bytes, width: int, height: int, rowbytes: int, depth: int, colour: int, palette, key) -> bytes:
    """Unfiltered scanlines to 8-bit RGBA, by whole-image slicing and translating."""
    samples = COLOUR_TYPES[colour][0]
    if depth < 8:
        rows = _unpack(rows, width, rowbytes, depth)
    alpha = _key_alpha(rows, key) if key is not None else b"\xff" * (width * height)
    if depth == 16:
        rows = rows[::2]  # the high byte of each sample
    if colour == 3:
        if max(rows) >= len(palette):
            raise ValueError("PNG pixel indexes past the end of the palette")
        return b"".join(map(palette.__getitem__, rows))
    if depth < 8:
        rows = rows.translate(SCALE[depth])
    planes = [rows[i::samples] for i in range(samples)]
    if samples < 3:
        planes[:1] = planes[:1] * 3  # grey is red, green and blue alike
    if len(planes) == 3:
        planes.append(alpha)
    rgba = bytearray(width * height * 4)
    for channel, plane in enumerate(planes):
        rgba[channel::4] = plane
    return bytes(rgba)


def _unpack(rows: bytes, width: int, rowbytes: int, depth: int) -> bytes:
    """Samples packed several to a byte, one to a byte; the bits padding each row are dropped."""
    wide = b"".join(map(UNPACK[depth].__getitem__, rows))
    stride = rowbytes * 8 // depth
    return b"".join(wide[i : i + width] for i in range(0, len(wide), stride))


def _key_alpha(pixels: bytes, key: bytes) -> bytes:
    """Alpha for a colour key: 0 where a pixel's bytes are the key's, 255 elsewhere.

    Each byte position in the pixel becomes a plane of 1 (matches) or 0, the planes are ANDed
    together as big integers, and the result translated to alpha.
    """
    size = len(key)
    match = -1
    for i, k in enumerate(key):
        match &= int.from_bytes(pixels[i::size].translate(KEY_MATCH[k]), "big")
    return match.to_bytes(len(pixels) // size, "big").translate(MATCH_ALPHA)
