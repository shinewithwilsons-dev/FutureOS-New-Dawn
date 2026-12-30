# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Copies of files from before Ultron changed them, so one click puts them back.

A file change keeps that one file. A command could touch anything, so the working folder is copied first when it is
small enough (on FutureOS New Dawn's btrfs disk a copy shares the original's space). What a command does elsewhere can't be
undone, and the card says so.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import stat
import time
from pathlib import Path

from .store import data_dir
from future_lang import tr

FICLONE = 0x40049409
MOST_FILES, MOST_BYTES = 3000, 200 * 1024 * 1024
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "target"}


class CantUndo(Exception):
    pass


def digest(path: str | Path) -> str | None:
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


def copy(src: str | Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(src, "rb") as a, open(dst, "wb") as b:
        try:
            fcntl.ioctl(b.fileno(), FICLONE, a.fileno())
        except OSError:
            shutil.copyfileobj(a, b, 1024 * 1024)
    shutil.copystat(src, dst)


class Undo:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or data_dir() / "undo"

    def _files(self, folder: str) -> dict[str, tuple] | None:
        """Every ordinary file in a folder, or None when there are too many to copy."""
        out, total = {}, 0
        for base, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if d not in SKIP and not os.path.islink(os.path.join(base, d))]
            for n in names:
                p = os.path.join(base, n)
                try:
                    s = os.lstat(p)
                except OSError:
                    continue
                if not stat.S_ISREG(s.st_mode):
                    continue
                total += s.st_size
                out[p] = (s.st_size, s.st_mtime_ns, s.st_ino, s.st_ctime_ns)
                if len(out) > MOST_FILES or total > MOST_BYTES:
                    return None
        return out

    def before(self, kind: str, target: str) -> dict | None:
        """Call just before an action. kind: "change" (target is a file) or "run" (target is the folder).
        Returns the record to hand to after(), or None when it can't be undone."""
        ident = f"{int(time.time() * 1000)}-{os.urandom(3).hex()}"
        d = self.root / ident
        rec = {"id": ident, "kind": kind, "files": [], "at": time.time_ns()}
        if kind == "change":
            if os.path.lexists(target) and not os.path.isfile(target):
                return None
            had = os.path.isfile(target)
            if had:
                copy(target, d / "0")
            rec["files"].append({"path": target, "copy": "0" if had else None, "was": digest(target)})
            return rec
        if os.path.realpath(target) in ("/", os.path.realpath(Path.home())):
            return None
        found = self._files(target)
        if found is None:
            return None
        rec["folder"], rec["seen"] = target, {}
        for n, (p, info) in enumerate(found.items()):
            try:
                copy(p, d / str(n))
            except OSError:
                continue
            rec["seen"][p] = [str(n), *info]
        return rec

    def after(self, rec: dict | None) -> dict | None:
        """Call when the action is over. Keeps only what really changed; None if nothing did."""
        if rec is None:
            return None
        d = self.root / rec["id"]
        if rec["kind"] == "run":
            seen, now = rec.pop("seen"), self._files(rec["folder"]) or {}
            for p, (name, *info) in seen.items():
                # a file touched just before the copy can change again without its times moving: look inside it
                same = tuple(info) == now.get(p) and info[1] < rec["at"] - 1_000_000_000
                if not same and digest(p) != digest(d / name):
                    rec["files"].append({"path": p, "copy": name, "was": digest(d / name)})
                else:
                    (d / name).unlink(missing_ok=True)
            rec["files"] += [{"path": p, "copy": None, "was": None} for p in now if p not in seen]
        for f in rec["files"]:
            f["now"] = digest(f["path"])
        rec["files"] = [f for f in rec["files"] if f["now"] != f["was"]]
        if not rec["files"]:
            shutil.rmtree(d, ignore_errors=True)
            return None
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        (d / "record.json").write_text(json.dumps(rec))
        return rec

    def load(self, ident: str) -> dict | None:
        try:
            return json.loads((self.root / ident / "record.json").read_text())
        except (OSError, ValueError):
            return None

    def changed_since(self, rec: dict) -> list[str]:
        """Files the user (or anything else) has changed since: undoing would lose that."""
        return [f["path"] for f in rec["files"] if digest(f["path"]) != f["now"]]

    def undo(self, rec: dict, force: bool = False) -> list[str]:
        """Put everything back. Files changed since are only touched with force, and are kept beside it."""
        if rec.get("undone"):
            raise CantUndo(tr("This has already been undone."))
        later = self.changed_since(rec)
        if later and not force:
            raise CantUndo(tr("Changed since: ") + ", ".join(later))
        d, done = self.root / rec["id"], []
        missing = [f["path"] for f in rec["files"] if f["copy"] is not None and digest(d / f["copy"]) != f["was"]]
        if missing:
            raise CantUndo(tr("The saved copy is missing or damaged: ") + ", ".join(missing))
        for f in rec["files"]:
            p = f["path"]
            if p in later and os.path.isfile(p):
                copy(p, Path(f"{p}.before-undo-{time.strftime('%H%M%S')}"))
            if f["copy"] is None:
                if os.path.isfile(p):
                    os.unlink(p)
            else:
                tmp = Path(f"{p}.undo-tmp")
                copy(d / f["copy"], tmp)
                os.replace(tmp, p)
            done.append(p)
        rec["undone"] = True
        (d / "record.json").write_text(json.dumps(rec))
        return done

    def forget(self, ident: str) -> None:
        if ident and "/" not in ident and ident not in (".", ".."):
            shutil.rmtree(self.root / ident, ignore_errors=True)
