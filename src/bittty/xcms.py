"""Xcms, Xlib's colour management: the colour specs XParseColor reads that are not rgb:.

rgbi:r/g/b asks for light, each channel's intensity from 0 to 1, and the CIE spaces (CIEXYZ,
CIEuvY, CIExyY, CIELab, CIELuv) and Tektronix's TekHVC for a colour a person sees, whatever
the screen. Xcms works each out on the screen's own characterisation: how much light each gun
gives for each value (its intensity tables), and the matrices between its red, green and blue
light and CIE XYZ. A colour the screen cannot show loses chroma, keeping its hue and value,
until it can (XcmsTekHVCClipC). Then each intensity is looked up in its table.

A screen that publishes none (XDCCC_LINEAR_RGB_MATRICES), as Xvfb and most X servers do, gets
Xlib's default, measured from a Tektronix 19" (Sony) CRT, and that is what xterm answers with:
rgbi:0.5/0.5/0.5 is c1/bb/bb, a CRT's mid-grey and not the 80/80/80 a linear guess would be.

This is libX11 1.8's arithmetic as it runs, to the bit: an intensity a hair above 0 is 09 red,
not 00, so the sines, arctangent and roots are Xcms's own (cmsMath.c, cmsTrig.c), not libm's.
"""

from __future__ import annotations

import math
import re
import sys

from .palette import RGB

# --- the screen: Default_RGB_SCCData (LRGB.c) --- #

XYZ_TO_RGB = (
    (3.48340481253539000, -1.52176374927285200, -0.55923133354049780),
    (-1.07152751306193600, 1.96593795204372400, 0.03673691339553462),
    (0.06351179790497788, -0.20020501000496480, 0.81070942031648220),
)
RGB_TO_XYZ = (
    (0.38106149108714790, 0.32025712365352110, 0.24834578525933100),
    (0.20729745115140850, 0.68054638776373240, 0.11215616108485920),
    (0.02133944350088028, 0.14297193020246480, 1.24172892629665500),
)
# What all three guns at full make, its Y taken as exactly 1 (_XcmsLRGB_InitScrnDefault), summed
# in C's order (Python's sum() compensates, and comes out a bit apart).
WHITE = (
    RGB_TO_XYZ[0][0] + RGB_TO_XYZ[0][1] + RGB_TO_XYZ[0][2],
    1.0,
    RGB_TO_XYZ[2][0] + RGB_TO_XYZ[2][1] + RGB_TO_XYZ[2][2],
)

# Each gun's value and the intensity it gives: dark until 0909 red, 1313 green and 0e0e blue.
# fmt: off
RED = (
    (0x0000, 0.000000), (0x0909, 0.000000), (0x0a0a, 0.000936), (0x0f0f, 0.001481), (0x1414, 0.002329),
    (0x1919, 0.003529), (0x1e1e, 0.005127), (0x2323, 0.007169), (0x2828, 0.009699), (0x2d2d, 0.012759),
    (0x3232, 0.016392), (0x3737, 0.020637), (0x3c3c, 0.025533), (0x4141, 0.031119), (0x4646, 0.037431),
    (0x4b4b, 0.044504), (0x5050, 0.052373), (0x5555, 0.061069), (0x5a5a, 0.070624), (0x5f5f, 0.081070),
    (0x6464, 0.092433), (0x6969, 0.104744), (0x6e6e, 0.118026), (0x7373, 0.132307), (0x7878, 0.147610),
    (0x7d7d, 0.163958), (0x8282, 0.181371), (0x8787, 0.199871), (0x8c8c, 0.219475), (0x9191, 0.240202),
    (0x9696, 0.262069), (0x9b9b, 0.285089), (0xa0a0, 0.309278), (0xa5a5, 0.334647), (0xaaaa, 0.361208),
    (0xafaf, 0.388971), (0xb4b4, 0.417945), (0xb9b9, 0.448138), (0xbebe, 0.479555), (0xc3c3, 0.512202),
    (0xc8c8, 0.546082), (0xcdcd, 0.581199), (0xd2d2, 0.617552), (0xd7d7, 0.655144), (0xdcdc, 0.693971),
    (0xe1e1, 0.734031), (0xe6e6, 0.775322), (0xebeb, 0.817837), (0xf0f0, 0.861571), (0xf5f5, 0.906515),
    (0xfafa, 0.952662), (0xffff, 1.000000),
)
GREEN = (
    (0x0000, 0.000000), (0x1313, 0.000000), (0x1414, 0.000832), (0x1919, 0.001998), (0x1e1e, 0.003612),
    (0x2323, 0.005736), (0x2828, 0.008428), (0x2d2d, 0.011745), (0x3232, 0.015740), (0x3737, 0.020463),
    (0x3c3c, 0.025960), (0x4141, 0.032275), (0x4646, 0.039449), (0x4b4b, 0.047519), (0x5050, 0.056520),
    (0x5555, 0.066484), (0x5a5a, 0.077439), (0x5f5f, 0.089409), (0x6464, 0.102418), (0x6969, 0.116485),
    (0x6e6e, 0.131625), (0x7373, 0.147853), (0x7878, 0.165176), (0x7d7d, 0.183604), (0x8282, 0.203140),
    (0x8787, 0.223783), (0x8c8c, 0.245533), (0x9191, 0.268384), (0x9696, 0.292327), (0x9b9b, 0.317351),
    (0xa0a0, 0.343441), (0xa5a5, 0.370580), (0xaaaa, 0.398747), (0xafaf, 0.427919), (0xb4b4, 0.458068),
    (0xb9b9, 0.489165), (0xbebe, 0.521176), (0xc3c3, 0.554067), (0xc8c8, 0.587797), (0xcdcd, 0.622324),
    (0xd2d2, 0.657604), (0xd7d7, 0.693588), (0xdcdc, 0.730225), (0xe1e1, 0.767459), (0xe6e6, 0.805235),
    (0xebeb, 0.843491), (0xf0f0, 0.882164), (0xf5f5, 0.921187), (0xfafa, 0.960490), (0xffff, 1.000000),
)
BLUE = (
    (0x0000, 0.000000), (0x0e0e, 0.000000), (0x0f0f, 0.001341), (0x1414, 0.002080), (0x1919, 0.003188),
    (0x1e1e, 0.004729), (0x2323, 0.006766), (0x2828, 0.009357), (0x2d2d, 0.012559), (0x3232, 0.016424),
    (0x3737, 0.021004), (0x3c3c, 0.026344), (0x4141, 0.032489), (0x4646, 0.039481), (0x4b4b, 0.047357),
    (0x5050, 0.056154), (0x5555, 0.065903), (0x5a5a, 0.076634), (0x5f5f, 0.088373), (0x6464, 0.101145),
    (0x6969, 0.114968), (0x6e6e, 0.129862), (0x7373, 0.145841), (0x7878, 0.162915), (0x7d7d, 0.181095),
    (0x8282, 0.200386), (0x8787, 0.220791), (0x8c8c, 0.242309), (0x9191, 0.264937), (0x9696, 0.288670),
    (0x9b9b, 0.313499), (0xa0a0, 0.339410), (0xa5a5, 0.366390), (0xaaaa, 0.394421), (0xafaf, 0.423481),
    (0xb4b4, 0.453547), (0xb9b9, 0.484592), (0xbebe, 0.516587), (0xc3c3, 0.549498), (0xc8c8, 0.583291),
    (0xcdcd, 0.617925), (0xd2d2, 0.653361), (0xd7d7, 0.689553), (0xdcdc, 0.726454), (0xe1e1, 0.764013),
    (0xe6e6, 0.802178), (0xebeb, 0.840891), (0xf0f0, 0.880093), (0xf5f5, 0.919723), (0xfafa, 0.959715),
    (0xffff, 1.000000),
)
# fmt: on


class _Failure(Exception):
    """XcmsFailure: the spec is no colour."""


def parse_xcms(spec: str) -> RGB | None:
    """An Xcms spec as XParseColor reads it, in 8 bits a channel; None when it is not one.

    The prefix, before the first colon, is any case. Three numbers follow, as C's
    sscanf("%lf/%lf/%lf") reads them: each may have blanks before it, be in hex (0x1p-1) or be
    inf or nan, and after the third anything goes; failing that, again with . and , swapped.
    Each space has its range (CIEXYZ's Y 0 to 1, CIELab's L* 0 to 100), give or take 0.00001.
    """
    prefix, colon, numbers = spec.translate(_LOWER).partition(":")
    if not colon or (prefix != "rgbi" and prefix not in _SPACES):
        return None
    values = _three(numbers) or _three(numbers.translate(_SWAP_POINT))
    if values is None:
        return None
    try:
        rgbi = values if prefix == "rgbi" else _rgbi(_SPACES[prefix](*values))
    except _Failure:
        return None
    return tuple(_device(intensity, table) >> 8 for intensity, table in zip(rgbi, (RED, GREEN, BLUE)))


# _XcmsCopyISOLatin1Lowered: À to Þ lower too, but no spec's prefix has them.
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_SWAP_POINT = str.maketrans(".,", ",.")  # in case the locale's decimal point is a comma

# glibc's scanf takes the longest run that could begin a number (_TAKEN), and fails unless all
# of it is one (_NUMBER): so 1e, 0x and infin are no number, not 1, 0 and inf.
_TAKEN = re.compile(
    r"[ \t\n\v\f\r]*([+-]?(?:inf(?:i(?:n(?:i(?:t(?:y)?)?)?)?)?|nan(?:\([0-9a-z_]*\)?)?|in?|na?"
    r"|0x[0-9a-f]*\.?[0-9a-f]*(?:p[+-]?[0-9]*)?|[0-9]*\.?[0-9]*(?:e[+-]?[0-9]*)?))"
)
_NUMBER = re.compile(
    r"[+-]?(?:0x(?:[0-9a-f]+\.?[0-9a-f]*|\.[0-9a-f]+)(?:p[+-]?[0-9]+)?|(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:e[+-]?[0-9]+)?"
    r"|inf(?:inity)?|nan(?:\([0-9a-z_]*\))?)"
)


def _three(text: str) -> list[float] | None:
    values = []
    position = 0
    for n in range(3):
        if n:
            if text[position : position + 1] != "/":
                return None
            position += 1
        taken = _TAKEN.match(text, position)
        number = taken[1]
        if not _NUMBER.fullmatch(number):
            return None
        values.append(_hex(number) if "0x" in number else float(number.split("(")[0]))
        position = taken.end()
    return values


def _hex(number: str) -> float:
    try:
        return float.fromhex(number)
    except OverflowError:  # C's is infinite
        return -math.inf if number.startswith("-") else math.inf


# --- the colour spaces, each to CIE XYZ, on the screen's white --- #

# The spaces' files test their ranges against DBL_EPSILON but never include float.h for it, so it
# is their fallback (XMY_DBL_EPSILON).
SLACK = 0.00001
_EPS = 0.001  # HVC.c's, and the gamut's (LRGB.c, HVCMxC.c)


def _in(value: float, low: float, high: float) -> None:
    if value < low - SLACK or value > high + SLACK:
        raise _Failure


def _xyz(x: float, y: float, z: float) -> tuple[float, float, float]:
    _in(y, 0.0, 1.0)
    return x, y, z


def _xyz_to_uvy(x: float, y: float, z: float) -> tuple[float, float, float]:
    _in(y, 0.0, 1.0)
    div = x + 15.0 * y + 3.0 * z
    if div == 0.0:
        return (*_WHITE_UV, y)
    return 4.0 * x / div, 9.0 * y / div, y


def _uvy_to_xyz(u: float, v: float, y: float) -> tuple[float, float, float]:
    _in(y, 0.0, 1.0)
    div = 6.0 * u - 16.0 * v + 12.0
    if div == 0.0:
        u, v = _WHITE_UV
        div = 6.0 * u - 16.0 * v + 12.0
    cx = 9.0 * u / div
    cy = 4.0 * v / div
    cz = 1.0 - cx - cy
    if cy == 0.0:
        return cx, y, cz
    return cx * y / cy, y, cz * y / cy


_WHITE_UV = _xyz_to_uvy(*WHITE)[:2]


def _xyy_to_xyz(cx: float, cy: float, y: float) -> tuple[float, float, float]:
    for value in (cx, cy, y):
        _in(value, 0.0, 1.0)
    div = -2 * cx + 12 * cy + 3
    u = 4 * cx / div
    v = 9 * cy / div
    div = 6.0 * u - 16.0 * v + 12.0
    cx = 9.0 * u / div
    cy = 4.0 * v / div
    cz = 1.0 - cx - cy
    if cy == 0.0:
        cy = 0.00001
    return cx * y / cy, y, cz * y / cy


def _lab_to_xyz(lightness: float, a: float, b: float) -> tuple[float, float, float]:
    _in(lightness, 0.0, 100.0)
    t = (lightness + 16.0) / 116.0
    y = t * t * t
    if y < 0.008856:
        t = lightness / 9.03292
        return WHITE[0] * ((a / 3893.5) + t), t, WHITE[2] * (t - (b / 1557.4))
    tx = t + a / 5.0
    tz = t - b / 2.0
    return WHITE[0] * tx * tx * tx, y, WHITE[2] * tz * tz * tz


def _luminance(lightness: float) -> float:
    """CIE Y from L* (and TekHVC's V)."""
    if lightness < 7.99953624:
        return lightness / 903.29
    t = (lightness + 16.0) / 116.0
    return t * t * t


def _luv_to_xyz(lightness: float, u: float, v: float) -> tuple[float, float, float]:
    _in(lightness, 0.0, 100.0)
    y = _luminance(lightness)
    if lightness == 0.0:
        return _uvy_to_xyz(*_WHITE_UV, y)
    t = 13.0 * (lightness / 100.0)
    return _uvy_to_xyz(u / t + _WHITE_UV[0], v / t + _WHITE_UV[1], y)


# TekHVC: hue in degrees from a best red, value as L*, and chroma, around the white (HVC.c).
_BEST_RED = (0.7127, 0.4931)
_CHROMA_SCALE = 7.50725


def _theta_offset() -> float:
    return _degrees(_arc_tangent((_BEST_RED[1] - _WHITE_UV[1]) / (_BEST_RED[0] - _WHITE_UV[0])))


def _hvc_to_xyz(hue: float, value: float, chroma: float) -> tuple[float, float, float]:
    _in(value, 0.0, 100.0)
    if chroma < -SLACK:
        raise _Failure
    if value < 0.0:
        value = SLACK
    elif value > 100.0:
        value = 100.0 - SLACK
    if chroma < 0.0:
        chroma = -SLACK
    # libX11 adds or takes 360 until the hue is in range, which is exact, so this is the same
    # number; but on an infinite or huge hue it spins for ever, and xterm with it.
    if hue < 0.0 or hue >= 360.0:
        hue %= 360.0
    if value == 0.0 or value == 100.0:
        return _uvy_to_xyz(*_WHITE_UV, value / 100.0)
    hue += _THETA_OFFSET
    while hue < 0.0:
        hue += 360.0
    while hue >= 360.0:
        hue -= 360.0
    hue = _radians(hue)
    u = (_cosine(hue) * chroma) / (value * _CHROMA_SCALE)
    v = (_sine(hue) * chroma) / (value * _CHROMA_SCALE)
    return _uvy_to_xyz(u + _WHITE_UV[0], v + _WHITE_UV[1], _luminance(value))


def _xyz_to_hvc(x: float, y: float, z: float) -> tuple[float, float, float]:
    u, v, y = _xyz_to_uvy(x, y, z)
    _in(y, 0.0, 1.0)
    u -= _WHITE_UV[0]
    v -= _WHITE_UV[1]
    theta = 0.0 if u == 0.0 else _degrees(_arc_tangent(v / u))
    low, high = 0.0, 360.0
    if u > 0.0 and v > 0.0:
        low, high = 0.0, 90.0
    elif u < 0.0 and v > 0.0:
        low, high = 90.0, 180.0
    elif u < 0.0 and v < 0.0:
        low, high = 180.0, 270.0
    elif u > 0.0 and v < 0.0:
        low, high = 270.0, 360.0
    while theta < low:
        theta += 90.0
    while theta >= high:
        theta -= 90.0
    value = y * 903.29 if y < 0.008856 else _cube_root(y) * 116.0 - 16.0
    chroma = value * _CHROMA_SCALE * _square_root(u * u + v * v)
    if chroma < 0.0:
        theta = 0.0
    hue = theta - _THETA_OFFSET
    while hue < -_EPS:
        hue += 360.0
    while hue >= 360.0 + _EPS:
        hue -= 360.0
    return hue, value, chroma


_SPACES = {
    "ciexyz": _xyz,
    "cieuvy": _uvy_to_xyz,
    "ciexyy": _xyy_to_xyz,
    "cielab": _lab_to_xyz,
    "cieluv": _luv_to_xyz,
    "tekhvc": _hvc_to_xyz,
}


# --- the screen's gamut: XcmsCIEXYZToRGBi, and XcmsTekHVCClipC where a colour falls outside --- #


def _times(matrix, vector) -> list[float]:
    out = []
    for row in matrix:
        total = 0.0
        for m, v in zip(row, vector):
            total += m * v
        out.append(total)
    return out


def _min3(x: float, y: float, z: float) -> float:  # the macros, which differ from min() at NaN
    m = z if y > z else y
    return m if x > m else x


def _max3(x: float, y: float, z: float) -> float:
    m = y if y > z else z
    return x if x > m else m


def _outside(rgbi: list[float]) -> bool:
    return _min3(*rgbi) < -_EPS or _max3(*rgbi) > 1.0 + _EPS


def _clamped(rgbi: list[float]) -> list[float]:
    return [0.0 if i < 0.0 else 1.0 if i > 1.0 else i for i in rgbi]


def _rgbi(xyz) -> list[float]:
    """The guns' intensities for a colour, its chroma cut to what the screen shows."""
    rgbi = _times(XYZ_TO_RGB, xyz)
    if _outside(rgbi):
        hue, value, _ = _xyz_to_hvc(*xyz)
        rgbi = _times(XYZ_TO_RGB, _hvc_to_xyz(*_max_chroma(hue, value)))
        if _outside(rgbi):
            raise _Failure
    return _clamped(rgbi)


def _check_modify(hue: float, value: float, chroma: float) -> tuple[float, float, float]:
    """_XcmsTekHVC_CheckModify, on a hue that came out of the arithmetic, so a finite one."""
    if value < 0.0:
        value = SLACK
    elif value > 100.0:
        value = 100.0 - SLACK
    if chroma < 0.0:
        chroma = -SLACK
    if hue < 0.0:
        hue += (int(-hue / 360.0) + 1) * 360.0
        if hue >= 360.0:
            hue -= 360.0
    elif hue >= 360.0:
        hue -= int(hue / 360.0) * 360.0
    return hue, value, chroma


def _max_value_chroma(hue: float) -> tuple[tuple[float, float, float], list[float]]:
    """_XcmsTekHVCQueryMaxVCRGB: the hue's most vivid colour the screen shows, and its intensities."""
    rgbi = _times(XYZ_TO_RGB, _hvc_to_xyz(hue, 40.0, 120.0))  # a colour on the hue beyond any screen
    if not _outside(rgbi):
        rgbi = _clamped(rgbi)
    small = _min3(*rgbi)
    rgbi = [i - small for i in rgbi]
    large = _max3(*rgbi)
    rgbi = [i / large for i in rgbi]
    _, value, chroma = _xyz_to_hvc(*_times(RGB_TO_XYZ, rgbi))
    return (hue, value, chroma), rgbi


def _max_chroma(hue: float, value: float) -> tuple[float, float, float]:
    """XcmsTekHVCQueryMaxC: the most chroma the screen shows at this hue and value. Below the most
    vivid colour's value, on the line from black to it; above, found by bisecting towards white."""
    tmp = _check_modify(hue, value, 100.0)
    vivid, saved = _max_value_chroma(hue)
    if value <= vivid[1]:
        return _check_modify(tmp[0], tmp[1], value * vivid[2] / vivid[1])
    target = saved_value = value
    last_value = last_chroma = -1.0
    distance = 100.0 - vivid[1]
    factor = 1.0
    for _ in range(100):
        previous, last_value, last_chroma = last_value, tmp[1], tmp[2]
        t = (target - vivid[1]) / distance * factor
        tmp = _xyz_to_hvc(*_times(RGB_TO_XYZ, [s * (1.0 - t) + t for s in saved]))
        if saved_value - _EPS <= tmp[1] <= saved_value + _EPS:
            return _check_modify(hue, tmp[1], tmp[2])
        target += saved_value - tmp[1]
        if target < vivid[1]:
            target = vivid[1]
            factor *= 0.5
        elif target > 100.0:
            if abs(last_value - saved_value) < abs(tmp[1] - saved_value):
                return _check_modify(hue, last_value, last_chroma)
            return _check_modify(hue, tmp[1], tmp[2])
        elif previous - _EPS <= tmp[1] <= previous + _EPS:
            factor *= 0.5
    if abs(last_value - saved_value) < abs(tmp[1] - saved_value):
        return hue, last_value, last_chroma
    return hue, tmp[1], tmp[2]


# --- the guns: XcmsRGBiToRGB, each intensity found in its table --- #


def _device(intensity: float, table) -> int:
    """_XcmsTableSearch, which bisects the table oddly, then _XcmsIntensityInterpolation for 8 bits
    a channel: the 16-bit value between the two entries, rounded to the nearer 8-bit step."""
    low, high = 0, len(table) - 1
    if not intensity > table[low][1]:
        return table[low][0] & 0xFF00
    middle, last = low, high
    while middle != last:
        last = middle
        middle = low + (high - low) // 2
        key = table[middle][1]
        if not (intensity < key or intensity > key):
            return table[middle][0] & 0xFF00
        if intensity < key:
            high = middle
        else:
            low = middle
    (low_value, low_intensity), (high_value, high_intensity) = table[low], table[high]
    ratio = (intensity - low_intensity) / (high_intensity - low_intensity)
    target = _long((high_value - low_value) * ratio) + low_value
    up = _c_div(_long((target >> 8) * 0xFFFF), 255)
    if up < target:
        down = up
        up = (min((down >> 8) + 1, 255) * 0xFFFF) // 255
    else:
        down = _c_div(max((up >> 8) - 1, 0) * 0xFFFF, 255)
    return (up if _long(up - target) < _long(target - down) else down) & 0xFF00


def _long(x: float | int) -> int:
    """A C long on x86-64, for intensities far past 1: a float out of its range (or inf, or NaN)
    converts to its least, and arithmetic wraps."""
    if isinstance(x, float):
        x = int(x) if -(2.0**63) <= x < 2.0**63 else -(1 << 63)
    x &= (1 << 64) - 1
    return x - (1 << 64) if x >> 63 else x


def _c_div(a: int, b: int) -> int:
    """C's integer division, which truncates towards zero."""
    quotient = abs(a) // b
    return quotient if a >= 0 else -quotient


# --- Xcms's own arithmetic (cmsMath.c, cmsTrig.c) --- #

_DBL_EPSILON = sys.float_info.epsilon


def _cube_root(a: float) -> float:
    if a == 0.0:
        return 0.0
    magnitude = -a if a < 0.0 else a
    guess = magnitude / 8.0 if magnitude > 1.0 else magnitude * 8.0
    while True:
        delta = (guess - magnitude / (guess * guess)) / 3.0
        guess -= delta
        if not abs(delta) >= guess * _DBL_EPSILON:
            return -guess if a < 0.0 else guess


def _square_root(a: float) -> float:
    if a == 0.0 or a < 0.0:
        return 0.0
    guess = a / 4.0 if a > 1.0 else a * 4.0
    while True:
        delta = (guess - a / guess) / 2.0
        guess -= delta
        if not abs(delta) >= guess * _DBL_EPSILON:
            return guess


def _degrees(radians: float) -> float:
    return radians * 180.0 / math.pi


def _radians(degrees: float) -> float:
    return degrees * math.pi / 180.0


_PI = 3.14159265358979323846264338327950
_TWO_PI = 6.28318530717958620
_HALF_PI = 1.57079632679489660
_QUARTER_PI = 0.785398163397448280
_X6_UNDERFLOWS = 4.209340e-52
_DMAXPOWTWO = float(0x7FFFFFFF) * (1 << 22)
_COS_P = (0.12905394659037374438e7, -0.37456703915723204710e6, 0.13432300986539084285e5, -0.11231450823340933092e3)
_COS_Q = (0.12905394659037373590e7, 0.23467773107245835052e5, 0.20969518196726306286e3, 1.0)
_SIN_P = (0.20664343336995858240e7, -0.18160398797407332550e6, 0.35999306949636188317e4, -0.20107483294588615719e2)
_SIN_Q = (0.26310659102647698963e7, 0.39270242774649000308e5, 0.27811919481083844087e3, 1.0)


def _polynomial(coefficients, x: float) -> float:
    value = coefficients[3]
    for c in (coefficients[2], coefficients[1], coefficients[0]):
        value = c + x * value
    return value


def _within_pi(x: float) -> float:
    """_XcmsModulo and _XcmsModuloF, as the sine and cosine bring their angle to ±π."""
    if -_PI <= x <= _PI:
        return x
    turns = x / _TWO_PI
    magnitude = abs(turns)
    if magnitude >= _DMAXPOWTWO:
        whole = turns
    else:
        whole = magnitude + _DMAXPOWTWO
        whole -= _DMAXPOWTWO
        if whole > magnitude:
            whole -= 1.0
        whole = abs(whole)
    x = (turns - whole) * _TWO_PI
    if x > _PI:
        return x - _TWO_PI
    if x < -_PI:
        return x + _TWO_PI
    return x


def _cosine(x: float) -> float:
    x = _within_pi(x)
    if x > _HALF_PI:
        return -_cosine(x - _PI)
    if x < -_HALF_PI:
        return -_cosine(x + _PI)
    if x > _QUARTER_PI:
        return _sine(_HALF_PI - x)
    if x < -_QUARTER_PI:
        return _sine(_HALF_PI + x)
    if -_X6_UNDERFLOWS < x < _X6_UNDERFLOWS:
        return _square_root(1.0 - x * x)
    y = x / _QUARTER_PI
    return _polynomial(_COS_P, y * y) / _polynomial(_COS_Q, y * y)


def _sine(x: float) -> float:
    x = _within_pi(x)
    if x > _HALF_PI:
        return -_sine(x - _PI)
    if x < -_HALF_PI:
        return -_sine(x + _PI)
    if x > _QUARTER_PI:
        return _cosine(_HALF_PI - x)
    if x < -_QUARTER_PI:
        return -_cosine(_HALF_PI + x)
    if -_X6_UNDERFLOWS < x < _X6_UNDERFLOWS:
        return x
    y = x / _QUARTER_PI
    return y * (_polynomial(_SIN_P, y * y) / _polynomial(_SIN_Q, y * y))


def _arc_tangent(x: float) -> float:
    """By the arithmetic-geometric mean, to within a millionth."""
    if x == 0.0:
        return 0.0
    error = x * 0.000001 if x < 1.0 else 0.000001
    a, b = _square_root(1.0 / (1.0 + x * x)), 1.0
    for _ in range(10000):
        mean = (a + b) / 2.0
        geometric = _square_root(mean * b)
        if mean == geometric or abs(mean - geometric) < error:
            break
        a, b = mean, geometric
    least = geometric if mean > geometric else mean
    return x / (_square_root(1 + x * x) * least)


_THETA_OFFSET = _theta_offset()
