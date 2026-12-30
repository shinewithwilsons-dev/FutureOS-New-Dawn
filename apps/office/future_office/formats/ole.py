# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Opens the box that old Office files (.doc, .xls, .ppt) are kept in: a small file system inside one file."""
from __future__ import annotations

import struct

from .common import FormatError
from ..i18n import tr

FREE, END = 0xFFFFFFFF, 0xFFFFFFFE


class Ole:
    def __init__(self, path) -> None:
        with open(path, "rb") as f:
            self.d = d = f.read(600 * 1024 * 1024)
        if d[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or len(d) < 512:
            raise FormatError(tr("This isn't an old Office file."))
        try:
            sh, mini = struct.unpack_from("<HH", d, 30)
            if sh not in (9, 12) or mini != 6:
                raise FormatError(tr("The file is damaged."))
            self.size = 1 << sh
            _, _, dirs, _, self.cut, minifat, nmini, difat, ndifat = struct.unpack_from("<5I4I", d, 40)
            fat = list(struct.unpack_from("<109I", d, 76))
            seen = set()
            while difat < END - 3 and difat not in seen:
                seen.add(difat)
                s = struct.unpack(f"<{self.size // 4}I", self.sector(difat))
                fat += s[:-1]
                difat = s[-1]
            self.fat: list[int] = []
            for s in fat:
                if s < END - 3:
                    self.fat += struct.unpack(f"<{self.size // 4}I", self.sector(s))
            raw = self.chain(dirs)
            m = self.chain(minifat) if nmini and minifat < END - 3 else b""
            self.minifat = struct.unpack(f"<{len(m) // 4}I", m[:len(m) // 4 * 4])
        except struct.error as exc:
            raise FormatError(tr("The file is damaged.")) from exc
        self.files: dict[str, tuple[int, int]] = {}
        self.mini = b""
        entries = []
        for o in range(0, len(raw) - 127, 128):
            e = raw[o:o + 128]
            n = struct.unpack_from("<H", e, 64)[0]
            entries.append((e[:max(0, min(n, 64) - 2)].decode("utf-16-le", "replace"), e[66], *struct.unpack_from("<III", e, 68), *struct.unpack_from("<II", e, 116)))
        # names inside folders are written folder/name
        todo, seen = [(entries[0][4], "")] if entries else [], set()
        while todo:
            i, where = todo.pop()
            if i >= len(entries) or i in seen:
                continue
            seen.add(i)
            name, kind, left, right, child, start, size = entries[i]
            todo += [(left, where), (right, where)]
            if kind == 2:
                self.files[where + name] = (start, size)
            elif kind == 1:
                todo.append((child, where + name + "/"))
        if entries:
            self.mini = self.chain(entries[0][5], entries[0][6]) if entries[0][5] < END - 3 else b""

    def sector(self, n: int) -> bytes:
        o = (n + 1) * self.size
        s = self.d[o:o + self.size]
        if not s:
            raise FormatError(tr("The file is damaged: part of it is missing."))
        return s.ljust(self.size, b"\0")

    def chain(self, n: int, size: int | None = None) -> bytes:
        out, seen = [], 0
        while n < END - 3 and seen <= len(self.d) // self.size + 1:
            if n >= len(self.fat) and self.fat:
                break
            out.append(self.sector(n))
            seen += 1
            if size is not None and seen * self.size >= size:
                break
            n = self.fat[n] if n < len(self.fat) else END
        b = b"".join(out)
        return b if size is None else b[:size]

    def has(self, name: str) -> bool:
        return name in self.files

    def read(self, name: str) -> bytes:
        if name not in self.files:
            raise FormatError(tr("The file is damaged: its {name} part is missing.", name=name))
        n, size = self.files[name]
        if size >= self.cut:
            return self.chain(n, size)
        out, k = [], 0
        while n < len(self.minifat) and k * 64 < size:
            out.append(self.mini[n * 64:n * 64 + 64])
            n = self.minifat[n]
            k += 1
        return b"".join(out)[:size]

    def details(self) -> tuple[str, str]:
        """(title, author) from the file's summary."""
        got = {2: "", 4: ""}
        try:
            d = self.read("\x05SummaryInformation")
            at = struct.unpack_from("<I", d, 44)[0]
            n = struct.unpack_from("<I", d, at + 4)[0]
            where = dict(struct.unpack_from("<II", d, at + 8 + 8 * i) for i in range(min(n, 100)))
            page = struct.unpack_from("<H", d, at + where[1] + 4)[0] if 1 in where else 1252
            for k in got:
                if k in where and struct.unpack_from("<I", d, at + where[k])[0] in (30, 31):
                    kind, size = struct.unpack_from("<II", d, at + where[k])
                    b = d[at + where[k] + 8:at + where[k] + 8 + (size * 2 if kind == 31 else size)]
                    code = "utf-16-le" if kind == 31 or page == 1200 else "utf-8" if page == 65001 else f"cp{page}"
                    got[k] = b.decode(code, "replace").split("\0")[0].strip()
        except (FormatError, struct.error, LookupError):
            pass
        return got[2], got[4]
