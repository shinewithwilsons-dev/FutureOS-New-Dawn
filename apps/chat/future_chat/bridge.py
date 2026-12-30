# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Lets Goose use this app's tools: a socket only this user can open, and a small program Goose starts that connects to it.

The tools themselves stay in the app, where the user is asked. Goose never sees a connector's keys.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading


class Bridge:
    def __init__(self, box) -> None:
        self.box = box
        self.emit, self.stop = None, threading.Event()        # set for each answer
        top = os.environ.get("XDG_RUNTIME_DIR")
        self.dir = tempfile.mkdtemp(prefix="ultron-chat-", dir=top if top and os.path.isdir(top) else None)    # mode 700
        self.path = os.path.join(self.dir, "tools")
        self.name = "ultron" + os.urandom(3).hex()            # so no other extension can pass for this one
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(self.path)
        self.sock.listen(4)
        threading.Thread(target=self._serve, daemon=True).start()

    def spec(self) -> dict:
        """How Goose starts its side (ACP's form for an MCP server)."""
        return {"name": self.name, "command": sys.executable, "args": ["-I", os.path.abspath(__file__), self.path], "env": []}

    def _serve(self) -> None:
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c: socket.socket) -> None:
        lock = threading.Lock()

        def send(m: dict) -> None:
            with lock:
                c.sendall(json.dumps({"jsonrpc": "2.0", **m}).encode() + b"\n")

        def use(m: dict) -> None:
            p = m.get("params") or {}
            if self.emit is None:
                out, ok = "Nothing is being answered now.", False
            else:
                out, ok = self.box.call(str(p.get("name", "")), p.get("arguments") or {}, self.emit, self.stop)
            try:
                send({"id": m["id"], "result": {"content": [{"type": "text", "text": out}], "isError": not ok}})
            except OSError:
                pass
        try:
            with c, c.makefile("rb") as f:
                for line in f:
                    m = json.loads(line)
                    what = m.get("method")
                    if "id" not in m:
                        continue
                    if what == "initialize":
                        send({"id": m["id"], "result": {"protocolVersion": (m.get("params") or {}).get("protocolVersion") or "2025-06-18",
                                                        "capabilities": {"tools": {}}, "serverInfo": {"name": "Ultron Chat", "version": "0.1"}}})
                    elif what == "tools/list":
                        send({"id": m["id"], "result": {"tools": [{"name": t.name, "description": t.about, "inputSchema": t.schema}
                                                                  for t in self.box.all.values()]}})
                    elif what == "tools/call":
                        threading.Thread(target=use, args=(m,), daemon=True).start()
                    elif what == "ping":
                        send({"id": m["id"], "result": {}})
                    else:
                        send({"id": m["id"], "error": {"code": -32601, "message": "not available"}})
        except (OSError, ValueError):
            pass

    def close(self) -> None:
        self.sock.close()
        for f, gone in ((self.path, os.unlink), (self.dir, os.rmdir)):
            try:
                gone(f)
            except OSError:
                pass


def main() -> None:
    """Goose's side: copies lines between Goose and the app."""
    s = socket.socket(socket.AF_UNIX)
    s.connect(sys.argv[1])

    def back() -> None:
        while data := s.recv(65536):
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        os._exit(0)
    threading.Thread(target=back, daemon=True).start()
    while data := sys.stdin.buffer.read1(65536):
        s.sendall(data)


if __name__ == "__main__":
    main()
