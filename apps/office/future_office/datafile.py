# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Data's files (.mydata). Each is an ordinary SQLite database, so other programs can read it too.

Every change is saved as it is made. The table "_future" keeps what SQLite can't: field kinds, saved searches and forms.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import shutil
import sqlite3
from pathlib import Path
from .i18n import tr

KINDS = ["text", "note", "number", "money", "date", "yesno", "choice", "link"]
SQL = {"text": "TEXT", "note": "TEXT", "number": "NUMERIC", "money": "NUMERIC", "date": "TEXT", "yesno": "INTEGER", "choice": "TEXT", "link": "INTEGER"}
OPS = {"text": ["has", "is", "isnt", "starts", "empty", "filled"], "number": ["is", "isnt", "over", "under", "between", "empty", "filled"],
       "date": ["is", "after", "before", "between", "past", "coming", "month", "empty", "filled"], "yesno": ["yes", "no"], "choice": ["is", "isnt", "empty", "filled"], "link": ["is", "has", "empty", "filled"]}
OPS["note"], OPS["money"] = OPS["text"], OPS["number"]


class DataError(Exception):
    """Shown to the person as it is."""


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def clean_name(s: str) -> str:
    s = re.sub(r"[\x00-\x1f]", "", s).strip()[:60]
    if not s:
        raise DataError(tr("Give it a name"))
    if s.lower().startswith(("_future", "sqlite_")) or s.lower() == "rowid":
        raise DataError(tr("That name is kept for Future Data itself"))
    return s


def read_date(s: str) -> str:
    """Any usual way of writing a date -> 2024-02-29"""
    s = s.strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(s, f).date().isoformat()
        except ValueError:
            pass
    raise DataError(tr("“{s}” isn't a date. Try 29/02/2024.", s=s))


def read_number(s: str):
    t = re.sub(r"[\s£$€¥,\u00a0]", "", s).replace("−", "-")
    m = re.fullmatch(r"\(([\d.]+)\)", t)
    try:
        v = float("-" + m[1] if m else t)
    except ValueError:
        raise DataError(tr("“{s}” isn't a number", s=s)) from None
    if v != v or v in (float("inf"), float("-inf")):
        raise DataError(tr("“{s}” isn't a number", s=s))
    return int(v) if v == int(v) and abs(v) < 2 ** 53 else v


def store(kind: str, v):
    """What was typed -> what is kept. Nothing typed is kept as nothing."""
    if v is None or isinstance(v, str) and not v.strip():
        return None
    if kind in ("number", "money"):
        v = v if isinstance(v, (int, float)) and not isinstance(v, bool) else read_number(str(v))
        return round(v, 2) if kind == "money" else v
    if kind == "date":
        return v.isoformat()[:10] if isinstance(v, (dt.date, dt.datetime)) else read_date(str(v))
    if kind == "yesno":
        return int(v if isinstance(v, (bool, int)) else str(v).strip().lower() in ("yes", "y", "true", "1", "x", "✓", "on"))
    if kind == "link":
        return int(v)
    return str(v)


def shown(kind: str, v, money: str = "£") -> str:
    if v is None:
        return ""
    if kind == "money" and isinstance(v, (int, float)):
        return ("−" if v < 0 else "") + f"{money}{abs(v):,.2f}"
    if kind == "number" and isinstance(v, (int, float)):
        return f"{v:.12g}"
    if kind == "date":
        try:
            return dt.date.fromisoformat(str(v)[:10]).strftime("%d/%m/%Y")
        except ValueError:
            return str(v)
    if kind == "yesno":
        return "✓" if v else ""
    return str(v)


class DataFile:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if self.path.exists() and self.path.stat().st_size:
            with open(self.path, "rb") as f:
                if f.read(16) != b"SQLite format 3\0":
                    raise DataError(tr("This isn't a Future Data file, or it is damaged."))
        try:
            self.db = sqlite3.connect(self.path, isolation_level=None)
            self.db.execute("PRAGMA foreign_keys=OFF")
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("CREATE TABLE IF NOT EXISTS _future(key TEXT PRIMARY KEY, value TEXT)")
            r = self.db.execute("SELECT value FROM _future WHERE key='about'").fetchone()
            self.meta = json.loads(r[0]) if r else {}
        except (sqlite3.DatabaseError, ValueError) as exc:
            raise DataError(tr("The file can't be opened: {exc}", exc=exc)) from exc
        m = self.meta if isinstance(self.meta, dict) else {}
        self.meta = {"tables": m.get("tables") or {}, "searches": m.get("searches") or [], "forms": m.get("forms") or [], "money": m.get("money") or "£", "order": m.get("order") or []}
        self.undo_steps: list = []
        self.redo_steps: list = []
        self.adopt()

    def close(self) -> None:
        self.db.close()

    def adopt(self) -> None:
        """Tables made by other programs get kinds worked out from their SQL types."""
        real = [r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' AND name<>'_future' ORDER BY rowid")]
        t, new = self.meta["tables"], {}
        for n in [x for x in self.meta["order"] if x in real] + [x for x in real if x not in self.meta["order"]]:
            known = {f["name"]: f for f in t.get(n, []) if isinstance(f, dict) and f.get("kind") in KINDS}
            cols = self.db.execute(f"PRAGMA table_info({q(n)})").fetchall()
            fields = []
            for _, c, sql, _, _, _ in cols:
                if c == "id" and c not in known:
                    continue
                s = (sql or "").upper()
                kind = "number" if re.search("INT|REAL|NUM|DEC|FLOA|DOUB", s) else "date" if s.startswith("DATE") else "yesno" if "BOOL" in s else "text"
                fields.append(known.get(c) or {"name": c, "kind": kind})
            order = list(known)
            fields.sort(key=lambda f: order.index(f["name"]) if f["name"] in order else 999)
            new[n] = fields
        self.meta["tables"], self.meta["order"] = new, list(new)
        self.meta["searches"] = [s for s in self.meta["searches"] if s.get("table") in new]
        self.meta["forms"] = [s for s in self.meta["forms"] if s.get("table") in new]

    def keep(self) -> None:
        self.db.execute("INSERT OR REPLACE INTO _future VALUES('about',?)", (json.dumps(self.meta, ensure_ascii=False),))

    def run(self, sql: str, args=()):
        try:
            return self.db.execute(sql, args)
        except sqlite3.DatabaseError as exc:
            raise DataError(tr("That couldn't be done: {exc}", exc=exc)) from exc

    class _All:
        """Everything inside happens, or nothing does."""
        def __init__(self, d): self.d = d

        def __enter__(self):
            self.outer = self.d.db.in_transaction
            self.meta = json.dumps(self.d.meta)
            if not self.outer:
                self.d.run("BEGIN")

        def __exit__(self, kind, *_):
            if not self.outer:
                self.d.db.execute("COMMIT" if kind is None else "ROLLBACK")
                if kind is not None:
                    self.d.meta = json.loads(self.meta)

    def together(self): return self._All(self)

    # ---- tables and fields
    @property
    def tables(self) -> list[str]:
        return list(self.meta["order"])

    def fields(self, table: str) -> list[dict]:
        if table not in self.meta["tables"]:
            raise DataError(tr("There is no table called {table}", table=table))
        return self.meta["tables"][table]

    def field(self, table: str, name: str) -> dict:
        for f in self.fields(table):
            if f["name"] == name:
                return f
        raise DataError(tr("{table} has no field called {name}", table=table, name=name))

    def add_table(self, name: str, fields: list) -> str:
        """fields: names, or (name, kind) or (name, kind, choices or table linked to)"""
        name = clean_name(name)
        if name.lower() in (t.lower() for t in self.tables):
            raise DataError(tr("There is already a table called {name}", name=name))
        fs = [self._field(*((f,) if isinstance(f, str) else f)) for f in fields]
        low = [f["name"].lower() for f in fs]
        if len(set(low)) != len(low):
            raise DataError(tr("Two fields have the same name"))
        with self.together():
            self.run(f"CREATE TABLE {q(name)}(id INTEGER PRIMARY KEY{''.join(', ' + q(f['name']) + ' ' + SQL[f['kind']] for f in fs)})")
            self.meta["tables"][name] = fs
            self.meta["order"].append(name)
            self.keep()
        self.forget()
        return name

    @staticmethod
    def _field(name: str, kind: str = "text", more=None) -> dict:
        name = clean_name(name)
        if name.lower() == "id":
            raise DataError(tr("“id” is kept for Future Data itself"))
        if kind not in KINDS:
            raise DataError(tr("There is no kind of field called {kind}", kind=kind))
        f = {"name": name, "kind": kind}
        if kind == "choice":
            f["choices"] = [str(x) for x in more or []]
        if kind == "link":
            f["to"] = str(more or "")
        return f

    def rename_table(self, old: str, new: str) -> None:
        new = clean_name(new)
        self.fields(old)
        if new == old:
            return
        if new.lower() in (t.lower() for t in self.tables if t != old):
            raise DataError(tr("There is already a table called {new}", new=new))
        with self.together():
            if new.lower() == old.lower():
                self.run(f"ALTER TABLE {q(old)} RENAME TO {q('_t_' + old)}")
                self.run(f"ALTER TABLE {q('_t_' + old)} RENAME TO {q(new)}")
            else:
                self.run(f"ALTER TABLE {q(old)} RENAME TO {q(new)}")
            t = self.meta["tables"]
            self.meta["tables"] = {new if k == old else k: v for k, v in t.items()}
            self.meta["order"] = [new if k == old else k for k in self.meta["order"]]
            for x in self.meta["searches"] + self.meta["forms"]:
                if x["table"] == old:
                    x["table"] = new
            for fs in self.meta["tables"].values():
                for f in fs:
                    if f.get("to") == old:
                        f["to"] = new
            self.keep()
        self.forget()

    def drop_table(self, name: str) -> None:
        self.fields(name)
        with self.together():
            self.run(f"DROP TABLE {q(name)}")
            del self.meta["tables"][name]
            self.meta["order"].remove(name)
            for k in ("searches", "forms"):
                self.meta[k] = [x for x in self.meta[k] if x["table"] != name]
            self.keep()
        self.forget()

    def add_field(self, table: str, name: str, kind: str = "text", more=None) -> None:
        f = self._field(name, kind, more)
        if f["name"].lower() in (x["name"].lower() for x in self.fields(table)):
            raise DataError(tr("There is already a field called {f_name}", f_name=f['name']))
        with self.together():
            self.run(f"ALTER TABLE {q(table)} ADD COLUMN {q(f['name'])} {SQL[kind]}")
            self.fields(table).append(f)
            self.keep()
        self.forget()

    def change_field(self, table: str, name: str, new_name: str | None = None, kind: str | None = None, more=None) -> int:
        """Returns how many entries could not be turned into the new kind (they are left empty)."""
        f = self.field(table, name)
        new = self._field(new_name or name, kind or f["kind"], more if more is not None else f.get("choices") or f.get("to"))
        if new["name"].lower() in (x["name"].lower() for x in self.fields(table) if x is not f):
            raise DataError(tr("There is already a field called {new_name}", new_name=new['name']))
        bad = 0
        with self.together():
            if new["name"] != name:
                self.run(f"ALTER TABLE {q(table)} RENAME COLUMN {q(name)} TO {q(new['name'])}")
                for x in self.meta["searches"]:
                    if x["table"] == table:
                        x["filters"] = [[new["name"] if a == name else a, *r] for a, *r in x["filters"]]
                        x["sort"] = [[new["name"] if a == name else a, d] for a, d in x["sort"]]
                for x in self.meta["forms"]:
                    if x["table"] == table:
                        x["fields"] = [new["name"] if a == name else a for a in x["fields"]]
            if new["kind"] != f["kind"]:
                for i, v in self.run(f"SELECT id,{q(new['name'])} FROM {q(table)}").fetchall():
                    if v is None:
                        continue
                    try:
                        w = store(new["kind"], shown(f["kind"], v, "") if f["kind"] == "date" else ("yes" if v else "no") if f["kind"] == "yesno" and new["kind"] in ("text", "note", "choice") else v)
                    except (DataError, ValueError):
                        w, bad = None, bad + 1
                    self.run(f"UPDATE {q(table)} SET {q(new['name'])}=? WHERE id=?", (w, i))
            f.clear()
            f.update(new)
            self.keep()
        self.forget()
        return bad

    def drop_field(self, table: str, name: str) -> None:
        f = self.field(table, name)
        if len(self.fields(table)) == 1:
            raise DataError(tr("A table needs at least one field"))
        with self.together():
            self.run(f"ALTER TABLE {q(table)} DROP COLUMN {q(name)}")
            self.fields(table).remove(f)
            for x in self.meta["searches"]:
                if x["table"] == table:
                    x["filters"] = [y for y in x["filters"] if y[0] != name]
                    x["sort"] = [y for y in x["sort"] if y[0] != name]
            for x in self.meta["forms"]:
                if x["table"] == table:
                    x["fields"] = [y for y in x["fields"] if y != name]
            self.keep()
        self.forget()

    def order_fields(self, table: str, names: list[str]) -> None:
        self.fields(table).sort(key=lambda f: names.index(f["name"]) if f["name"] in names else 999)
        self.keep()

    # ---- rows
    def face(self, table: str) -> str:
        """The field that stands for a row when another table links to it: the first one with words in it."""
        fs = self.fields(table)
        return next((f["name"] for f in fs if f["kind"] == "text"), fs[0]["name"]) if fs else "id"

    def link_names(self, table: str) -> dict[int, str]:
        if table not in self.meta["tables"]:
            return {}
        return {i: str(v if v is not None else i) for i, v in self.run(f"SELECT id,{q(self.face(table))} FROM {q(table)}")}

    def _where(self, table: str, filters, match: str, search: str) -> tuple[str, list]:
        parts, args = [], []
        like = lambda s: "%" + re.sub(r"([\\%_])", r"\\\1", str(s)) + "%"
        for name, op, *vals in filters or []:
            f = self.field(table, name)
            c, k = q(name), f["kind"]
            v = vals[0] if vals else None
            if k == "link" and op in ("is", "has") and f.get("to") in self.meta["tables"]:
                c = f"(SELECT {q(self.face(f['to']))} FROM {q(f['to'])} AS _l WHERE _l.id={q(table)}.{q(name)})"
                k = "text"
            if op == "empty": parts.append(f"({c} IS NULL OR {c}='')")
            elif op == "filled": parts.append(f"({c} IS NOT NULL AND {c}<>'')")
            elif op == "yes": parts.append(f"{c}=1")
            elif op == "no": parts.append(f"ifnull({c},0)=0")
            elif op == "has": parts.append(f"{c} LIKE ? ESCAPE '\\'"); args.append(like(v))
            elif op == "starts": parts.append(f"{c} LIKE ? ESCAPE '\\'"); args.append(like(v)[1:])
            elif op in ("past", "coming"):
                n, today = abs(int(read_number(str(v)))), dt.date.today()
                a, b = (today - dt.timedelta(days=n), today) if op == "past" else (today, today + dt.timedelta(days=n))
                parts.append(f"{c} BETWEEN ? AND ?"); args += [a.isoformat(), b.isoformat()]
            elif op == "month": parts.append(f"substr({c},1,7)=?"); args.append(dt.date.today().isoformat()[:7])
            elif op == "between":
                a, b = sorted((store(k, vals[0]), store(k, vals[1])))
                parts.append(f"{c} BETWEEN ? AND ?"); args += [a, b]
            else:
                x = store(k, v)
                sign = {"is": "=", "isnt": "<>", "over": ">", "under": "<", "after": ">", "before": "<"}.get(op)
                if sign is None:
                    raise DataError(tr("There is no test called {op}", op=op))
                fold = " COLLATE NOCASE" if k in ("text", "note", "choice") else ""
                parts.append(f"ifnull({c},'')<>?{fold}" if op == "isnt" else f"{c}{sign}?{fold}"); args.append(x if x is not None else "")
        w = (" AND " if match != "any" else " OR ").join(parts)
        if search.strip():
            s = []
            for f in self.fields(table):
                c = q(f["name"])
                if f["kind"] == "link" and f.get("to") in self.meta["tables"]:
                    c = f"(SELECT {q(self.face(f['to']))} FROM {q(f['to'])} AS _l WHERE _l.id={q(table)}.{c})"
                if f["kind"] == "date":
                    c = f"substr({c},9,2)||'/'||substr({c},6,2)||'/'||substr({c},1,4)"
                if f["kind"] != "yesno":
                    s.append(f"{c} LIKE ? ESCAPE '\\'")
                    args.append(like(search.strip()))
            w = (f"({w}) AND " if w else "") + "(" + " OR ".join(s or ["1"]) + ")"
        return (" WHERE " + w if w else ""), args

    def rows(self, table: str, filters=(), sort=(), match: str = "all", search: str = "") -> list[tuple]:
        """[(id, value, value …)] in the order of the fields."""
        fs = self.fields(table)
        w, args = self._where(table, filters, match, search)
        o = []
        for name, down in sort or []:
            f = self.field(table, name)
            c = q(name)
            if f["kind"] == "link" and f.get("to") in self.meta["tables"]:
                c = f"(SELECT {q(self.face(f['to']))} FROM {q(f['to'])} AS _l WHERE _l.id={q(table)}.{c})"
            o.append(f"{c} IS NULL, {c} COLLATE NOCASE {'DESC' if down else 'ASC'}")
        return self.run(f"SELECT id{''.join(',' + q(f['name']) for f in fs)} FROM {q(table)}{w} ORDER BY {', '.join(o + ['id'])}", args).fetchall()

    def row(self, table: str, rid: int) -> dict:
        r = self.run(f"SELECT id{''.join(',' + q(f['name']) for f in self.fields(table))} FROM {q(table)} WHERE id=?", (rid,)).fetchone()
        if r is None:
            raise DataError(tr("That row isn't there any more"))
        return dict(zip(["id"] + [f["name"] for f in self.fields(table)], r))

    def _write(self, table: str, rid: int, values: dict | None) -> dict | None:
        """Puts a row in this state (None: gone). Returns the state before."""
        try:
            old = self.row(table, rid)
        except DataError:
            old = None
        if values is None:
            self.run(f"DELETE FROM {q(table)} WHERE id=?", (rid,))
        elif old is None:
            v = {**values, "id": rid}
            self.run(f"INSERT INTO {q(table)}({','.join(map(q, v))}) VALUES({','.join('?' * len(v))})", list(v.values()))
        else:
            v = {k: x for k, x in values.items() if k != "id"}
            if v:
                self.run(f"UPDATE {q(table)} SET {','.join(q(k) + '=?' for k in v)} WHERE id=?", [*v.values(), rid])
        return old

    def change(self, table: str, changes: list[tuple[int, dict | None]]) -> None:
        """One step that can be undone. changes: (row id, new values, or None to delete it)."""
        kinds = {f["name"]: f["kind"] for f in self.fields(table)}
        for _, v in changes:
            for k in v or {}:
                if k != "id" and k not in kinds:
                    raise DataError(tr("{table} has no field called {k}", table=table, k=k))
        done = []
        with self.together():
            for rid, v in changes:
                v = None if v is None else {k: store(kinds[k], x) for k, x in v.items() if k != "id"}
                done.append((rid, self._write(table, rid, v), v))
        self.undo_steps.append((table, done))
        del self.undo_steps[:-200]
        self.redo_steps.clear()

    def add(self, table: str, values: dict | None = None) -> int:
        rid = self.run(f"SELECT ifnull(max(id),0)+1 FROM {q(table)}").fetchone()[0]
        self.change(table, [(rid, values or {})])
        return rid

    def add_many(self, table: str, rows: list[dict]) -> list[int]:
        first = self.run(f"SELECT ifnull(max(id),0)+1 FROM {q(table)}").fetchone()[0]
        ids = list(range(first, first + len(rows)))
        self.change(table, list(zip(ids, rows)))
        return ids

    def set(self, table: str, rid: int, name: str, value) -> None:
        self.change(table, [(rid, {name: value})])

    def delete(self, table: str, ids) -> None:
        self.change(table, [(i, None) for i in ids])

    def forget(self) -> None:
        """Undo works on rows. Changing a table's shape starts a new list."""
        self.undo_steps.clear()
        self.redo_steps.clear()

    def undo(self) -> str | None:
        if not self.undo_steps:
            return None
        table, done = self.undo_steps.pop()
        with self.together():
            for rid, old, _ in reversed(done):
                self._write(table, rid, old)
        self.redo_steps.append((table, done))
        return table

    def redo(self) -> str | None:
        if not self.redo_steps:
            return None
        table, done = self.redo_steps.pop()
        with self.together():
            for rid, _, new in done:
                self._write(table, rid, new)
        self.undo_steps.append((table, done))
        return table

    # ---- searches and forms
    def save_search(self, name: str, table: str, filters=(), sort=(), match: str = "all") -> None:
        self._where(table, filters, match, "")
        for n, _ in sort:
            self.field(table, n)
        name = clean_name(name)
        self.meta["searches"] = [s for s in self.meta["searches"] if s["name"] != name] + [{"name": name, "table": table, "filters": [list(f) for f in filters], "sort": [list(s) for s in sort], "match": match}]
        self.keep()

    def run_search(self, name: str) -> list[tuple]:
        s = next((s for s in self.meta["searches"] if s["name"] == name), None)
        if s is None:
            raise DataError(tr("There is no search called {name}", name=name))
        return self.rows(s["table"], s["filters"], s["sort"], s["match"])

    def save_form(self, name: str, table: str, fields: list[str], title: str = "") -> None:
        for f in fields:
            self.field(table, f)
        name = clean_name(name)
        self.meta["forms"] = [s for s in self.meta["forms"] if s["name"] != name] + [{"name": name, "table": table, "fields": list(fields), "title": title or name}]
        self.keep()

    def forget_saved(self, what: str, name: str) -> None:
        self.meta[what] = [s for s in self.meta[what] if s["name"] != name]
        self.keep()

    def totals(self, table: str, rows: list[tuple]) -> dict[str, float]:
        out = {}
        for i, f in enumerate(self.fields(table), 1):
            if f["kind"] in ("number", "money"):
                out[f["name"]] = round(sum(r[i] for r in rows if isinstance(r[i], (int, float))), 6)
        return out

    # ---- other files
    def export_csv(self, path, table: str, rows: list[tuple] | None = None) -> int:
        fs = self.fields(table)
        rows = self.rows(table) if rows is None else rows
        names = {f["name"]: self.link_names(f.get("to", "")) for f in fs if f["kind"] == "link"}
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow([f["name"] for f in fs])
            for r in rows:
                line = []
                for f, v in zip(fs, r[1:]):
                    s = "" if v is None else names[f["name"]].get(v, "") if f["kind"] == "link" else ("yes" if v else "no") if f["kind"] == "yesno" else shown(f["kind"], v) if f["kind"] == "date" else f"{v:.2f}" if f["kind"] == "money" and isinstance(v, (int, float)) else str(v)
                    # a cell that starts like a formula could run in a spreadsheet, so it goes out as words
                    line.append("'" + s if s and s[0] in "=+@\t\r" or s[:1] == "-" and not re.fullmatch(r"-[\d.,]+", s) else s)
                w.writerow(line)
        return len(rows)

    def import_csv(self, path, name: str = "") -> tuple[str, int]:
        raw = Path(path).read_bytes()
        for enc in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw.decode("latin-1")
        first = text.split("\n", 1)[0]
        sep = max(",;\t|", key=first.count)
        lines = [r for r in csv.reader(io.StringIO(text), delimiter=sep) if any(c.strip() for c in r)]
        if not lines:
            raise DataError(tr("The file is empty"))
        return self.import_rows(name or Path(path).stem, lines[0], lines[1:])

    def import_rows(self, name: str, heads: list[str], rows: list[list], kinds: list[str] | None = None) -> tuple[str, int]:
        width = max([len(heads)] + [len(r) for r in rows])
        used, names = set(), []
        for i in range(width):
            h = (str(heads[i]).strip() if i < len(heads) else "") or tr("Field {i_1}", i_1=i + 1)
            h = {"id": "Number id"}.get(h.lower(), h)[:55]
            n, k = h, 2
            while n.lower() in used:
                n, k = f"{h} {k}", k + 1
            used.add(n.lower())
            names.append(n)
        cols = [[(r[i] if i < len(r) else None) for r in rows] for i in range(width)]
        kinds = kinds or [guess(c) for c in cols]
        base, t, k = clean_name(name), clean_name(name), 2
        while t.lower() in (x.lower() for x in self.tables):
            t, k = f"{base} {k}", k + 1
        with self.together():
            self.add_table(t, [(n, k) for n, k in zip(names, kinds)])
            for i in range(len(rows)):
                v = []
                for c, kind in zip(cols, kinds):
                    try:
                        v.append(store(kind, c[i]))
                    except DataError:
                        v.append(None)
                self.run(f"INSERT INTO {q(t)}({','.join(map(q, names))}) VALUES({','.join('?' * width)})", v)
        return t, len(rows)

    def copy_to(self, path) -> None:
        """A copy made while the file is open is still a whole file."""
        tmp = Path(str(path) + ".tmp")
        tmp.unlink(missing_ok=True)
        out = sqlite3.connect(tmp)
        try:
            self.db.backup(out)
        finally:
            out.close()
        shutil.move(tmp, path)


def guess(col: list) -> str:
    vals = [str(v).strip() for v in col if v not in (None, "") and str(v).strip()]
    if not vals:
        return "text"
    if all(v.lower() in ("yes", "no", "true", "false") for v in vals):
        return "yesno"

    def fits(kind):
        try:
            for v in vals:
                store(kind, v)
            return True
        except DataError:
            return False
    if fits("number"):
        if any(re.match(r"\+?0\d", v) or len(re.sub(r"\D", "", v)) > 15 for v in vals):
            return "text"                               # phone numbers and codes keep their 0s
        return "money" if any(re.search("[£$€¥]", v) for v in vals) else "number"
    if fits("date"):
        return "date"
    if any("\n" in v or len(v) > 200 for v in vals):
        return "note"
    return "text"
