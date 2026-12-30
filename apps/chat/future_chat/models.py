# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Which AIs this PC can use, and which engine each one needs."""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from future_orb import aiconfig

from . import context, engine
from future_lang import tr


@dataclass
class Choice:
    key: str                     # the model's name, or "online"
    label: str
    online: bool = False
    acts: bool = False           # may change files and run commands, after asking
    room: int = 2048


def installed(url: str = engine.OLLAMA) -> list[str]:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "/api/tags", timeout=2) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except (OSError, ValueError, KeyError):
        return []


def needs(model: str) -> float:
    """Memory in GB a PC should have before this model is offered."""
    return {aiconfig.SMALL: 0, aiconfig.BIG: aiconfig.MIN_GB, aiconfig.STRONG_4B: 7.5, aiconfig.STRONG_8B: 11.5}.get(model, 11.5)


def name(model: str) -> str:
    m = re.match(r"([a-z]+)([\d.]*):?(.*)", model)
    return f"{m[1].capitalize()}{m[2]} {m[3].upper()}".strip() if m else model


def weak_at_code(model: str) -> bool:
    """The small offline models write simple pages and scripts, and often get them wrong."""
    m = re.search(r":(\d+(?:\.\d+)?)b", model)
    return bool(m) and float(m[1]) < 4


def better_for_code(gb: float) -> str:
    return ("For better code, get the stronger offline AI in Control Centre > Overview > Assistant, or use an online AI."
            if gb >= needs(aiconfig.STRONG_4B) else "For better code this PC would need an online AI: the stronger offline ones need 8 GB of memory.")


def limits(c: Choice | None, gb: float) -> str:
    """What to say, for as long as it is so, where a small offline model is used for code or connectors."""
    if not c or c.online or not weak_at_code(c.key):
        return ""
    return (tr("Small offline AIs like {c_label} can chat, make simple pages and do simple connector jobs, but often get code changes wrong. ", c_label=c.label) +
            ("Bigger ones do better: get Qwen3 4B (8 GB of memory) or 8B (12 GB) in Control Centre, or use an online AI." if gb >= needs(aiconfig.STRONG_4B) else
             "This PC has too little memory for a bigger one, so use an online AI for that."))


def online() -> Choice | None:
    """The AI the user set up in Goose themselves, if any. Only its name is read, never a key."""
    if aiconfig.managed_goose():
        return None
    try:
        text = Path(aiconfig.goose_config_file()).read_text()
    except OSError:
        return None
    get = lambda k: (re.search(rf"^{k}:\s*[\"']?([^\"'\n#]+)", text, re.M) or [None, ""])[1].strip()
    provider, model = get("GOOSE_PROVIDER"), get("GOOSE_MODEL")
    if not provider:
        return None
    here = provider == "ollama"
    return Choice("online", tr("{x} (your Goose settings)", x=model or provider), online=not here, acts=True, room=128000 if not here else 8192)


def choices(gb: float | None = None, have: list[str] | None = None) -> list[Choice]:
    """Best first. Empty when there is no AI to use."""
    gb = aiconfig.memory_gb() if gb is None else gb
    have = installed() if have is None else have
    out = [o] if (o := online()) else []
    mine = [m for m in have if gb >= needs(m)]
    default = aiconfig.current(have)
    if aiconfig.mode() == "off":
        mine = []
    for m in sorted(mine, key=lambda m: (m != default, m)):
        out.append(Choice(m, name(m), acts=aiconfig.unlocked(m, gb), room=context.limit(gb, m == aiconfig.SMALL)))
    return out


def open_engine(c: Choice, folder: str, acts: bool, undo=None):
    if c.online or c.key == "online":
        return engine.Goose("", folder, c.room, own=False, undo=undo, only_talk=not acts)
    if c.acts and acts:
        return engine.Goose(c.key, folder, c.room, undo=undo)
    return engine.Direct(c.key)
