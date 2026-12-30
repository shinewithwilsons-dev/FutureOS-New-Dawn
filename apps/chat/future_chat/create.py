# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Making things with code: files out of an answer, into a folder of their own, and run in a closed box.

The box (bubblewrap) has no network, sees only the system's programs and this one folder, and is ended when it takes
too long or too much memory. Everything here is plain Python: the window decides when, and asks the user first.
"""
from __future__ import annotations

import base64
import glob
import mimetypes
import os
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

PYTHON = "/opt/future-apps/venv/bin/python"      # has numpy, scipy, Pillow, matplotlib, openpyxl and reportlab
FONTS = "/usr/share/future-chat/fonts"             # matplotlib's list of fonts, made once when FutureOS New Dawn is built
SECONDS, FIXES = 60, 3
MEMORY = 1024                                    # MB
TOLD = 1500                                      # characters of an error given back to the model
KEEP = 20_000                                    # characters of output kept
ASK = ("You are making something for the user with code. Write complete, working files, each in its own code block that starts "
       "with its name, like ```html file=index.html or ```python file=main.py. Always give whole files, never parts. "
       "FutureOS New Dawn saves them, runs them in a closed box and shows the result, so don't explain how to run them. "
       "There is no internet: use no outside libraries, fonts, pictures or links. Web pages: one index.html with its CSS and "
       "JavaScript inside. Python: numpy, scipy, Pillow, matplotlib, openpyxl and reportlab are there; no input() and no windows; "
       "save charts and documents as files in the current folder. If you are shown an error, fix it and give the whole file again.")
USUAL = {"html": "index.html", "svg": "drawing.svg", "python": "main.py", "py": "main.py", "css": "style.css", "javascript": "script.js",
         "js": "script.js", "markdown": "notes.md", "md": "notes.md"}
ALLOWED = {".html", ".htm", ".css", ".js", ".mjs", ".py", ".svg", ".md", ".txt", ".csv", ".json", ".xml", ".toml", ".yaml", ".yml", ".ini"}
FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})[ \t]*([^\n]*)\n(.*?)(?:^ {0,3}\2[`~]*[ \t]*$|\Z)", re.M | re.S)
NAME, SPACED = r"[\w./][\w.\-/]*\.[A-Za-z]{1,5}", r"[\w./][\w .\-/]*\.[A-Za-z]{1,5}"
NET = re.compile(r"Name or service not known|Temporary failure in name resolution|Network is unreachable|getaddrinfo|URLError|ConnectionError")


@dataclass
class File:
    name: str
    text: str


def safe(name: str) -> str | None:
    """A name inside the folder, or None. No hidden files, no way out, only kinds of file that make sense."""
    parts = [p.strip() for p in name.strip().removeprefix("./").split("/")]
    if len(parts) > 3 or any(not re.fullmatch(r"\w[\w .\-]{0,59}", p) or p.endswith(".") for p in parts):
        return None
    return "/".join(parts) if Path(parts[-1]).suffix.lower() in ALLOWED else None


def files(answer: str) -> tuple[list[File], bool]:
    """The files in an answer, and whether the last one was cut short."""
    named: dict[str, str] = {}
    loose: dict[str, str] = {}
    cut = False
    end = 0
    for m in FENCE.finditer(answer):
        info, text = m[3].strip(), m[4]
        cut = not m[0].rstrip(" \t\n").endswith(m[2]) or m[0].count(m[2]) < 2
        lang = re.split(r"[\s:{=]", info, maxsplit=1)[0].lower()
        n = re.search(rf"(?:file(?:name)?|title|name|path)\s*[=:]\s*[\"']({SPACED})[\"']", info) or \
            re.search(rf"(?:file(?:name)?|title|name|path)\s*[=:]\s*({NAME})", info) or re.search(rf"(?:^|[\s:])({NAME})\s*$", info)
        if not n:                                             # "**main.py**" or "`main.py`:" on the line before
            before = answer[end:m.start()].rstrip().rsplit("\n", 1)[-1]
            n = re.fullmatch(rf"[\s#*\-\d.]*(?:File:?\s*)?[*`\"]*({NAME})[*`\"]*:?[*\s]*", before)
        if not n:                                             # "# main.py" as the first line
            n = re.match(rf"\s*(?:#|//|<!--|/\*)\s*(?:file(?:name)?:\s*)?({NAME})\s*(?:-->|\*/)?\s*\n", text)
        end = m.end()
        name = safe(n[1]) if n else None
        if name:
            named[name] = text
        elif lang in USUAL and len(text) > len(loose.get(USUAL[lang], "")):
            loose[USUAL[lang]] = text                         # of several without a name, the longest is the thing itself
    return [File(n, t) for n, t in {**{k: v for k, v in loose.items() if k not in named and not
                                        any(Path(x).suffix == Path(k).suffix for x in named)}, **named}.items()], cut


def main_file(names: list[str]) -> str | None:
    """What to run or show first."""
    for usual in ("main.py", "index.html"):
        if usual in names:
            return usual
    for end in (".py", ".html", ".htm", ".svg", ".md"):
        got = [n for n in names if n.lower().endswith(end)]
        if got:
            return got[0]
    return names[0] if names else None


# ---------------------------------------------------------------- the folder
def new_folder(parent: str | Path, title: str) -> str:
    """A folder of its own for a chat, named after it."""
    name = re.sub(r"\s+", " ", re.sub(r"[^\w \-]", "", title)).strip()[:48].strip() or "New"
    for n in range(1, 1000):
        p = Path(parent) / (name if n == 1 else f"{name} {n}")
        try:
            p.mkdir(parents=True)
            return str(p)
        except FileExistsError:
            continue
    raise OSError("There are too many folders with this name.")


def ordinary(folder: str, name: str) -> str | None:
    """The path of a real file in the folder. Code can leave links behind: nothing follows them."""
    p = os.path.join(folder, name)
    if os.path.realpath(p) != os.path.join(os.path.realpath(folder), os.path.normpath(name)):
        return None
    try:
        return p if stat.S_ISREG(os.lstat(p).st_mode) else None
    except OSError:
        return None


def write(folder: str, made: list[File]) -> None:
    top = os.path.realpath(folder)
    os.makedirs(top, exist_ok=True)
    for f in made:
        p = os.path.join(top, f.name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.realpath(os.path.dirname(p)) != os.path.normpath(os.path.dirname(p)):
            raise OSError(f"{f.name} would land outside this folder.")
        if os.path.lexists(p) and not stat.S_ISREG(os.lstat(p).st_mode):
            raise OSError(f"There is something else called {f.name} in this folder.")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(f.text)


def listing(folder: str) -> dict[str, tuple[int, int]]:
    out = {}
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith(".")]
        for n in names:
            p = os.path.join(base, n)
            try:
                s = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISREG(s.st_mode):
                out[os.path.relpath(p, folder)] = (s.st_mtime_ns, s.st_size)
            if len(out) >= 5000:
                return out
    return out


def whole_page(folder: str, name: str) -> str:
    """A page with its own styles, scripts and pictures put inside it, so the closed preview needs no files."""
    p = ordinary(folder, name)
    if not p:
        raise OSError(f"{name} isn't there.")
    html = Path(p).read_text(encoding="utf-8", errors="replace")
    here = os.path.dirname(name)

    def text(ref: str) -> str | None:
        q = None if re.match(r"[a-z]+:|//|#", ref, re.I) else ordinary(folder, os.path.normpath(os.path.join(here, ref.split("?")[0])))
        return q if q and os.path.getsize(q) < 1_000_000 else None

    def css(m):
        ref = re.search(r"""href\s*=\s*["']?([^"'\s>]+)""", m[0], re.I)
        q = text(ref[1]) if ref and re.search(r"stylesheet", m[0], re.I) else None
        return f"<style>\n{Path(q).read_text(errors='replace')}\n</style>" if q else m[0]

    def js(m):
        q = text(m[2])
        code = Path(q).read_text(errors="replace").replace("</script", "<\\/script") if q else ""
        # a script in the page's head ran after the page when it was a file with "defer": keep that
        late = " type=\"module\"" if re.search(r"\bdefer\b|type\s*=\s*[\"']?module", m[0], re.I) else ""
        return f"<script{late}>\n{code}\n</script>" if q else m[0]

    def pic(m):
        q = text(m[2])
        kind = mimetypes.guess_type(q)[0] if q else None
        return f"{m[1]}data:{kind};base64,{base64.b64encode(Path(q).read_bytes()).decode()}{m[3]}" if kind else m[0]
    html = re.sub(r"<link\b[^>]*>", css, html, flags=re.I)
    html = re.sub(r"""(<script\b[^>]*\bsrc\s*=\s*["']?)([^"'\s>]+)["']?[^>]*>\s*</script>""", js, html, flags=re.I)
    return re.sub(r"""(<(?:img|source)\b[^>]*\bsrc\s*=\s*["'])([^"']+)(["'])""", pic, html, flags=re.I)


# ---------------------------------------------------------------- the box
@dataclass
class Result:
    code: int = 0
    output: str = ""
    why: str = ""                # "" | time | stopped | disk | missing
    seconds: float = 0
    made: list[str] = field(default_factory=list)      # files that are new or changed

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.why

    @property
    def wanted_network(self) -> bool:
        return not self.ok and bool(NET.search(self.output))

    def words(self) -> str:
        """For the card and for the model."""
        head = {"time": f"It was still running after {SECONDS} seconds, so it was ended.", "stopped": "You stopped it.",
                "disk": "It was filling the disk, so it was ended.", "missing": self.output}.get(self.why, "")
        if not head and self.code:
            head = ("It was ended. It probably needed too much memory." if self.code in (-9, 137, -15, 143) else f"It ended with an error (code {self.code}).")
        body = "" if self.why == "missing" else self.output.strip()
        return "\n".join(x for x in (head, body or ("" if head else "It printed nothing."),
                                     "Made: " + ", ".join(self.made[:20]) if self.made else "") if x)


def available() -> bool:
    return shutil.which("bwrap") is not None and os.path.exists(PYTHON)


def box(folder: str, command: list[str], network: bool = False, read: str | None = None, skill: str | None = None) -> list[str]:
    """The command line that runs `command` in the box. `read`: a folder it may look at, as /project."""
    b = ["bwrap", "--unshare-user", "--unshare-all", "--disable-userns", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL"]
    if network:
        b.append("--share-net")
    b += ["--ro-bind", "/usr", "/usr"]
    for d in ("bin", "sbin", "lib", "lib64"):
        b += ["--symlink", f"usr/{d}", f"/{d}"]
    look = ["/etc/fonts", "/etc/ld.so.cache", "/etc/alternatives", "/etc/localtime", "/var/cache/fontconfig", os.path.dirname(os.path.dirname(PYTHON))]
    if network:
        look += ["/etc/ssl/certs", "/etc/hosts", "/etc/nsswitch.conf"]
        b += ["--ro-bind-try", os.path.realpath("/etc/resolv.conf"), "/etc/resolv.conf"]
    for d in look:
        b += ["--ro-bind-try", d, d]
    b += ["--proc", "/proc", "--dev", "/dev", "--size", str(256 * 1024 * 1024), "--tmpfs", "/tmp", "--bind", os.path.realpath(folder), "/work"]
    for f in glob.glob(f"{FONTS}/fontlist*.json"):
        b += ["--ro-bind", f, f"/tmp/{os.path.basename(f)}"]
    if read:
        b += ["--ro-bind", os.path.realpath(read), "/project"]
    if skill:
        b += ["--ro-bind", os.path.realpath(skill), "/skill"]
    b += ["--remount-ro", "/"]                                # the box's own empty top folder
    for k, v in {"PATH": "/usr/bin", "HOME": "/tmp", "LANG": "C.UTF-8", "MPLBACKEND": "Agg", "MPLCONFIGDIR": "/tmp", "PYTHONUNBUFFERED": "1",
                 "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "2"}.items():
        b += ["--setenv", k, v]
    limits = ["prlimit", f"--as={2 * MEMORY * 1024 * 1024}", f"--fsize={200 * 1024 * 1024}", "--nproc=128", "--nofile=512", "--core=0", "--"]
    return b + ["--chdir", "/work", "--", *limits, *command]


def scope() -> list[str]:
    """A cage from systemd for memory and processes, where the user's session has one."""
    if os.path.exists(os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/nowhere"), "systemd/private")) and shutil.which("systemd-run"):
        return ["systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", f"MemoryMax={MEMORY}M", "-p", "MemorySwapMax=0",
                "-p", "TasksMax=128", "--"]
    return []


def run(folder: str, name: str, stop: threading.Event | None = None, network: bool = False, read: str | None = None,
        seconds: float = SECONDS, skill: str | None = None, args: list[str] = ()) -> Result:
    """Run a Python file from the folder in the box, and wait for it. With `skill`, the file is one of that skill's."""
    if not available():
        return Result(1, "The part of FutureOS New Dawn that runs code safely isn't installed, so nothing was run.", "missing")
    if not ordinary(skill or folder, name):
        return Result(1, f"{name} isn't in the folder.", "missing")
    stop, was, began = stop or threading.Event(), listing(folder), time.monotonic()
    free = shutil.disk_usage(folder).free
    p = subprocess.Popen([*scope(), *box(folder, [PYTHON, f"/skill/{name}" if skill else name, *args], network, read, skill)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, start_new_session=True)
    kept, size = [], 0

    def listen() -> None:                                     # always drained, or the program would wait for ever
        nonlocal size
        while chunk := p.stdout.read1(65536):
            size += len(chunk)
            kept.append(chunk)
            while len(kept) > 2 and sum(map(len, kept)) > KEEP * 6:
                kept.pop(1)                                   # the beginning and the end say the most
    t = threading.Thread(target=listen, daemon=True)
    t.start()
    r = Result()
    while p.poll() is None:
        time.sleep(0.05)
        r.why = ("stopped" if stop.is_set() else "time" if time.monotonic() - began > seconds else
                 "disk" if free - shutil.disk_usage(folder).free > 1024 ** 3 else "")
        if r.why:
            try:
                os.killpg(p.pid, signal.SIGKILL)              # the box dies with bwrap, and everything in it
            except ProcessLookupError:
                pass
            break
    r.code = p.wait()
    t.join(3)
    text = b"".join(kept).decode("utf-8", "replace").replace("\x00", "")
    r.output = text if len(text) <= KEEP else text[:KEEP // 4] + "\n…\n" + text[-KEEP * 3 // 4:]
    r.seconds = time.monotonic() - began
    if r.code and text.startswith("bwrap: "):                 # the box itself couldn't be made: the code never ran
        return Result(1, "This PC didn't allow the closed box that code runs in, so nothing was run.\n" + text.strip(), "missing", r.seconds)
    r.made = sorted(n for n, i in listing(folder).items() if was.get(n) != i)
    return r


def fix(name: str, words: str) -> str:
    """What the model is told when its code didn't work."""
    words = words if len(words) <= TOLD else words[:300] + "\n…\n" + words[-(TOLD - 300):]
    return f"I ran {name} and it didn't work:\n\n```text\n{words}\n```\n\nFind the cause, then give the whole corrected file again."
