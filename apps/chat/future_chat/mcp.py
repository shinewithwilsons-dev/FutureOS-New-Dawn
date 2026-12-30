# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A small client for the Model Context Protocol: talks to the servers a user adds, on this PC or on the internet.

Written from the protocol's public specification. Only what a chat needs: connect, list the tools, call one.
"""
from __future__ import annotations

import itertools
import json
import os
import queue
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from future_lang import tr

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
BIGGEST = 8 * 1024 * 1024                        # one message


class McpError(Exception):
    pass


class SignIn(McpError):
    """The server wants the user to sign in. `about` is what it said in its WWW-Authenticate header."""

    def __init__(self, about: str = "") -> None:
        super().__init__("This server needs you to sign in.")
        self.about = about


def on_this_pc(url: str) -> bool:
    return (urllib.parse.urlsplit(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


def check_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password:
        raise McpError(tr("That isn't a web address a connector can use."))
    if u.scheme == "http" and not on_this_pc(url):
        raise McpError(tr("The address has to start with https://, so nobody on the way can read what is sent."))
    return url


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the user's key to another address."""

    def redirect_request(self, *_a):
        return None




class Opener:
    """Made at its first use: it reads the PC's certificates, which takes a moment."""
    made = None

    def open(self, *args, **kw):
        if self.made is None:
            self.made = urllib.request.build_opener(NoRedirect)
        return self.made.open(*args, **kw)


opener = Opener()


def events(stream):
    """The (name, data) pairs of a text/event-stream."""
    name, data, size = "message", [], 0
    for raw in iter(lambda: stream.readline(BIGGEST + 1), b""):
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        size += len(raw)
        if size > BIGGEST:
            raise McpError(tr("The server sent more than this app accepts."))
        if not line:
            if data:
                yield name, "\n".join(data)
            name, data, size = "message", [], 0
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif line.startswith("event:"):
            name = line[6:].strip()
    if data:
        yield name, "\n".join(data)


class Stdio:
    """A server that is a program on this PC."""

    def __init__(self, command: list[str], env: dict[str, str], folder: str | None = None) -> None:
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "USER", "LOGNAME", "SHELL", "TMPDIR", "XDG_RUNTIME_DIR",
                                                            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")}
        try:
            self.quiet = threading.Event()
            self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      env={**keep, **env}, cwd=folder or os.path.expanduser("~"), start_new_session=True)
        except (OSError, ValueError) as e:
            raise McpError(tr("“{command_0}” couldn't be started. Is it installed?", command_0=command[0])) from e
        self.said: deque[str] = deque(maxlen=20)
        self.inbox = None                                     # set by the client: called with each message
        self.lock = threading.Lock()

    def open(self, inbox) -> None:
        self.inbox = inbox
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._mind, daemon=True).start()

    def _read(self) -> None:
        for raw in iter(lambda: self.p.stdout.readline(BIGGEST + 1), b""):
            if len(raw) > BIGGEST:
                break
            try:
                self.inbox(json.loads(raw))
            except ValueError:
                pass                                          # servers do print other things by mistake
        self.inbox(None)

    def _mind(self) -> None:
        for raw in iter(lambda: self.p.stderr.readline(4096), b""):
            self.said.append(raw.decode("utf-8", "replace").rstrip())
        self.quiet.set()

    def why(self) -> str:
        self.quiet.wait(0.5)                              # its last words may still be on the way
        return "\n".join(self.said)[-600:]

    def send(self, m: dict) -> None:
        try:
            with self.lock:
                self.p.stdin.write(json.dumps(m).encode() + b"\n")
                self.p.stdin.flush()
        except (OSError, ValueError) as e:
            raise McpError(tr("The server has stopped.")) from e

    def close(self) -> None:
        for sig, wait in ((None, 1), (signal.SIGTERM, 2), (signal.SIGKILL, 2)):
            try:
                if sig is None:
                    self.p.stdin.close()                      # the polite way, says the protocol
                else:
                    os.killpg(self.p.pid, sig)
                self.p.wait(wait)
                break
            except (ProcessLookupError, PermissionError):
                break
            except (subprocess.TimeoutExpired, OSError):
                continue


class Http:
    """A server at a web address: Streamable HTTP, or the older way with a separate event stream."""

    def __init__(self, url: str, headers: dict[str, str], old: bool = False) -> None:
        self.url, self.headers, self.old = check_url(url), headers, old
        self.session, self.version, self.inbox, self.closed = "", "", None, False
        self.post_to, self.stream = "", None
        self.ready = threading.Event()

    def _ask(self, method: str, url: str, body: dict | None, accept: str, timeout: float):
        h = {**self.headers, "Accept": accept}
        if body is not None:
            h["Content-Type"] = "application/json"
        if self.session:
            h["Mcp-Session-Id"] = self.session
        if self.version:
            h["MCP-Protocol-Version"] = self.version
        r = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, h, method=method)
        try:
            return opener.open(r, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SignIn(e.headers.get("WWW-Authenticate", "")) from e
            said = e.read(300).decode("utf-8", "replace").strip()
            err = McpError({403: "The server says you aren't allowed to do this.", 429: "The server is busy. Try again in a while."}.get(
                e.code, tr("The server answered with error {code}.", code=e.code) + (f" {said}" if said and "<" not in said else "")))
            err.code = e.code
            raise err from e
        except (OSError, ValueError) as e:
            raise McpError(tr("The server can't be reached: {getattr_reason}", getattr_reason=getattr(e, 'reason', e))) from e

    def open(self, inbox) -> None:
        self.inbox = inbox
        if self.old:
            threading.Thread(target=self._listen, daemon=True).start()
            if not self.ready.wait(20) or not self.post_to:
                raise getattr(self, "bad", None) or McpError(tr("The server didn't answer in time."))

    def _listen(self) -> None:
        try:
            self.stream = self._ask("GET", self.url, None, "text/event-stream", 300)
            for name, data in events(self.stream):
                if name == "endpoint":
                    to = urllib.parse.urljoin(self.url, data.strip())
                    a, b = urllib.parse.urlsplit(self.url), urllib.parse.urlsplit(to)
                    if (a.scheme, a.netloc) != (b.scheme, b.netloc):
                        raise McpError(tr("The server tried to send your messages to a different address."))
                    self.post_to = to
                    self.ready.set()
                else:
                    self._in(data)
        except McpError as e:
            self.bad = e
        except (OSError, ValueError, AttributeError):
            pass
        self.ready.set()
        self.inbox(None)

    def _in(self, data: str) -> None:
        try:
            m = json.loads(data)
        except ValueError:
            return
        for x in m if isinstance(m, list) else [m]:
            self.inbox(x)

    def send(self, m: dict) -> None:
        if self.old:
            self._ask("POST", self.post_to, m, "application/json", 30).close()
        elif "id" in m and "method" in m:                     # its answer may take minutes: don't hold up the caller, who may press Stop
            threading.Thread(target=self._send, args=(m,), daemon=True).start()
        else:
            self._ask("POST", self.url, m, "application/json, text/event-stream", 30).close()

    def _send(self, m: dict) -> None:
        try:
            with self._ask("POST", self.url, m, "application/json, text/event-stream", 300) as r:
                self.session = r.headers.get("Mcp-Session-Id") or self.session
                if "event-stream" in (r.headers.get("Content-Type") or ""):
                    for _name, data in events(r):
                        self._in(data)
                else:
                    raw = r.read(BIGGEST + 1)
                    if len(raw) > BIGGEST:
                        raise McpError(tr("The server sent more than this app accepts."))
                    self._in(raw.decode("utf-8", "replace"))
        except McpError as e:
            self.inbox({"id": m["id"], "_bad": e})
        except (OSError, ValueError) as e:
            self.inbox({"id": m["id"], "_bad": McpError(tr("The connection broke: {x}", x=e))})
        else:
            self.inbox({"id": m["id"], "_bad": McpError(tr("The server gave no answer."))})      # ignored if there was one

    def why(self) -> str:
        return ""

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.stream:
            try:
                self.stream.close()
            except OSError:
                pass
        elif self.session:
            def bye() -> None:
                try:
                    self._ask("DELETE", self.url, None, "application/json", 3).close()
                except McpError:
                    pass
            threading.Thread(target=bye, daemon=True).start()


class Client:
    """One connected server."""

    def __init__(self, way: Stdio | Http) -> None:
        self.way, self.tools, self.info = way, [], {}
        self._n, self._lock = itertools.count(1), threading.Lock()
        self._waiting: dict[int, queue.Queue] = {}
        self.gone = False

    def _in(self, m: dict | None) -> None:
        if m is None:
            self.gone = True
            with self._lock:
                for q in self._waiting.values():
                    q.put({"_bad": McpError(tr("The server stopped.") + (f"\n{self.way.why()}" if self.way.why() else ""))})
            return
        if not isinstance(m, dict):
            return
        if "method" in m:
            if "id" in m:                                     # it asks us something: all we answer is "still here"
                try:
                    self.way.send({"jsonrpc": "2.0", "id": m["id"], **({"result": {}} if m["method"] == "ping" else
                                   {"error": {"code": -32601, "message": "not available"}})})
                except McpError:
                    pass
            return
        with self._lock:
            q = self._waiting.pop(m.get("id"), None) if isinstance(m.get("id"), int) else None
        if q:
            q.put(m)

    def ask(self, method: str, params: dict, stop: threading.Event | None = None, limit: float = 30) -> dict:
        n, q = next(self._n), queue.Queue()
        with self._lock:
            self._waiting[n] = q
        end = time.monotonic() + limit
        try:
            if self.gone:
                raise McpError(tr("The server has stopped.") + (f"\n{self.way.why()}" if self.way.why() else ""))
            self.way.send({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
            while True:
                try:
                    m = q.get(timeout=0.1)
                    break
                except queue.Empty:
                    if (stop and stop.is_set()) or time.monotonic() > end:
                        if method != "initialize":
                            self.way.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": n}})
                        raise McpError(tr("Stopped.") if stop and stop.is_set() else tr("The server didn't answer within {limit:.0f} seconds.", limit=limit)) from None
        finally:
            with self._lock:
                self._waiting.pop(n, None)
        if m.get("_bad"):
            raise m["_bad"]
        if m.get("error"):
            e = m["error"]
            raise McpError(str(e.get("message") if isinstance(e, dict) else e)[:600])
        r = m.get("result")
        return r if isinstance(r, dict) else {}

    def start(self, limit: float = 30) -> "Client":
        """Say hello and fetch the list of tools."""
        self.way.open(self._in)
        r = self.ask("initialize", {"protocolVersion": VERSIONS[0], "capabilities": {},
                                    "clientInfo": {"name": "ultron-chat", "version": "0.1"}}, limit=limit)
        if r.get("protocolVersion") not in VERSIONS:
            raise McpError(tr("The server speaks a version of the protocol this app doesn't know."))
        if isinstance(self.way, Http):
            self.way.version = r["protocolVersion"]
        self.info = r.get("serverInfo") or {}
        self.way.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        if "tools" in (r.get("capabilities") or {}):
            at, found = None, []
            for _page in range(20):
                got = self.ask("tools/list", {"cursor": at} if at else {}, limit=limit)
                found += [t for t in got.get("tools") or [] if isinstance(t, dict) and isinstance(t.get("name"), str)]
                at = got.get("nextCursor")
                if not at or len(found) > 500:
                    break
            self.tools = found
        return self

    def call(self, tool: str, args: dict, stop: threading.Event | None = None, limit: float = 300) -> tuple[str, bool]:
        """What it said, and whether it worked."""
        r = self.ask("tools/call", {"name": tool, "arguments": args}, stop, limit)
        out = []
        for c in r.get("content") or []:
            kind = c.get("type") if isinstance(c, dict) else None
            if kind == "text":
                out.append(str(c.get("text", "")))
            elif kind == "resource":
                x = c.get("resource") or {}
                out.append(str(x.get("text") or f"[a file: {x.get('uri', '')}]"))
            elif kind == "resource_link":
                out.append(tr("[a link: {c_get_name} {c_get_uri}]", c_get_name=c.get('name', ''), c_get_uri=c.get('uri', '')))
            elif kind:
                out.append(tr("[{kind}, which can't be shown here]", kind=kind))
        if not out and r.get("structuredContent") is not None:
            out = [json.dumps(r["structuredContent"], ensure_ascii=False)]
        return "\n".join(out) or "(nothing)", not r.get("isError")

    def close(self) -> None:
        self.gone = True
        self.way.close()


def connect(way_of, limit: float = 30) -> Client:
    """way_of(old) makes the connection. A web server that doesn't know the newer way is tried the older way."""
    c = Client(way_of(False))
    try:
        return c.start(limit)
    except McpError as e:
        c.close()
        if isinstance(c.way, Http) and getattr(e, "code", 0) in (400, 404, 405):
            c = Client(way_of(True))
            try:
                return c.start(limit)
            except McpError:
                c.close()
                raise
        raise
