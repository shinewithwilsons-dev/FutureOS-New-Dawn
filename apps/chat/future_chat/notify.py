# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Desktop notifications, with an Open button."""
from __future__ import annotations

import shutil
import subprocess
import threading


def send(title: str, words: str = "", opened=None) -> None:
    exe = shutil.which("notify-send")
    if not exe:
        return
    cmd = [exe, "--app-name=Ultron Chat", "--icon=future-chat", *(["--action=default=Open", "--wait"] if opened else []), "--", title, words[:200]]

    def go() -> None:
        try:
            p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=3600)
            if opened and p.stdout.strip() == "default":
                opened()
        except (OSError, subprocess.SubprocessError, RuntimeError):
            pass
    threading.Thread(target=go, daemon=True).start()
