# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads the drawings kept inside old Office files: records inside records."""
from __future__ import annotations

import struct


def records(d: bytes, at: int = 0, end: int | None = None):
    """(type, instance, is a box of records, start of its contents, end) one after the other."""
    end = len(d) if end is None else min(end, len(d))
    while at + 8 <= end:
        vi, t, n = struct.unpack_from("<HHI", d, at)
        a, z = at + 8, min(at + 8 + n, end)
        yield t, vi >> 4, vi & 15 == 15, a, z
        at = z if z > at else end


def find(d: bytes, want, at: int = 0, end: int | None = None, depth: int = 0):
    """Every record of the wanted types, however deep."""
    for r in records(d, at, end):
        if r[0] in want:
            yield r
        elif r[2] and depth < 20:
            yield from find(d, want, r[3], r[4], depth + 1)


def blip(d: bytes, t: int, inst: int, a: int, z: int) -> tuple[bytes, str] | None:
    """The picture in a picture record; None for Windows drawings (WMF, EMF, PICT)."""
    if t == 0xF01E:
        return d[a + (33 if inst & 1 else 17):z], "png"
    if t in (0xF01D, 0xF02A):
        return d[a + (33 if inst in (0x46B, 0x6E3) else 17):z], "jpg"
    if t == 0xF01F:                         # a bitmap without its file header
        b = d[a + (33 if inst & 1 else 17):z]
        if len(b) < 40:
            return None
        hdr, _, _, _, bits, comp = struct.unpack_from("<IiiHHI", b, 0)
        used = struct.unpack_from("<I", b, 32)[0]
        pal = (used or (1 << bits if bits <= 8 else 0)) * 4 + (12 if comp == 3 and hdr == 40 else 0)
        return b"BM" + struct.pack("<IHHI", 14 + len(b), 0, 0, 14 + hdr + pal) + b, "bmp"
    return None


BLIPS = {0xF01A, 0xF01B, 0xF01C, 0xF01D, 0xF01E, 0xF01F, 0xF029, 0xF02A}


def options(d: bytes, a: int, z: int, n: int) -> dict[int, int]:
    out = {}
    for i in range(n):
        if a + 6 * i + 6 > z:
            break
        k, v = struct.unpack_from("<HI", d, a + 6 * i)
        out[k & 0x3FFF] = v
    return out
