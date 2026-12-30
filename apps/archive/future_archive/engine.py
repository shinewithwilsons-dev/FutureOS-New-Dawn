# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Runs future-archive-engine, the fast part of Future Archive (written in Rust).

It talks in lines of JSON. The password goes in through its standard input, never on its command line, where
other programs could read it. When it is missing or can't do something, core.py does the work itself.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

NAME = "future-archive-engine"


def find() -> str | None:
    """The engine's place, or None. FUTURE_ARCHIVE_ENGINE overrides it; "off" means the old Python way."""
    chosen = os.environ.get("FUTURE_ARCHIVE_ENGINE")
    if chosen:
        return chosen if chosen != "off" and os.access(chosen, os.X_OK) else None
    for d in (Path(__file__).resolve().parent.parent / "bin", Path("/usr/lib/future-archive"), Path("/usr/bin")):
        if os.access(d / NAME, os.X_OK):
            return str(d / NAME)
    return None


class Failed(Exception):
    """The engine said no. `kind` is one word: password, unsafe, bomb, full, cancelled, damaged, unsupported..."""
    def __init__(self, kind: str, msg: str):
        super().__init__(msg)
        self.kind = kind


def run(exe: str, args, password: str | None = None, progress=None, cancel: threading.Event | None = None) -> dict:
    """Runs one job and returns its last answer. `progress(done, total, name)` is called while it works."""
    cmd = [exe, args[0], *(["--password"] if password else []), *map(os.fspath, args[1:])]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE if password else subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    over = threading.Event()

    def watch():                                    # stops the engine when asked; it cleans up after itself
        while not over.wait(0.1):
            if cancel.is_set():
                p.terminate()
                return
    if cancel is not None:
        threading.Thread(target=watch, daemon=True).start()
    answer = None
    try:
        if password:
            try:
                p.stdin.write(password.encode())
                p.stdin.close()
            except BrokenPipeError:
                pass
        for line in p.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d["t"] == "progress":
                if progress:
                    progress(d["done"], d["total"], d["name"])
            else:
                answer = d
    except BaseException:
        p.terminate()
        raise
    finally:
        over.set()
        p.stdout.close()
        said = p.stderr.read().decode(errors="replace").strip()
        p.stderr.close()
        p.wait()
    if answer is None:
        raise Failed("crashed", said or f"the engine stopped with code {p.returncode}")
    if answer["t"] == "error":
        raise Failed(answer["kind"], answer["msg"])
    return answer
