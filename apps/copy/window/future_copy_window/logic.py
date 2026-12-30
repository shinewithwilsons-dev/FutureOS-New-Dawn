"""Everything the window decides, without any Qt, so it can be tested on its own."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

REASONS = {
    "exists": "Something with this name is already there.",
    "permission": "You don't have permission to read or change this.",
    "blocked": "Blocked. It is protected, or Future Shield found a threat in it.",
    "missing": "It is not there any more.",
    "read-only": "The disk can only be read, not written to.",
    "too-big": "This file is too big for that disk. USB sticks often stop at 4 GB for each file.",
    "disk-fault": "The disk could not be read or written. It may be damaged.",
    "name": "That disk cannot store this name.",
    "full": "The disk is full.",
}


def human(n: float) -> str:
    if n < 1000:
        return f"{int(n)} bytes"
    for unit in ("KB", "MB", "GB"):
        n /= 1000
        if n < 999.5:
            return f"{n:.0f} {unit}" if n >= 10 or unit == "KB" else f"{n:.1f} {unit}"
    return f"{n / 1000:.1f} TB"


def count(n: int, one: str = "item") -> str:
    return f"1 {one}" if n == 1 else f"{n:,} {one}s"


def time_left(seconds: float) -> str:
    if seconds < 5:
        return "a few seconds left"
    if seconds < 55:
        return f"about {round(seconds / 5) * 5} seconds left"
    m = max(1, round(seconds / 60))
    if m < 60:
        return f"about {count(m, 'minute')} left"
    return f"about {count(round(m / 60), 'hour')} left"


def reason(kind: str, message: str) -> str:
    text = REASONS.get(kind)
    if text is None:
        text = message.split(" (os error")[0]
        text = f"It {text}." if text.startswith(("is ", "changed", "became")) else text[:1].upper() + text[1:] + "."
    return text


def clipboard_files(uri_list: bytes, cut: bytes) -> tuple[list[str], bool, int]:
    """Files on the clipboard, whether they were cut, and how many are not on this computer."""
    files, elsewhere = [], 0
    for line in uri_list.decode("utf-8", "replace").splitlines():
        if not line or line.startswith("#"):
            continue
        u = urlsplit(line)
        if u.scheme == "file" and u.netloc in ("", "localhost"):
            files.append(os.fsdecode(unquote_bytes(line)))
        else:
            elsewhere += 1
    return files, cut.strip() == b"1", elsewhere


def unquote_bytes(uri: str) -> bytes:
    path = uri[len("file://"):]
    path = path[path.index("/"):]
    return unquote(path, encoding="latin-1").encode("latin-1") if path.isascii() else unquote(path).encode()


def copy_name(path: str, taken) -> str:
    """'photo.jpg' becomes 'photo (copy).jpg', then 'photo (copy 2).jpg'."""
    p = Path(path)
    stem, ext = (p.name, "") if p.is_dir() and not p.is_symlink() else (p.stem, p.suffix)
    if stem.endswith(".tar"):
        stem, ext = stem[:-4], ".tar" + ext
    n = 1
    while True:
        name = f"{stem} (copy{'' if n == 1 else f' {n}'}){ext}"
        if not taken(name):
            return name
        n += 1


@dataclass
class Job:
    sources: list[str]
    target: str


def plan(sources: list[str], folder: str, move: bool) -> list[Job]:
    """One run for everything, plus one for each file copied next to itself, which needs a new name."""
    here = os.path.realpath(folder)
    beside = [s for s in sources if os.path.realpath(os.path.dirname(os.path.abspath(s))) == here]
    rest = [s for s in sources if s not in set(beside)]
    jobs = [Job(rest, folder)] if rest else []
    if not move:                                    # moving something to where it already is: nothing to do
        used: set[str] = set()
        for s in beside:
            name = copy_name(s, lambda n: n in used or os.path.lexists(os.path.join(folder, n)))
            used.add(name)
            jobs.append(Job([s], os.path.join(folder, name)))
    return jobs


def command(job: Job, move: bool, existing: str = "", check: bool = False) -> tuple[list[str], bytes]:
    """Arguments and standard input. Names travel through standard input: there may be thousands."""
    args = ["--progress=json", "--stdin0"]
    if check:
        args.append("--check")
    if move:
        args.append("--move")
    if existing:
        args.append("--" + existing)
    return args + ["--", job.target], b"".join(os.fsencode(s) + b"\0" for s in job.sources)


@dataclass
class State:
    """What one run of future-copy has told us so far."""
    move: bool = False
    files: int = 0
    total_files: int = 0
    bytes: int = 0
    total_bytes: int = 0
    counting: bool = True
    tidying: bool = False
    result: str = ""
    errors: int = 0
    warnings: int = 0
    skipped: int = 0
    conflicts: int = 0
    problems: list[tuple[str, str]] = field(default_factory=list)
    existing: list[str] = field(default_factory=list)
    fixed: int = 0                                  # conflicts that replacing cannot solve
    _marks: list[tuple[float, int]] = field(default_factory=list)
    _rest: bytes = b""

    def feed(self, data: bytes, now: float) -> None:
        *lines, self._rest = (self._rest + data).split(b"\n")
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            kind = e.pop("event", "")
            if kind == "error":
                self.problems.append((e["path"], reason(e["kind"], e["message"])))
            elif kind == "conflict":
                self.existing.append(e["path"])
                self.fixed += not e["can_replace"]
            else:
                for k, v in e.items():
                    if k in ("files", "total_files", "bytes", "total_bytes", "counting", "tidying",
                             "result", "errors", "warnings", "skipped", "conflicts"):
                        setattr(self, k, v)
                self._marks = [m for m in self._marks if now - m[0] < 5] + [(now, self.bytes)]

    @property
    def speed(self) -> float:
        """Bytes a second over the last few seconds."""
        if len(self._marks) < 2:
            return 0.0
        (t0, b0), (t1, b1) = self._marks[0], self._marks[-1]
        return (b1 - b0) / (t1 - t0) if t1 - t0 >= 0.3 else 0.0

    @property
    def fraction(self) -> float | None:
        """Between 0 and 1, or None while the total is not known."""
        if self.counting:
            return None
        # Every file also costs something, however small it is.
        total = self.total_bytes + self.total_files * 20_000
        return (self.bytes + self.files * 20_000) / total if total else 1.0

    def detail(self) -> str:
        if self.tidying:
            return "Checking the copies and removing the originals…"
        if self.counting:
            return f"{count(self.files, 'file')} done, still counting…"
        parts = [f"{self.files:,} of {count(self.total_files, 'file')}", f"{human(self.bytes)} of {human(self.total_bytes)}"]
        if self.speed > 0:
            parts.append(f"{human(self.speed)} a second")
            left = (self.total_bytes - self.bytes) / self.speed
            if left > 0:
                parts.append(time_left(left))
        return "  ·  ".join(parts)

    def outcome(self) -> str:
        """The headline when it is over."""
        done = "moved" if self.move else "copied"
        if self.result == "ok":
            return f"{'Moved' if self.move else 'Copied'}." if not self.skipped else f"Done. {count(self.skipped, 'file')} already there {'was' if self.skipped == 1 else 'were'} left alone."
        if self.result == "cancelled" and not self.files:
            return "Cancelled. Nothing was " + done + "."
        if self.result == "cancelled":
            return "Cancelled. No originals were removed." if self.move and not self.tidying else f"Cancelled. {count(self.files, 'file')} {'was' if self.files == 1 else 'were'} already {done}."
        if self.result == "disk-full":
            return "The disk is full." + (" Your originals are all still there." if self.move else f" {count(self.files, 'file')} fitted.")
        if self.errors:
            rest = f" The other {count(self.files, 'file')} {'was' if self.files == 1 else 'were'}." if self.files else ""
            return f"{count(self.errors)} could not be {done}.{rest}"
        return "Something went wrong, and the copying stopped."
