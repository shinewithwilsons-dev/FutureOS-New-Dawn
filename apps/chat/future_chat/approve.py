# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""What Ultron may do without asking: next to nothing.

Looking inside the working folder is allowed. Everything else shows a card first, and the engine waits for the
answer. "Always for this chat" is kept here, in memory, and never passed to Goose, which would remember it for good.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from future_lang import tr

ONCE, ALWAYS, NO = "once", "always", "no"
LOOK = {"tree", "read_image"}
CHANGE = {"write", "edit"}
RUN = {"shell"}
# Files that decide what runs at login, who may log in, or hold secrets
TOUCHY = (".ssh", ".gnupg", ".config/autostart", ".config/systemd", ".config/plasma-workspace", ".local/share/keyrings",
          ".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".profile", ".zshrc", ".xprofile", ".pam_environment",
          ".config/environment.d", ".config/goose", ".config/future-os", ".local/share/future-os", ".local/bin",
          ".local/share/applications")
RISKY = re.compile(r"""(^|[\s;&|(`'"/])(sudo|pkexec|su|doas|rm|rmdir|shred|unlink|dd|mkfs\S*|wipefs|parted|fdisk|chmod|chown|
    kill|pkill|killall|reboot|poweroff|shutdown|systemctl|passwd|crontab|at|eval|exec|source|truncate|btrfs|snapper)($|[\s;&|)`'"])""",
                   re.X)
SHELLY = re.compile(r"[;&|<>`$(){}\n\\]")


@dataclass
class Request:
    """One thing Ultron wants to do. The engine's thread waits on it; the window answers it."""
    id: str
    tool: str
    args: dict
    kind: str = "other"          # look | change | run | other
    title: str = ""
    detail: str = ""
    path: str = ""               # the file it would change
    warning: str = ""
    may_always: bool = False
    answer: str | None = None
    _done: threading.Event = field(default_factory=threading.Event, repr=False)

    def reply(self, answer: str) -> None:
        if self.answer is None:
            self.answer = answer
            self._done.set()

    def wait(self, stopped: threading.Event) -> str:
        while not self._done.wait(0.1):
            if stopped.is_set():
                self.reply(NO)
        return self.answer or NO


def real(path: str, folder: str) -> str:
    """Where a path really leads, through .. and links."""
    p = os.path.expanduser(str(path))
    return os.path.realpath(p if os.path.isabs(p) else os.path.join(folder, p))


def short(path: str) -> str:
    """~ for the home folder, as the user knows it."""
    home = os.path.realpath(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def inside(path: str, folder: str) -> bool:
    f = os.path.realpath(folder)
    return path == f or path.startswith(f.rstrip("/") + "/")


def touchy(path: str) -> bool:
    home = os.path.realpath(Path.home())
    return any(path == f"{home}/{t}" or path.startswith(f"{home}/{t}/") for t in TOUCHY)


class Rules:
    """The answers given so far in one chat."""

    def __init__(self, folder: str) -> None:
        self.folder = os.path.realpath(folder)
        self._always: set[tuple[str, str]] = set()

    def describe(self, ident: str, tool: str, args: dict) -> Request:
        r = Request(ident, tool, args if isinstance(args, dict) else {})
        if tool in LOOK:
            r.kind = "look"
            r.path = real(r.args.get("path") or r.args.get("source") or ".", self.folder)
            r.title, r.detail = "Look at " + short(r.path), ""
            if not inside(r.path, self.folder) or touchy(r.path):
                r.warning = "This is outside the folder Ultron is working in."
        elif tool in CHANGE:
            r.kind = "change"
            r.path = real(r.args.get("path") or "", self.folder)
            new = not os.path.lexists(r.path)
            r.title = ("Make a new file: " if new else "Change " if tool == "edit" else "Replace the whole of ") + short(r.path)
            r.detail = (f"- {r.args.get('before', '')}\n+ {r.args.get('after', '')}" if tool == "edit"
                        else str(r.args.get("content", "")))
            r.may_always = inside(r.path, self.folder) and not touchy(r.path) and bool(r.args.get("path"))
            if touchy(r.path):
                r.warning = "This file affects your login, your keys or your settings. Only allow it if you asked for it."
            elif not inside(r.path, self.folder):
                r.warning = "This is outside the folder Ultron is working in."
        elif tool in RUN:
            r.kind = "run"
            r.detail = str(r.args.get("command", ""))
            r.title = "Run a command"
            risky = RISKY.search(r.detail)
            r.may_always = bool(r.detail) and not risky and not SHELLY.search(r.detail)
            r.warning = ("This command can delete things, change the system or stop programs." if risky else
                         "A command can change anything you can change. Undo only covers files in the working folder.")
        else:
            r.title = tr("Use “{tool}”", tool=tool)
            r.detail = "\n".join(f"{k}: {v}" for k, v in r.args.items())
        return r

    @staticmethod
    def _key(r: Request) -> tuple[str, str]:
        return ("change", "") if r.kind == "change" else (r.kind, r.detail)       # commands: only that very command

    def allowed(self, r: Request) -> bool:
        """May it go ahead without a card?"""
        if r.kind == "look":
            return not r.warning
        return r.may_always and self._key(r) in self._always

    def remember(self, r: Request) -> None:
        if r.may_always:
            self._always.add(self._key(r))
