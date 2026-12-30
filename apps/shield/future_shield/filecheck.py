# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Check one file for viruses, and say honestly when that was not (fully) possible.

Shared by Future Shield, Future Archive, Future Mail and future-winrun, so they all agree.

ClamAV calls a file "OK" without reading it when the file is over MaxFileSize, and stops part-way
through an archive that holds more than its limits. It can report that itself (AlertExceedsMax), but
real-time protection then blocks harmless files, so the sizes are compared here instead. Archives are
never unpacked for this: only the list of contents is read.

    python -m future_shield.filecheck [--ask] FILE

prints what it found and exits with one of the codes below. They start at 10 so that a missing module
or a crash (1, 2, 134...) can never be taken for an answer. With --ask it asks the user about a file
that could not be checked, and exits with CLEAN only if they chose to go on.
"""
from __future__ import annotations

import errno
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import NamedTuple
from future_lang import tr

CLEAN, THREAT, UNCHECKED, TOO_BIG, PARTLY, DECLINED = 10, 11, 12, 13, 14, 15
CLAMD_CONF = Path("/etc/clamav/clamd.conf")
LIMIT_NAME = "Heuristics.Limits.Exceeded"      # what ClamAV calls it when told to report files over its limits
ARCHIVE_SUFFIXES = (".zip", ".jar", ".apk", ".7z", ".tar", ".tgz", ".tbz2", ".txz", ".tar.gz", ".tar.bz2", ".tar.xz")


class Result(NamedTuple):
    state: int
    detail: str = ""


def size_limits() -> tuple[int, int]:
    """(MaxFileSize, MaxScanSize) in bytes: the biggest file, and the most data from one file, it scans."""
    limits = {"MaxFileSize": 25 << 20, "MaxScanSize": 100 << 20}
    try:
        for line in CLAMD_CONF.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.strip().partition(" ")
            if key in limits:
                value = value.strip().upper()
                unit = {"K": 10, "M": 20, "G": 30}.get(value[-1:], 0)
                limits[key] = int(value[:-1] if unit else value) << unit
    except (OSError, ValueError):
        pass                                    # Debian's own limits, as above
    return limits["MaxFileSize"] or 2 << 30, limits["MaxScanSize"] or 1 << 62      # 0 means no limit


def size_limit() -> int:
    """The biggest file the scanner looks into; it calls anything bigger "OK" without reading it."""
    return min(size_limits())


def _listed_sizes(path):
    """Yield (size, position) for each file in an archive, from its list of contents."""
    with open(path, "rb") as f:
        magic = f.read(6)
    if magic[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(path) as z:
            for i in z.infolist():
                yield i.file_size, 0
    elif magic == b"7z\xbc\xaf\x27\x1c":
        import py7zr
        with py7zr.SevenZipFile(path) as z:
            for i in z.list():
                yield i.uncompressed or 0, 0
    else:
        with tarfile.open(path) as t:           # also .tar.gz and friends: each size comes before its data
            for m in t:
                yield m.size if m.isreg() else 0, m.offset_data


def too_big_inside(path) -> bool:
    """True if an archive lists more than the scanner will look into. Stops reading as soon as it knows."""
    biggest, most = size_limits()
    total = 0
    try:
        for size, position in _listed_sizes(path):
            total += size
            if size >= biggest or total >= most or position >= most:
                return True
    except Exception:       # not an archive, damaged, or its list is encrypted: nothing to compare
        pass
    return False


def blocked_by_realtime(path) -> bool:
    """Real-time protection answers EPERM when it blocks a file; ordinary file permissions answer EACCES."""
    try:
        with open(path, "rb"):
            return False
    except OSError as exc:
        return exc.errno == errno.EPERM


def check(path, timeout: float = 300) -> Result:
    path = os.path.abspath(path)
    try:
        size = os.stat(path).st_size
    except OSError as exc:
        return Result(UNCHECKED, str(exc))
    if size >= size_limit():
        return Result(TOO_BIG, f"it is {size / (1 << 20):.0f} MB")
    why = "no virus scanner is installed"
    for tool, args in (("clamdscan", ["--fdpass"]), ("clamscan", ["--alert-exceeds-max=yes"])):
        exe = shutil.which(tool)
        if not exe:
            continue
        try:
            r = subprocess.run([exe, *args, "--no-summary", path], capture_output=True, text=True, errors="replace",
                               timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            why = str(exc)
            continue
        found = [x[:-len(" FOUND")].rpartition(": ")[2] for x in r.stdout.splitlines() if x.endswith(" FOUND")]
        threats = [n for n in found if not n.startswith(LIMIT_NAME)]
        if threats:
            return Result(THREAT, ", ".join(threats))
        if found:
            return Result(PARTLY, "it holds more than the scanner can look into")
        if r.returncode == 1:
            return Result(THREAT, (r.stdout + r.stderr).strip() or "Threat found")
        if r.returncode == 0:
            if too_big_inside(path):
                return Result(PARTLY, "it holds more than the scanner can look into")
            return Result(CLEAN, "No threats found")
        if blocked_by_realtime(path):
            return Result(THREAT, "blocked by real-time protection")
        why = (r.stdout + r.stderr).strip() or f"the scanner stopped with code {r.returncode}"
    return Result(UNCHECKED, why)


def sentence(state: int) -> str:
    """How to tell the user about a file that was not (fully) checked."""
    return {TOO_BIG: "This file is too big to check for viruses.",
            PARTLY: "This file is too big to fully check for viruses."}.get(
                state, "Couldn't check this file for viruses.")


def ask(path, state: int, question: str = "Run it anyway?") -> bool:
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication(["future-shield"])
    app.setApplicationDisplayName("Future Shield")
    box = QMessageBox(QMessageBox.Warning, "Future Shield", f"{sentence(state)} {question}",
                      QMessageBox.Yes | QMessageBox.No)
    box.setInformativeText(tr("{os_basename}\n\nOnly choose Yes if you trust where it came from.", os_basename=os.path.basename(path)))
    box.setDefaultButton(QMessageBox.No)
    box.setEscapeButton(QMessageBox.No)
    return box.exec() == QMessageBox.Yes


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    asking = args[:1] == ["--ask"]
    args = args[asking:]
    if len(args) != 1:
        print("usage: python -m future_shield.filecheck [--ask] FILE", file=sys.stderr)
        return UNCHECKED
    state, detail = check(args[0])
    print(detail)
    if asking and state not in (CLEAN, THREAT):
        return CLEAN if ask(args[0], state) else DECLINED
    return state


if __name__ == "__main__":
    sys.exit(main())
