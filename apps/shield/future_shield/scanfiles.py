# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Have a list of files checked by ClamAV on every processor core, one answer for each file.

Shared by Future Shield's own scan and Future Archive. In order of preference:

 1. future-shield-scan, a small helper that real-time protection ignores. Without it, real-time protection
    checks every file again as the scan opens it, which makes a scan of Home about five times slower.
 2. clamdscan. It uses one core for a --file-list, whatever --multiscan says, so the list is split.
 3. clamscan, one process only: each one loads the whole virus list (about 1 GB) for itself.

Files the helper could not check are tried again with 2, so its limits never decide what is called checked.
"""
from __future__ import annotations

import os
import queue
import shutil
import stat
import subprocess
import tempfile
import threading
from typing import Callable, Iterable, NamedTuple

HELPER = "/usr/libexec/future-shield-scan"


class Answer(NamedTuple):
    path: str
    status: str                 # OK, FOUND or ERROR
    detail: str = ""            # the name of the threat, or why it could not be checked
    archive: bool | None = None     # whether it looks like an archive; None if that was not looked at


def helper() -> str | None:
    """The helper, if it is installed the way it must be: owned by root, setuid, and nobody else can change it."""
    try:
        st = os.stat(HELPER)
    except OSError:
        return None
    ok = st.st_uid == 0 and st.st_mode & stat.S_ISUID and not st.st_mode & 0o022
    return HELPER if ok and os.access(HELPER, os.X_OK) and os.getuid() != 0 else None


class Scan:
    """for answer in Scan(files): ... ; stop() from any thread ends it early."""

    def __init__(self, files: Iterable[str], fallback: Callable[[str], tuple[list[str], str]], split: bool = True):
        self.files = list(files)
        self.fallback, self.split = fallback, split     # fallback(list file) gives the command and its name
        self.engine = ""
        self._procs: list[subprocess.Popen] = []
        self._stopped = False
        self._lock = threading.Lock()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for p in self._procs:
                if p.poll() is None:
                    try:
                        p.terminate()
                    except OSError:
                        pass

    def _start(self, cmd, **kw) -> subprocess.Popen | None:
        with self._lock:
            if self._stopped:
                return None
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, **kw)
            self._procs.append(p)
            return p

    def __iter__(self):
        again = self.files
        exe = helper() if self.split else None
        if exe:
            again = []
            seen = set()
            for n, a in self._ask_helper(exe):
                seen.add(n)
                if a.status == "ERROR":
                    again.append(a.path)
                else:
                    yield a
            if seen:
                self.engine = "clamd"
            again += [f for n, f in enumerate(self.files) if n not in seen]
        if again and not self._stopped:
            yield from self._ask_clamav(again)

    def _ask_helper(self, exe):
        p = self._start([exe], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if p is None:
            return

        def feed():
            try:
                with p.stdin as pipe:
                    for f in self.files:
                        pipe.write(os.fsencode(f) + b"\0")
            except OSError:
                pass                    # it stopped early; what it left is asked again
        feeder = threading.Thread(target=feed, daemon=True)
        feeder.start()
        with p.stdout:
            for line in p.stdout:
                try:
                    n, status, packed, detail = line.decode("utf-8", "replace").rstrip("\n").split("\t", 3)
                    n = int(n)
                    if status not in ("OK", "FOUND", "ERROR") or not 0 <= n < len(self.files):
                        continue
                except ValueError:
                    continue
                yield n, Answer(self.files[n], status, detail, packed == "a")
        p.wait()
        feeder.join()

    def _ask_clamav(self, files):
        from .scanner import parse_line
        # A name with a line break can't be put in a list. Say so, instead of scanning something else.
        listed = [f for f in files if "\n" not in f and "\r" not in f]
        for f in files:
            if "\n" in f or "\r" in f:
                yield Answer(f, "ERROR", "its name has a line break in it")
        if not listed:
            return
        with tempfile.TemporaryDirectory(prefix="future-shield-") as tmp:
            def command(n, part):
                name = os.path.join(tmp, f"{n}.lst")
                with open(name, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
                    f.write("\n".join(part) + "\n")
                return self.fallback(name)
            cmd, self.engine = command(0, listed)
            many = min(os.cpu_count() or 1, 8, 1 + len(listed) // 25) if self.split and self.engine == "clamd" else 1
            cmds = [cmd] if many == 1 else [command(n, listed[n::many])[0] for n in range(many)]
            lines: queue.Queue = queue.Queue(1000)

            def read(cmd):
                try:
                    p = self._start(cmd, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="surrogateescape")
                    if p is not None:
                        with p.stdout:
                            for line in p.stdout:
                                lines.put(line)
                        p.wait()
                except OSError as exc:
                    lines.put(f"{cmd[0]}: {exc} ERROR")
                finally:
                    lines.put(None)
            for c in cmds:
                threading.Thread(target=read, args=(c,), daemon=True).start()
            left, open_ = set(listed), len(cmds)
            while open_:
                line = lines.get()
                if line is None:
                    open_ -= 1
                    continue
                got = parse_line(line)
                if got:
                    left.discard(got[0])
                    yield Answer(*got)
        if not self._stopped:
            for f in sorted(left):
                yield Answer(f, "ERROR", "the scanner gave no answer")
