# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Commands of a code session, in a closed box: they see the code folder and the system's programs, and nothing else of the user's.

No internet unless this session has it. The folder's .git can be read but not written, so a command can't leave
something behind that git would later run outside the box.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import create, repo

SECONDS = 600
KEEP = 60_000                                    # characters of what a command says
TOOLS = (".cargo/bin", ".rustup", ".nvm", ".local/share/pnpm", ".deno/bin", ".bun/bin", "go/bin", ".local/bin", ".local/share/uv/python")       # to look at only


@dataclass
class Ran:
    command: str
    code: int = 0
    output: str = ""
    why: str = ""                                # "" | stopped | time | disk | missing | shield
    seconds: float = 0
    network: bool = False
    by: str = "Ultron"                           # or "You"
    threats: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.why

    def words(self) -> str:
        end = {"stopped": "It was stopped.", "time": f"It was stopped after {SECONDS // 60} minutes.", "disk": "It was stopped: it was filling the disk.",
               "missing": "It wasn't run.", "shield": "Future Shield found a threat in what it downloaded: " + "; ".join(self.threats)}.get(self.why, f"Exit code {self.code}.")
        return (self.output.strip() + "\n\n" if self.output.strip() else "") + end


def _git_dir(folder: str) -> list[str]:
    """Where this folder's git keeps its things. A session's copy keeps them in the main folder."""
    p = os.path.join(folder, ".git")
    if os.path.isdir(p):
        return [os.path.realpath(p)]
    if os.path.isfile(p):
        try:
            return [p, os.path.realpath(os.path.join(folder, repo.git(folder, "rev-parse", "--git-common-dir").strip()))]
        except repo.GitError:
            return [p]
    return []


def box(folder: str, command: str, network: bool = False) -> list[str]:
    folder, home = os.path.realpath(folder), os.path.realpath(Path.home())
    own = repo.home_of(folder) / "home"                       # what tools keep between commands: npm's and pip's downloads
    own.mkdir(exist_ok=True, mode=0o700)
    b = ["bwrap", "--unshare-user", "--unshare-all", "--disable-userns", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL"]
    if network:
        b.append("--share-net")
    b += ["--ro-bind", "/usr", "/usr"]
    for d in ("bin", "sbin", "lib", "lib64"):
        b += ["--symlink", f"usr/{d}", f"/{d}"]
    for d in ("/etc/fonts", "/etc/ld.so.cache", "/etc/alternatives", "/etc/localtime", "/etc/ssl", "/etc/ca-certificates", "/etc/passwd", "/etc/group", "/etc/java-21-openjdk",
              os.path.dirname(os.path.dirname(create.PYTHON))) + (("/etc/hosts", "/etc/nsswitch.conf") if network else ()):
        b += ["--ro-bind-try", d, d]
    if network:
        b += ["--ro-bind-try", os.path.realpath("/etc/resolv.conf"), "/etc/resolv.conf"]
    b += ["--proc", "/proc", "--dev", "/dev", "--size", str(1024 ** 3), "--tmpfs", "/tmp", "--bind", str(own), "/box-home"]
    path = []
    for t in TOOLS:
        if os.path.isdir(os.path.join(home, t)):
            b += ["--ro-bind", os.path.join(home, t), f"/tools/{t}"]
            path += [f"/tools/{t}"] if t.endswith("bin") or t.endswith("pnpm") else []
    nvm = sorted(Path(home, ".nvm/versions/node").glob("*/bin")) if os.path.isdir(os.path.join(home, ".nvm")) else []
    path += [f"/tools/.nvm/versions/node/{nvm[-1].parent.name}/bin"] if nvm else []
    b += ["--bind", folder, folder]
    for g in _git_dir(folder):
        b += ["--ro-bind", g, g]
    b += ["--remount-ro", "/"]
    env = {"PATH": ":".join(["/box-home/.local/bin", *path, "/usr/local/bin", "/usr/bin"]), "HOME": "/box-home", "LANG": "C.UTF-8", "TERM": "dumb", "CI": "1",
           "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory",
           "GIT_CONFIG_VALUE_0": "*", "NO_COLOR": "1"}
    if os.path.isdir(os.path.join(home, ".rustup")):
        env.update(RUSTUP_HOME="/tools/.rustup", CARGO_HOME="/box-home/.cargo")
    if not network:
        env.update(CARGO_NET_OFFLINE="true", PIP_NO_INDEX="1", npm_config_offline="true")            # say so at once instead of trying for minutes
    for k, v in env.items():
        b += ["--setenv", k, v]
    return b + ["--chdir", folder, "--", "prlimit", "--fsize=2147483648", "--nproc=1024", "--core=0", "--", "/bin/sh", "-c", command]


def scope() -> list[str]:
    s = create.scope()
    if not s:
        return s
    half = max(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2 // 1024 ** 2, 1024)
    return [f"MemoryMax={half}M" if x.startswith("MemoryMax=") else "TasksMax=1024" if x.startswith("TasksMax=") else x for x in s]


def run(folder: str, command: str, stop: threading.Event | None = None, network: bool = False, heard=lambda text: None, seconds: float = SECONDS, check=None) -> Ran:
    """Run it and wait. `heard` gets the words as they come. `check` looks at what a command with internet brought in; it returns the threats."""
    r = Ran(command, network=network)
    if not create.available():
        r.code, r.why, r.output = 1, "missing", "The part of FutureOS New Dawn that runs commands safely isn't installed."
        return r
    stop, began, last = stop or threading.Event(), time.monotonic(), time.monotonic()
    free, before = shutil.disk_usage(folder).free, _seen(folder) if network and check else {}
    p = subprocess.Popen([*scope(), *box(folder, command, network)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    kept: list[bytes] = []

    def listen() -> None:
        while chunk := p.stdout.read1(65536):
            kept.append(chunk)
            while len(kept) > 2 and sum(map(len, kept)) > KEEP * 6:
                kept.pop(1)
            heard(chunk.decode("utf-8", "replace"))
    t = threading.Thread(target=listen, daemon=True)
    t.start()
    while p.poll() is None:
        time.sleep(0.03)
        now = time.monotonic()
        full = False
        if now - last > 2:
            last, full = now, free - shutil.disk_usage(folder).free > 4 * 1024 ** 3
        r.why = "stopped" if stop.is_set() else "time" if now - began > seconds else "disk" if full else ""
        if r.why:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            break
    r.code = p.wait()
    t.join(3)
    text = b"".join(kept).decode("utf-8", "replace").replace("\x00", "")
    r.output = text if len(text) <= KEEP else text[:KEEP // 4] + "\n…\n" + text[-KEEP * 3 // 4:]
    r.seconds = time.monotonic() - began
    if r.code and text.startswith("bwrap: "):
        r.why, r.output = "missing", "This PC didn't allow the closed box that commands run in.\n" + text.strip()
    elif network and check:
        new = [p for p, i in _seen(folder).items() if before.get(p) != i]
        try:
            r.threats = check(new) if new else []
        except (OSError, subprocess.SubprocessError) as e:
            r.output += f"\n[Future Shield couldn't check the {len(new)} new files: {e}]"
        if r.threats:
            r.why = "shield"
    return r


def _seen(folder: str) -> dict[str, tuple]:
    out = {}
    for top in (folder, str(repo.home_of(folder) / "home")):
        for base, dirs, names in os.walk(top):
            dirs[:] = [d for d in dirs if d != ".git"]
            for n in names:
                p = os.path.join(base, n)
                try:
                    s = os.lstat(p)
                except OSError:
                    continue
                out[p] = (s.st_size, s.st_mtime_ns)
    return out


def shield(paths: list[str]) -> list[str]:
    """Ask Future Shield's scanner about these files. Returns what it found; raises OSError when it can't be asked."""
    exe = shutil.which("clamdscan")
    if not exe:
        raise OSError("Future Shield's scanner isn't here.")
    p = subprocess.run([exe, "--fdpass", "--multiscan", "--no-summary", "--infected", "--file-list=/dev/stdin"], input="\n".join(x for x in paths if "\n" not in x),
                       capture_output=True, text=True, timeout=900)
    if p.returncode == 2 and "FOUND" not in p.stdout:
        raise OSError(p.stderr.strip()[:300] or "Future Shield's scanner didn't answer.")
    return [line.removesuffix(" FOUND") for line in p.stdout.splitlines() if line.endswith(" FOUND")]
