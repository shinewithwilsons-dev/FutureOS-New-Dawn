# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads the tables of an OpenDocument database (.odb) made with the usual built-in engine (HSQLDB 1.8)."""
from __future__ import annotations

import datetime as dt
import re
import struct

from .common import FormatError, Package
from ..i18n import tr

KIND = {"INTEGER": "number", "BIGINT": "number", "SMALLINT": "number", "TINYINT": "number", "DECIMAL": "number", "NUMERIC": "number", "DOUBLE": "number", "REAL": "number", "FLOAT": "number",
        "DATE": "date", "BOOLEAN": "yesno", "BIT": "yesno", "LONGVARCHAR": "note"}
NAME = r'(?:"((?:[^"]|"")+)"|(\w+))'


def unq(m, a, b) -> str:
    return m[a].replace('""', '"') if m[a] is not None else m[b]


def split(s: str) -> list[str]:
    """Commas outside quotes and brackets."""
    out, deep, quote, cur = [], 0, "", ""
    for c in s:
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "(":
            deep += 1
        elif c == ")":
            deep -= 1
        elif c == "," and not deep:
            out.append(cur.strip())
            cur = ""
            continue
        cur += c
    return out + [cur.strip()]


def unescape(s: str) -> str:
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), s)


class Rows:
    """The binary part: every table is a tree of rows, each at a place in the file."""

    def __init__(self, data: bytes, scale: int) -> None:
        self.d, self.scale = data, scale

    def read(self, root: int, trees: int, types: list[str], most: int = 2_000_000) -> list[list]:
        out, todo, seen = [], [root], set()
        while todo:
            at = todo.pop()
            if at <= 0 or at in seen:
                continue
            seen.add(at)
            if len(seen) > most:
                raise FormatError(tr("The database is too big to bring in."))
            p = at * self.scale + 4
            _, left, right, _ = struct.unpack_from(">iiii", self.d, p)
            out.append(self.row(p + 16 * trees, types))
            todo += [left, right]
        return out

    def row(self, p: int, types: list[str]) -> list:
        r, d = [], self.d
        for t in types:
            there = d[p]
            p += 1
            if not there:
                r.append(None)
                continue
            if t in ("INTEGER", "INT"):
                v, p = struct.unpack_from(">i", d, p)[0], p + 4
            elif t in ("SMALLINT", "TINYINT"):
                v, p = struct.unpack_from(">h", d, p)[0], p + 2
            elif t == "BIGINT":
                v, p = struct.unpack_from(">q", d, p)[0], p + 8
            elif t in ("DOUBLE", "REAL", "FLOAT"):
                v, p = struct.unpack_from(">d", d, p)[0], p + 8
            elif t in ("BOOLEAN", "BIT"):
                v, p = bool(d[p]), p + 1
            elif t in ("DATE", "TIME", "TIMESTAMP"):
                ms = struct.unpack_from(">q", d, p)[0]
                p += 12 if t == "TIMESTAMP" else 8
                when = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=ms)
                when = when.astimezone() if when.year > 1970 else when
                v = when.date().isoformat() if t == "DATE" else when.strftime("%H:%M:%S") if t == "TIME" else when.strftime("%Y-%m-%d %H:%M:%S")
            elif t in ("DECIMAL", "NUMERIC"):
                n = struct.unpack_from(">i", d, p)[0]
                whole = int.from_bytes(d[p + 4:p + 4 + n], "big", signed=True)
                scale = struct.unpack_from(">i", d, p + 4 + n)[0]
                v, p = whole / 10 ** scale if scale else whole, p + 8 + n
            else:
                n = struct.unpack_from(">i", d, p)[0]
                if n < 0 or p + 4 + n > len(d):
                    raise FormatError(tr("The database is damaged."))
                b, p = d[p + 4:p + 4 + n], p + 4 + n
                v = None if t in ("VARBINARY", "BINARY", "LONGVARBINARY", "OTHER", "OBJECT") else b.decode("utf-8", "surrogatepass").encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            r.append(v)
        return r


def read(path):
    """[(table name, field names, kinds, rows)], and what could not be brought in."""
    lost = []
    with Package(path) as z:
        if not z.has("database/script"):
            if any(n.endswith((".fbk", ".fdb")) for n in z.names):
                raise FormatError(tr("This database uses the Firebird engine, which Future Data can't read. In the program that made it, export the tables as CSV and bring those in."))
            raise FormatError(tr("This database only points at another database, so there are no tables in the file."))
        script = z.read("database/script").decode("latin-1")
        props = z.read("database/properties").decode("latin-1") if z.has("database/properties") else ""
        data = z.read("database/data") if z.has("database/data") else b""
        content = z.read("content.xml").decode("utf-8", "replace") if z.has("content.xml") else ""
    m = re.search(r"cache_file_scale=(\d+)", props)
    rows = Rows(data, int(m[1]) if m else 1)
    tables, places, indexes = {}, {}, {}
    for line in script.splitlines():
        m = re.match(rf"CREATE (?:(CACHED|MEMORY|TEXT) )?TABLE {NAME}\((.*)\)\s*$", line)
        if m:
            cols, extra = [], 0
            keyed = False
            for c in split(m[4]):
                k = re.match(rf"{NAME}\s+(\w+)", c)
                if k and not re.match(r"(CONSTRAINT|PRIMARY|UNIQUE|FOREIGN|CHECK)\b", c):
                    cols.append((unescape(unq(k, 1, 2)), k[3].upper()))
                    keyed |= "PRIMARY KEY" in c
                elif re.search(r"\bPRIMARY KEY\b", c):
                    keyed = True
                elif re.search(r"\b(UNIQUE|FOREIGN KEY)\b", c):
                    extra += 1
            tables[unescape(unq(m, 2, 3))] = (cols, [])
            continue
        m = re.match(rf"SET TABLE {NAME} INDEX\s*'([-\d ]+)'", line)
        if m:
            places[unescape(unq(m, 1, 2))] = [int(x) for x in m[3].split()]
            continue
        m = re.match(rf"INSERT INTO {NAME} VALUES\((.*)\)\s*$", line)
        if m and unescape(unq(m, 1, 2)) in tables:
            r = []
            for v in split(m[3]):
                r.append(None if v == "NULL" else unescape(v[1:-1].replace("''", "'")) if v[:1] == "'" else v == "TRUE" if v in ("TRUE", "FALSE") else float(v) if re.search("[.E]", v) else int(v) if re.fullmatch(r"-?\d+", v) else v)
            tables[unescape(unq(m, 1, 2))][1].append(r)
    for t, p in places.items():
        if t in tables and len(p) > 1 and p[0] > 0:
            # one place for each tree, then the next automatic number
            try:
                tables[t][1].extend(rows.read(p[0], len(p) - 1, [k for _, k in tables[t][0]]))
            except (struct.error, IndexError, UnicodeError) as exc:
                raise FormatError(tr("The table {t} can't be read: the database is damaged.", t=t)) from exc
    out = []
    for t, (cols, rs) in tables.items():
        if any(k in ("VARBINARY", "BINARY", "LONGVARBINARY", "OTHER", "OBJECT") for _, k in cols):
            lost.append("pictures and files kept inside the tables")
        out.append((t, [c for c, _ in cols], [KIND.get(k, "text") for _, k in cols], rs))
    for tag, w in (("db:query ", "saved queries (make them again as searches)"), ("<db:component ", "forms and reports (Future Data makes its own form for each table)")):
        if tag in content:
            lost.append(w)
    if not out:
        raise FormatError(tr("There are no tables in this database."))
    return out, sorted(set(lost))
