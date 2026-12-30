# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The command screen's one setting: open it at login."""
from __future__ import annotations

import json

from .aiconfig import config_file


def _file():
    return config_file().parent / "command-screen.json"


def at_login() -> bool:
    try:
        return json.loads(_file().read_text()).get("at_login") is True
    except (OSError, ValueError, AttributeError):
        return False


def set_at_login(on: bool) -> None:
    p = _file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at_login": bool(on)}))
