# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The MCP servers the user has added: what is kept about each, and which are running.

The list is an ordinary file. Everything that could be a key (environment values, headers, tokens) is in the wallet.
"""
from __future__ import annotations

import json
import re
import shlex
import threading
from pathlib import Path

from . import mcp, signin
from .store import data_dir
from .vault import Vault

SECRET = re.compile(r"key|token|secret|passw|auth|credential|bearer", re.I)
LONG = re.compile(r"(?=.*\d)(?=.*[A-Za-z])[\w\-.~+/=]{24,}$")
HOLE = "PUT-YOUR-OWN-HERE"


def _hidden(args: list[str]) -> tuple[list[str], dict[str, str]]:
    """Command options that look like keys are swapped for {1}, {2}… and kept in the wallet."""
    out, kept = [], {}

    def hide(v: str) -> str:
        kept[str(len(kept) + 1)] = v
        return "{%d}" % len(kept)
    for i, a in enumerate(args):
        flag, eq, value = a.partition("=")
        if eq and flag.startswith("-") and (SECRET.search(flag) or LONG.match(value)):
            out.append(f"{flag}={hide(value)}")
        elif not a.startswith("-") and ((i and args[i - 1].startswith("-") and "=" not in args[i - 1] and SECRET.search(args[i - 1])) or
                                        (LONG.match(a) and "/" not in a)):
            out.append(hide(a))
        else:
            out.append(a)
    return out, kept


def _filled(args: list[str], kept: dict[str, str]) -> list[str]:
    return [re.sub(r"\{(\d+)\}", lambda m: kept.get(m[1], m[0]), a) for a in args]


def read_config(text: str) -> list[dict]:
    """The servers in a pasted "mcpServers" file, in the shape used here. Raises ValueError with words for the user."""
    try:
        d = json.loads(text)
    except ValueError as e:
        raise ValueError(f"This isn't a complete JSON file (line {getattr(e, 'lineno', '?')}).") from e
    if isinstance(d, dict):
        d = d.get("mcpServers") or d.get("servers") or ({"server": d} if "command" in d or "url" in d else d)
    if not isinstance(d, dict) or not d or not all(isinstance(v, dict) and ("command" in v or "url" in v) for v in d.values()):
        raise ValueError("There are no MCP servers in this. It should have a part called “mcpServers”.")
    out = []
    for name, v in d.items():
        words = lambda x: {str(k): str(y) for k, y in x.items()} if isinstance(x, dict) else {}
        if "command" in v:
            args = v.get("args") or []
            if not isinstance(args, list):
                raise ValueError(f"“{name}”: args has to be a list.")
            out.append({"name": str(name)[:60], "kind": "program", "command": str(v["command"]), "args": [str(a) for a in args],
                        "env": words(v.get("env"))})
        else:
            kind = "sse" if str(v.get("type") or v.get("transport") or "").lower() == "sse" else "web"
            out.append({"name": str(name)[:60], "kind": kind, "url": str(v["url"]), "headers": words(v.get("headers"))})
    return out


class Connectors:
    def __init__(self, path: Path | None = None, vault: Vault | None = None) -> None:
        self.path = path or data_dir() / "connectors.json"
        self.vault = vault or Vault()
        self.live: dict[str, mcp.Client] = {}
        self.wrong: dict[str, str] = {}                       # why one isn't running
        self._lock = threading.RLock()
        try:
            self.all: list[dict] = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.all = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.all, indent=1))
        tmp.chmod(0o600)
        tmp.replace(self.path)

    def get(self, ident: str) -> dict | None:
        return next((c for c in self.all if c["id"] == ident), None)

    def _ident(self, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24] or "server"
        n, ident = 1, base
        while self.get(ident):
            n += 1
            ident = f"{base}_{n}"
        return ident

    def put(self, c: dict, ident: str | None = None, on: bool = False) -> str:
        """Add one, or change it. Keys go to the wallet first: if that fails, nothing is kept (NoVault)."""
        if c["kind"] != "program":
            mcp.check_url(c["url"])
        old = self.get(ident) if ident else None
        ident = ident or self._ident(c["name"])
        keep = {"id": ident, "name": c["name"].strip() or ident, "kind": c["kind"], "on": old["on"] if old else on, "always": (old or {}).get("always", []),
                "off": (old or {}).get("off", []), "tools": (old or {}).get("tools", [])}
        secret: dict = {}
        if c["kind"] == "program":
            keep["command"], (keep["args"], kept) = c["command"], _hidden(c.get("args") or [])
            secret = {"env": c.get("env") or {}, "args": kept}
            keep["names"] = sorted(secret["env"])
        else:
            url, q, query = c["url"].partition("?")
            hide = q and (SECRET.search(query) or any(LONG.match(x.partition("=")[2]) for x in query.split("&")))
            keep["url"] = url + "?{1}" if hide else c["url"]
            secret = {"headers": c.get("headers") or {}, "args": {"1": query} if hide else {}}
            keep["names"] = sorted(secret["headers"])
        had = self.vault.get(f"mcp/{ident}") if old else {}
        if any(secret.values()) or had:
            if had.get("signin") and old.get("url") == keep.get("url"):
                secret["signin"] = had["signin"]
            self.vault.set(f"mcp/{ident}", secret)
        with self._lock:
            self.stop(ident)
            self.all = [keep if x["id"] == ident else x for x in self.all] if old else self.all + [keep]
            self._save()
        return ident

    def set(self, ident: str, **values) -> None:
        self.get(ident).update(values)
        self._save()
        if values.get("on") is False:
            self.stop(ident)

    def remove(self, ident: str) -> None:
        self.stop(ident)
        try:
            self.vault.forget(f"mcp/{ident}")
        finally:
            self.all = [c for c in self.all if c["id"] != ident]
            self._save()

    def full(self, ident: str) -> dict:
        """With its keys, for the edit window and for starting it."""
        c = dict(self.get(ident))
        needs = c.get("names") or "{1}" in json.dumps([c.get("args"), c.get("url")]) or c.get("signed_in")
        s = self.vault.get(f"mcp/{ident}") if needs else {}
        if c["kind"] == "program":
            return {**c, "args": _filled(c["args"], s.get("args", {})), "env": s.get("env", {})}
        return {**c, "url": _filled([c["url"]], s.get("args", {}))[0], "headers": s.get("headers", {}), "signin": s.get("signin")}

    def export(self) -> str:
        """The common "mcpServers" form. Keys are left out, because this is an ordinary file."""
        out = {}
        for c in self.all:
            name = c["name"] if c["name"] not in out else c["id"]
            if c["kind"] == "program":
                out[name] = {"command": c["command"], "args": [re.sub(r"\{\d+\}", HOLE, a) for a in c["args"]]}
                if c["names"]:
                    out[name]["env"] = dict.fromkeys(c["names"], HOLE)
            else:
                out[name] = {"type": "sse" if c["kind"] == "sse" else "http", "url": c["url"].replace("{1}", HOLE)}
                if c["names"]:
                    out[name]["headers"] = dict.fromkeys(c["names"], HOLE)
        return json.dumps({"mcpServers": out}, indent=2, ensure_ascii=False)

    # ---- running
    def start(self, ident: str, limit: float = 30) -> mcp.Client:
        """Connect, or give the one that is connected. Slow: never from the window's thread. Raises McpError or NoVault."""
        with self._lock:
            c = self.live.get(ident)
            if c and not c.gone:
                return c
            f = self.full(ident)
            try:
                if f["kind"] == "program":
                    c = mcp.connect(lambda _old: mcp.Stdio([f["command"], *f["args"]], f["env"]), limit)
                else:
                    head = dict(f["headers"])
                    if f.get("signin"):
                        new = signin.fresh(f["signin"])
                        if new != f["signin"]:
                            self._signed(ident, new)
                        head["Authorization"] = "Bearer " + new["access_token"]
                    c = mcp.connect(lambda old: mcp.Http(f["url"], head, old or f["kind"] == "sse"), limit)
            except mcp.McpError as e:
                self.wrong[ident] = str(e)
                raise
            self.live[ident] = c
            self.wrong.pop(ident, None)
            self.set(ident, tools=[{k: t.get(k) for k in ("name", "title", "description", "inputSchema", "annotations")} for t in c.tools])
            return c

    def _signed(self, ident: str, keys: dict) -> None:
        name = f"mcp/{ident}"
        self.vault.set(name, {**self.vault.get(name), "signin": keys})
        self.get(ident)["signed_in"] = True

    def sign_in(self, ident: str, show, stop: threading.Event, about: str = "") -> None:
        self._signed(ident, signin.sign_in(self.full(ident)["url"], about, show, stop))
        self.stop(ident)
        self._save()

    def stop(self, ident: str) -> None:
        c = self.live.pop(ident, None)
        if c:
            c.close()

    def close(self) -> None:
        for ident in list(self.live):
            self.stop(ident)


def command_line(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError as e:
        raise ValueError("There is an open quotation mark in the command.") from e
