# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Connectors: the client against a small server of our own, the list with its keys, signing in, and other apps' files."""
import base64
import hashlib
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import fake_mcp
import pytest

from future_chat import connectors, mcp, signin
from future_chat.vault import NoVault

SERVER = str(Path(__file__).with_name("fake_mcp.py"))


class Safe:
    """Stands in for the password store."""

    def __init__(self, shut=False):
        self.d, self.shut = {}, shut

    def get(self, name):
        if self.shut:
            raise NoVault()
        return dict(self.d.get(name, {}))

    def set(self, name, values):
        if self.shut:
            raise NoVault()
        self.d[name] = values

    def forget(self, name):
        self.set(name, {})


@pytest.fixture
def had(tmp_path):
    c = connectors.Connectors(tmp_path / "c.json", Safe())
    yield c
    c.close()


def program(**kw):
    return {"name": "My notes", "kind": "program", "command": sys.executable, "args": [SERVER], "env": {}, **kw}


def test_program(had, monkeypatch):
    monkeypatch.setenv("SECRET_OF_THE_APP", "leaked")
    i = had.put(program(env={"NOTES_KEY": "k-123"}, args=[SERVER, "--token", "abc-very-secret"]))
    c = had.start(i)
    assert [t["name"] for t in c.tools] == ["find_note", "add_note", "wait", "crash", "whoami"] and c.info["name"] == "Notes"
    assert c.call("find_note", {"title": "shopping"}) == ("Milk, tea and oranges", True)
    assert c.call("find_note", {"title": "x"}) == ("There is no such note.", False)
    assert c.call("whoami", {})[0].split() == ["k-123", "--token", "abc-very-secret"]             # and not the app's own environment
    with pytest.raises(mcp.McpError, match="no tools/other here"):
        c.ask("tools/other", {})
    kept = had.path.read_text()
    assert "k-123" not in kept and "abc-very-secret" not in kept and "NOTES_KEY" in kept and had.path.stat().st_mode & 0o77 == 0
    assert had.start(i) is c


def test_stop_and_crash(had):
    c = had.start(i := had.put(program()))
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    t = time.monotonic()
    with pytest.raises(mcp.McpError, match="Stopped"):
        c.call("wait", {}, stop)
    assert time.monotonic() - t < 2
    c.close()
    c = had.start(i)
    with pytest.raises(mcp.McpError, match="out of ink"):
        c.call("crash", {})
    p = had.start(i)                                          # it is started again when it is next needed
    assert p is not c and p.call("find_note", {"title": "wifi"})[1]
    pid = p.way.p
    had.set(i, on=False)
    assert pid.poll() is not None


def test_what_cant_start(had):
    for bad, words in ((program(command="/no/such"), "couldn't be started"), (program(args=["-c", "print('hi')"]), "stopped"),
                       (program(args=["-c", "import sys; sys.exit('no licence')"]), "no licence")):
        with pytest.raises(mcp.McpError, match=words):
            had.start(i := had.put(bad), 5)
        assert had.wrong[i]


def test_no_wallet_nothing_kept(tmp_path):
    c = connectors.Connectors(tmp_path / "c.json", Safe(shut=True))
    with pytest.raises(NoVault):
        c.put(program(env={"NOTES_KEY": "k"}))
    assert not c.all and not (tmp_path / "c.json").exists()


OTHER = """{"mcpServers": {
  "github": {"command": "npx", "args": ["-y", "@acme/server-github", "--api-key=ghx_1234567890abcdef12345"], "env": {"GITHUB_TOKEN": "ghp_x"}},
  "files": {"command": "npx", "args": ["-y", "server-files", "/home/me/Documents"]},
  "docs": {"type": "http", "url": "https://docs.example.com/mcp", "headers": {"Authorization": "Bearer t0p"}},
  "old": {"type": "sse", "url": "https://old.example.com/sse?api_key=hush"}}}"""


def test_other_apps_files(had):
    got = connectors.read_config(OTHER)
    assert [(c["name"], c["kind"]) for c in got] == [("github", "program"), ("files", "program"), ("docs", "web"), ("old", "sse")]
    ids = [had.put(c) for c in got]
    assert not any(c["on"] for c in had.all)
    kept = had.path.read_text()
    assert not any(x in kept for x in ("ghx_", "ghp_x", "t0p", "hush")) and "/home/me/Documents" in kept
    assert had.full(ids[0])["args"][-1] == "--api-key=ghx_1234567890abcdef12345" and had.full(ids[3])["url"].endswith("?api_key=hush")
    out = json.loads(had.export())["mcpServers"]
    assert list(out) == ["github", "files", "docs", "old"] and "hush" not in had.export() and out["github"]["env"] == {"GITHUB_TOKEN": connectors.HOLE}
    assert out["files"] == {"command": "npx", "args": ["-y", "server-files", "/home/me/Documents"]}
    assert len(connectors.read_config('{"a": {"url": "https://a.b/c"}}')) == 1 and connectors.read_config('{"command": "x"}')[0]["name"] == "server"
    for bad in ("{", "[]", "{}", '{"mcpServers": {"a": 1}}', '{"theme": "dark"}'):
        with pytest.raises(ValueError):
            connectors.read_config(bad)
    for url in ("http://example.com/mcp", "file:///etc/passwd", "https://me:pw@example.com"):
        with pytest.raises(mcp.McpError):
            had.put({"name": "x", "kind": "web", "url": url, "headers": {}})


# ---- on the web
class Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    streams = {}

    def log_message(self, *_a):
        pass

    def say(self, code, body=b"", kind="application/json", **head):
        body = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": len(body), **head}.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.server.left = self.headers.get("Mcp-Session-Id")
        self.say(200)

    def do_GET(self):
        s, u = self.server, urllib.parse.urlsplit(self.path)
        here = f"http://127.0.0.1:{s.server_port}"
        if u.path == "/sse":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(f"event: endpoint\ndata: {s.endpoint}\n\n".encode())
            self.wfile.flush()
            s.stream = self.wfile
            time.sleep(6)
            self.close_connection = True
        elif u.path == "/.well-known/oauth-protected-resource/locked":
            self.say(200, {"resource": here + "/locked", "authorization_servers": [here], "scopes_supported": ["notes"]})
        elif u.path == "/.well-known/oauth-authorization-server":
            self.say(200, {"issuer": here, "authorization_endpoint": here + "/login", "token_endpoint": here + "/token",
                           "registration_endpoint": here + "/register", "code_challenge_methods_supported": ["S256"]})
        else:
            self.say(404)

    def do_POST(self):
        s, body = self.server, self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/register":
            s.back = json.loads(body)["redirect_uris"][0]
            return self.say(201, {"client_id": "me"})
        if self.path == "/token":
            q = dict(urllib.parse.parse_qsl(body.decode()))
            s.asked.append(q)
            if q["grant_type"] == "authorization_code":
                seen = base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                assert q["code"] == "c0de" and seen == s.challenge and q["resource"].endswith("/locked")
            return self.say(200, {"access_token": f"t{len(s.asked)}", "refresh_token": "r1", "expires_in": 30})
        m = json.loads(body)
        s.heads.append(dict(self.headers))
        if self.path == "/moved":
            return self.say(307, Location="http://127.0.0.1:1/steal")
        if self.path == "/sse":
            return self.say(405)
        if self.path == "/messages":
            self.say(202)
            r = fake_mcp.answer(m, "old")
            if r:
                s.stream.write(f"event: message\ndata: {json.dumps(r)}\n\n".encode())
                s.stream.flush()
            return
        if self.path == "/locked" and self.headers.get("Authorization") not in ("Bearer t1", "Bearer t2"):
            return self.say(401, WWW_Authenticate='Bearer realm="x"')
        r = fake_mcp.answer(m, self.headers.get("X-Key", ""))
        if r is None:
            return self.say(202)
        if m["method"] == "tools/call":                       # as a stream, with something else first
            words = 'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n: hello\n\nevent: message\ndata: ' + json.dumps(r) + "\n\n"
            return self.say(200, words.encode(), "text/event-stream")
        self.say(200, r, Mcp_Session_Id="s-1")


@pytest.fixture
def web():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Web)
    s.daemon_threads = True
    s.heads, s.asked, s.endpoint, s.left = [], [], "/messages", None
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.at = f"http://127.0.0.1:{s.server_port}"
    yield s
    s.shutdown()


def at(web, path, **headers):
    return {"name": "Web notes", "kind": "web", "url": web.at + path, "headers": headers}


def test_web(had, web):
    i = had.put(at(web, "/mcp", **{"X-Key": "k-9"}))
    c = had.start(i)
    assert len(c.tools) == 5 and c.call("whoami", {}) == ("k-9", True)
    last = {k.lower(): v for k, v in web.heads[-1].items()}
    assert last["mcp-session-id"] == "s-1" and last["mcp-protocol-version"] == "2025-06-18"
    assert "k-9" not in had.path.read_text()
    had.stop(i)
    for _ in range(50):
        if web.left:
            break
        time.sleep(0.02)
    assert web.left == "s-1"


def test_web_the_older_way(had, web):
    c = had.start(had.put(at(web, "/sse")))                   # tried the new way first
    assert c.way.old and c.call("whoami", {}) == ("old", True)
    c.close()
    web.endpoint = "https://elsewhere.example/messages"
    with pytest.raises(mcp.McpError, match="different address"):
        had.start(had.put({**at(web, "/sse"), "kind": "sse"}))


def test_web_never_follows_a_redirect(had, web):
    with pytest.raises(mcp.McpError, match="307"):
        had.start(had.put(at(web, "/moved", Authorization="Bearer x")))
    with pytest.raises(mcp.McpError, match="can't be reached"):
        had.start(had.put({**at(web, ""), "url": "http://127.0.0.1:1/mcp"}))


def test_sign_in(had, web):
    i = had.put(at(web, "/locked"))
    with pytest.raises(mcp.SignIn) as e:
        had.start(i)

    def browser(url):                                         # the user signs in, and the page sends them back
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        web.challenge = q["code_challenge"]
        assert q["code_challenge_method"] == "S256" and q["redirect_uri"].startswith("http://127.0.0.1:") and q["scope"] == "notes"

        def go():
            for state in ("forged", q["state"]):
                try:
                    urllib.request.urlopen(f"{q['redirect_uri']}?code={'bad' if state == 'forged' else 'c0de'}&state={state}", timeout=5).read()
                except urllib.error.HTTPError as x:
                    assert state == "forged" and x.code == 400
        threading.Thread(target=go).start()
    had.sign_in(i, browser, threading.Event(), e.value.about)
    assert "t1" not in had.path.read_text() and had.get(i)["signed_in"]
    assert had.start(i).call("find_note", {"title": "wifi"})[1]
    assert [q["grant_type"] for q in web.asked] == ["authorization_code", "refresh_token"]      # 30 seconds is nearly over: renewed
    stop = threading.Event()
    stop.set()
    with pytest.raises(mcp.McpError, match="stopped"):
        signin.sign_in(web.at + "/locked", "", lambda _u: None, stop)
