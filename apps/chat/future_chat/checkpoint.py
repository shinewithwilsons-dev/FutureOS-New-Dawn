# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Checkpoints of a code folder, and the changes since one, for the review.

They live in a small git store of this app's own, outside the folder: the user's git never sees them, and a folder
without git has them too. What .gitignore leaves out isn't kept, nor are files over 10 MB.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field

from . import repo
from future_lang import tr

BIGGEST = 10 * 1024 * 1024
EXCLUDE = "\n".join(sorted(repo.SKIP - {".git"})) + "\n"


def lines(data: bytes) -> list[bytes]:
    """Lines as git counts them, each with its end."""
    out = data.split(b"\n")
    return [x + b"\n" for x in out[:-1]] + ([out[-1]] if out[-1] else [])


@dataclass
class Hunk:
    a: int                                       # first line in the old text, counted from 0
    old: list[bytes]
    b: int
    new: list[bytes]


@dataclass
class Change:
    name: str
    kind: str                                    # new | changed | deleted
    old: tuple[str, str]                         # mode and blob, "" when it isn't there
    new: tuple[str, str]
    hunks: list[Hunk] = field(default_factory=list)
    binary: bool = False

    @property
    def counts(self) -> tuple[int, int]:
        return sum(len(h.new) for h in self.hunks), sum(len(h.old) for h in self.hunks)


class Checkpoints:
    def __init__(self, folder: str) -> None:
        self.folder = os.path.realpath(folder)
        self.store = repo.home_of(folder) / "points.git"
        self.lock = threading.RLock()
        if not (self.store / "HEAD").exists():
            subprocess.run(["git", "init", "-q", "--bare", "--template=", str(self.store)], check=True, capture_output=True)
        (self.store / "info").mkdir(exist_ok=True)
        (self.store / "info/exclude").write_text(EXCLUDE)
        (self.store / "info/attributes").write_text("* -text -eol -ident -filter -working-tree-encoding -diff\n")      # keep the bytes as they are

    def _git(self, *args: str, give: bytes | None = None, index: str | None = None) -> bytes:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8",
               "GIT_DIR": str(self.store), "GIT_WORK_TREE": self.folder, **({"GIT_INDEX_FILE": index} if index else {})}
        p = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "gc.auto=0", "-c", "core.bare=false", "-c", "core.fileMode=true",
                            "-c", "core.untrackedCache=false", "-c", "core.looseCompression=1", *args],
                           input=give, stdin=subprocess.DEVNULL if give is None else None, capture_output=True, env=env, cwd=self.folder, timeout=120)
        if p.returncode:
            raise repo.GitError(p.stderr.decode("utf-8", "replace").strip())
        return p.stdout

    # ---- taking and going back
    def take(self) -> str:
        """Remember the folder as it is now. Returns the checkpoint's name; the same state always has the same name."""
        with self.lock:
            names, gone = [], []
            for n in dict.fromkeys(self._git("ls-files", "-z", "-co", "--exclude-standard").split(b"\0")):
                if not n or n.endswith(b"/"):
                    continue
                try:
                    s = os.lstat(os.path.join(os.fsencode(self.folder), n))
                except OSError:
                    s = None
                if s is None or stat.S_ISDIR(s.st_mode):      # deleted, or now a folder with that name
                    gone.append(n)
                elif s.st_size <= BIGGEST and (stat.S_ISREG(s.st_mode) or stat.S_ISLNK(s.st_mode)):
                    names.append(n)
            if gone:
                self._git("update-index", "-z", "--force-remove", "--stdin", give=b"\0".join(gone) + b"\0")
            self._git("update-index", "-z", "--add", "--remove", "--replace", "--stdin", give=b"\0".join(names) + b"\0" if names else b"")
            return self._git("write-tree").decode().strip()

    def _between(self, one: str, two: str) -> list[tuple[str, tuple, tuple]]:
        parts = self._git("diff-tree", "-r", "-z", "--no-renames", one, two).split(b"\0")
        out = []
        for info, name in zip(parts[::2], parts[1::2]):
            m1, m2, b1, b2, _s = info.decode().lstrip(":").split()
            out.append((os.fsdecode(name), (m1, b1) if int(m1) else ("", ""), (m2, b2) if int(m2) else ("", "")))
        return out

    def blob(self, ident: str) -> bytes:
        return self._git("cat-file", "blob", ident) if ident else b""

    def _put(self, name: str, mode: str, data: bytes) -> None:
        """Write or delete one file, never through a link to somewhere else."""
        p = os.path.join(self.folder, name)
        up = os.path.realpath(os.path.dirname(p))
        if up != self.folder and not up.startswith(self.folder + "/") or ".git" in name.split("/"):
            raise repo.GitError(tr("{name} leads out of the folder, so it wasn't touched.", name=name))
        if not mode:
            if os.path.lexists(p):
                os.unlink(p)
            while up != self.folder and not os.listdir(up):
                os.rmdir(up)
                up = os.path.dirname(up)
            return
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".ultron-", dir=os.path.dirname(p))
        os.close(fd)
        if mode == "120000":
            os.unlink(tmp)
            os.symlink(data, os.fsencode(tmp))
        else:
            with open(tmp, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o755 if mode == "100755" else 0o644)
        os.replace(tmp, p)

    def go_back(self, point: str) -> tuple[str, list[str]]:
        """Make the folder as it was. Returns the checkpoint of how it was just before (to change your mind) and the files."""
        with self.lock:
            now = self.take()
            todo = self._between(now, point)
            for name, _had, (mode, _b) in todo:               # first make room: a folder may have been a file
                if not mode:
                    self._put(name, "", b"")
            for name, _had, (mode, ident) in todo:
                if mode:
                    self._put(name, mode, self.blob(ident))
            return now, [n for n, *_ in todo]

    # ---- the review
    def changes(self, since: str, now: str | None = None) -> list[Change]:
        with self.lock:
            out = []
            for name, old, new in self._between(since, now or self.take()):
                c = Change(name, "deleted" if not new[0] else "new" if not old[0] else "changed", old, new)
                a, b = self.blob(old[1]), self.blob(new[1])
                if b"\0" in a[:8000] or b"\0" in b[:8000] or "120000" in (old[0], new[0]):
                    c.binary = True
                else:
                    c.hunks = self.hunks(a, b, old[1], new[1])
                out.append(c)
            return out

    def hunks(self, a: bytes, b: bytes, one: str, two: str) -> list[Hunk]:
        old, new = lines(a), lines(b)
        if not one or not two:
            return [Hunk(0, old, 0, new)] if old or new else []
        words = self._git("diff", "--text", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", "--patience", one, two)
        out = []
        for m in re.finditer(rb"(?m)^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", words):
            a0, an, b0, bn = int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1)
            a0, b0 = a0 - 1 if an else a0, b0 - 1 if bn else b0
            out.append(Hunk(a0, old[a0:a0 + an], b0, new[b0:b0 + bn]))
        return out

    def _write_blob(self, data: bytes) -> str:
        return self._git("hash-object", "-w", "--stdin", give=data).decode().strip()

    def _with(self, point: str, name: str, mode: str, ident: str) -> str:
        """The same checkpoint with one file different."""
        with tempfile.TemporaryDirectory(dir=self.store) as d:
            index = os.path.join(d, "index")
            self._git("read-tree", point, index=index)
            line = f"{mode or '0'} {ident or '0' * 40}\t".encode() + os.fsencode(name) + b"\0"
            self._git("update-index", "-z", "--index-info", give=line, index=index)
            return self._git("write-tree", index=index).decode().strip()

    def accept(self, since: str, c: Change, hunk: Hunk | None = None) -> str:
        """The user is happy with this: from now on it counts as how the file was. Returns the new starting point."""
        with self.lock:
            if hunk is None or len(c.hunks) == 1:
                return self._with(since, c.name, *c.new)
            old = lines(self.blob(c.old[1]))
            old[hunk.a:hunk.a + len(hunk.old)] = hunk.new
            return self._with(since, c.name, c.old[0], self._write_blob(b"".join(old)))

    def reject(self, c: Change, hunk: Hunk | None = None) -> None:
        """Put this back as it was. Refuses if the file has changed since the review was drawn."""
        with self.lock:
            p = os.path.join(self.folder, c.name)
            now = os.fsencode(os.readlink(p)) if os.path.islink(p) else open(p, "rb").read() if os.path.isfile(p) else b""
            if now != self.blob(c.new[1]) or os.path.lexists(p) != bool(c.new[0]):
                raise repo.GitError(tr("{c_name} has changed since. Look at it again first.", c_name=c.name))
            if hunk is None or len(c.hunks) == 1:
                self._put(c.name, c.old[0], self.blob(c.old[1]))
                return
            new = lines(now)
            new[hunk.b:hunk.b + len(hunk.new)] = hunk.old
            self._put(c.name, c.new[0], b"".join(new))
