# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Keys and passwords for connectors, kept in the desktop's password store and nowhere else.

That is the Secret Service (GNOME Keyring in FutureOS New Dawn, where KWallet is off). It opens with the user's login; if there
is no store yet, its own window asks the user to choose a password for one. If it stays closed nothing is saved: keys
never go into an ordinary file.
"""
from __future__ import annotations

import json
import subprocess
import threading

PYTHON = "/usr/bin/python3"                       # the system's own Python has the store's library; the app's hasn't
HELPER = r'''
import json, sys
import gi
gi.require_version("Secret", "1")
from gi.repository import Secret
kind = Secret.Schema.new("org.futureos.UltronChat", Secret.SchemaFlags.NONE, {"name": Secret.SchemaAttributeType.STRING})
q = json.load(sys.stdin)
which = {"name": q["name"]}
if q["do"] == "set":
    Secret.password_store_sync(kind, which, Secret.COLLECTION_DEFAULT, "Ultron Chat: " + q["name"], json.dumps(q["values"]), None)
elif q["do"] == "forget":
    Secret.password_clear_sync(kind, which, None)
print(json.dumps({"got": Secret.password_lookup_sync(kind, which, None)}))
'''


class NoVault(Exception):
    def __init__(self) -> None:
        super().__init__("Your password store isn't open. Open it and try again: nothing was saved.")


class Vault:
    """Each entry is a small dict. The store's own window may ask the user to unlock it."""

    def __init__(self) -> None:
        self._have: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _ask(self, do: str, name: str, values: dict | None = None) -> dict:
        try:                                                  # what is saved goes in through a pipe, never on the command line
            r = subprocess.run([PYTHON, "-I", "-c", HELPER], input=json.dumps({"do": do, "name": name, "values": values}),
                               capture_output=True, text=True, timeout=120)
            got = json.loads(r.stdout)["got"] if r.returncode == 0 else None
            d = json.loads(got) if got else {}
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as e:
            raise NoVault() from e
        if r.returncode:
            raise NoVault()
        return d if isinstance(d, dict) else {}

    def get(self, name: str) -> dict:
        with self._lock:
            if name not in self._have:
                self._have[name] = self._ask("get", name)
            return dict(self._have[name])

    def set(self, name: str, values: dict) -> None:
        with self._lock:
            if self._ask("set", name, values) != values:      # it can fail without saying so
                raise NoVault()
            self._have[name] = dict(values)

    def forget(self, name: str) -> None:
        with self._lock:
            if self._ask("forget", name):
                raise NoVault()
            self._have[name] = {}
