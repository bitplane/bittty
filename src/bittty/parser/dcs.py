"""DCS (Device Control String) operation parser."""

from __future__ import annotations

import re

from ..operations import Operation

# DECDMAC: Pid;Pdt;Pen ! z D...D
_DECDMAC = re.compile(r"([0-9]*)(?:;([0-9]*))?(?:;([0-9]*))?!z(.*)", re.DOTALL)
# A DCS's header: parameters, intermediates, and the final that with them names its function.
# The third group is empty while the header is still arriving, and not a final if it is malformed.
DCS_HEADER = re.compile(r"([0-9:;<=>?]*)([ -/]*)(.?)", re.DOTALL)
# The functions whose data goes to the device as it arrives (see `StringReceiver`), by
# intermediates and final: sixel graphics, Ps1 (aspect);Ps2 (background);Ps3 (grid) q.
_HOOKED = {("", "q"): "SIXEL"}
# The VT510's key programming, by intermediate and final.
_KEY_PROGRAMMING = {'"x': "DECPFK", '"y': "DECPAK", '"z': "DECCKD"}
# DECDLD: Pfn;Pcn;Pe;Pcmw;Pss;Pt;Pcmh;Pcss { Dscs and the characters' sixels
_DECDLD = re.compile(r"([0-9;]*)\{(.*)", re.DOTALL)
# DECCIR: row;column;page;Srend;Satt;Sflag;Pgl;Pgr;Scss;Sdesig
_DECCIR = re.compile(r"([0-9]+);([0-9]+);([0-9]+);([@-O]);([@-O]);([@-O]);([0-3]);([0-3]);([@-O]);((?:[ -/]*[0-~])*)")


def hook_dcs_operation(header: re.Match, raw: str) -> Operation | None:
    """The operation a complete DCS header hooks, or None if its data is kept whole."""
    params, intermediates, final = header.groups()
    name = _HOOKED.get((intermediates, final))  # a malformed final names nothing: kept whole, found unhandled
    if name is None or params.strip("0123456789;"):
        return None
    return Operation(name, (_numbers(params) if params else (),), raw)


def parse_dcs_operation(string_buffer: str, raw: str) -> Operation:
    """The operation a DCS's content (between introducer and terminator) names."""
    if string_buffer.startswith("$q"):  # DECRQSS - Request Selection or Setting
        return Operation("DECRQSS", (string_buffer[2:],), raw)
    if string_buffer.startswith("+q"):  # XTGETTCAP - Request termcap/terminfo strings
        return Operation("XTGETTCAP", (string_buffer[2:],), raw)
    if string_buffer.startswith("1$t"):  # DECRSPS - restore a DECCIR cursor information report
        match = _DECCIR.fullmatch(string_buffer[3:])
        if match is None:
            return Operation("DCS_UNHANDLED", (string_buffer,), raw)
        row, column, page, srend, satt, sflag, gl, gr, scss, designators = match.groups()
        flags = (ord(srend) - 0x40, ord(satt) - 0x40, ord(sflag) - 0x40)
        sets = tuple(re.findall(r"[ -/]*[0-~]", designators))
        operands = (int(row), int(column), int(page), *flags, int(gl), int(gr), ord(scss) - 0x40, sets)
        return Operation("DECRSPS_CIR", operands, raw)
    if string_buffer.startswith("1$p"):  # DECRSTS - restore a DECTSR terminal state report
        return Operation("DECRSTS", (string_buffer[3:],), raw)
    if string_buffer.startswith("2$p"):  # DECRSTS - restore a DECCTR colour table report
        return Operation("DECRSTS_CTR", (string_buffer[3:],), raw)
    if string_buffer.startswith("2$t"):  # DECRSPS - restore a DECTABSR tab stop report
        stops = re.match(r"[0-9]+(?:/[0-9]+)*", string_buffer[3:])
        return Operation("DECRSPS_TABS", (tuple(map(int, stops[0].split("/"))) if stops else (),), raw)
    if string_buffer in ("=1s", "=2s"):  # iTerm2's first form of synchronized output: begin, end
        return Operation("SYNC_UPDATE_DCS", (string_buffer == "=1s",), raw)
    match = re.fullmatch(r"([01])!u([ -/]?[0-~])", string_buffer)
    if match is not None:  # DECAUPSS - Assign User-Preferred Supplemental Set
        return Operation("DECAUPSS", (int(match[1]), match[2]), raw)
    match = re.fullmatch(r"([0-9]*)v(.*)", string_buffer, re.DOTALL)
    if match is not None:  # DECLANS - Load Answerback Message
        return Operation("DECLANS", (int(match[1] or 0), match[2]), raw)
    match = _DECDLD.fullmatch(string_buffer)
    if match is not None:  # DECDLD - Dynamically Redefinable Character Set
        return Operation("DECDLD", (_numbers(match[1]), match[2]), raw)
    match = _DECDMAC.fullmatch(string_buffer)
    if match is not None:  # DECDMAC - Define Macro
        pid, pdt, pen, body = match.groups()
        return Operation("DECDMAC", (int(pid or 0), int(pdt or 0), int(pen or 0), body), raw)
    match = re.fullmatch(r"([0-9]*)(?:;([0-9]*))?(?:;([0-9]*))?\|(.*)", string_buffer, re.DOTALL)
    if match is not None:
        clear, lock, modifier, body = match.groups()
        clear, lock = int(clear or 0), int(lock or 0)
        if clear in (0, 1) and lock in (0, 1):  # the VT510's modifier, if any, is the keyboard's to judge
            modifier = None if modifier is None else int(modifier or 0)
            return Operation("DECUDK", (clear, lock, _parse_decudk(body), modifier), raw)
    name = _KEY_PROGRAMMING.get(string_buffer[:2])
    if name is not None:  # DECPFK, DECPAK, DECCKD: their entries are keystations, the keyboard's to read
        return Operation(name, (string_buffer[2:],), raw)
    return Operation("DCS_UNHANDLED", (string_buffer,), raw)


def _parse_decudk(body: str) -> tuple[tuple[int, bytes, int | None], ...]:
    """DECUDK's key definitions as (key code, the string, the VT510's direction or None); a
    malformed one is left out."""
    result = []
    for entry in body.split(";"):
        match = re.fullmatch(r"([0-9]+)/((?:[0-9a-fA-F]{2})*)(?:/([0-9]*))?", entry)
        if match is not None:
            key, hexstr, direction = match.groups()
            result.append((int(key), bytes.fromhex(hexstr), None if direction is None else int(direction or 0)))
    return tuple(result)


def _numbers(params: str) -> tuple[int | None, ...]:
    """Parameters of digits and semicolons, an empty one None."""
    return tuple(int(p) if p else None for p in params.split(";"))
