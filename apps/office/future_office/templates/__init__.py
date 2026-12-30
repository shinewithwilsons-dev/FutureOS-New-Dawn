# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The templates that come with Future Office. All layouts, words and pictures are our own.

Each app's templates are functions marked @template(...) in a module here. A function gets the path to write to.
"""
from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..i18n import tr

MODULES = {"write": "write", "sheets": "sheets", "slides": "slides", "data": "data", "draw": "draw", "notes": "notes", "mail": "mail", "calendar": "calendar"}
EXT = {"write": ".mydoc", "sheets": ".mysheet", "slides": ".myslides", "data": ".mydata", "draw": ".mydraw", "notes": ".mynotes", "mail": ".txt", "calendar": ".ics"}
_all: dict[str, list["Template"]] = {}


@dataclass
class Template:
    kind: str
    id: str
    title: str
    group: str
    words: str
    make: Callable
    mine: Path | None = None

    @property
    def name(self) -> str: return self.title if self.mine else tr(self.title)
    @property
    def category(self) -> str: return tr(self.group)

    def fits(self, search: str) -> bool:
        hay = f"{self.name} {self.title} {self.category} {self.words}".lower()
        return all(w in hay for w in search.lower().split())


def template(kind: str, id: str, title: str, group: str, words: str = ""):
    def mark(f):
        _all.setdefault(kind, []).append(Template(kind, id, title, group, words, f))
        return f
    return mark


def folder(kind: str) -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "future-office" / "templates" / kind


def mine(kind: str) -> list[Template]:
    out = []
    try:
        files = sorted(folder(kind).glob("*" + EXT[kind]), key=lambda p: p.name.lower())
    except OSError:
        files = []
    for p in files:
        out.append(Template(kind, "mine:" + p.name, p.stem, "My templates", "", lambda to, p=p: Path(to).write_bytes(p.read_bytes()), p))
    return out


def builtin(kind: str) -> list[Template]:
    importlib.import_module(f"{__name__}.{MODULES[kind]}")
    return _all[kind]


def templates(kind: str) -> list[Template]:
    return mine(kind) + builtin(kind)
