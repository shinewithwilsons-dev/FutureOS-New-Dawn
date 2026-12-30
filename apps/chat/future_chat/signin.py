# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Signing in to a connector on the web: OAuth 2.1 with PKCE, in the user's own browser.

This app never sees the password. It gets a key for that one server, which goes into the wallet.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from .mcp import McpError, SignIn, check_url, opener
from future_lang import tr


def _get(url: str) -> dict | None:
    try:
        with opener.open(urllib.request.Request(check_url(url), headers={"Accept": "application/json"}), timeout=15) as r:
            d = json.loads(r.read(500_000))
            return d if isinstance(d, dict) else None
    except (OSError, ValueError, McpError):
        return None


def _post(url: str, body: dict, as_json: bool = False) -> dict:
    data = json.dumps(body).encode() if as_json else urllib.parse.urlencode(body).encode()
    kind = "application/json" if as_json else "application/x-www-form-urlencoded"
    try:
        with opener.open(urllib.request.Request(check_url(url), data, {"Content-Type": kind, "Accept": "application/json"}), timeout=30) as r:
            d = json.loads(r.read(500_000))
    except (OSError, ValueError) as e:
        raise McpError(tr("Signing in didn't work: the server refused it.")) from e
    if not isinstance(d, dict):
        raise McpError(tr("Signing in didn't work: the server's answer made no sense."))
    return d


def _well_known(base: str, what: str) -> list[str]:
    u = urllib.parse.urlsplit(base)
    top, path = f"{u.scheme}://{u.netloc}", u.path.rstrip("/")
    return list(dict.fromkeys([f"{top}/.well-known/{what}{path}", f"{top}/.well-known/{what}", f"{top}{path}/.well-known/{what}"]))


def find(url: str, about: str) -> dict:
    """Where to sign in for this server."""
    m = re.search(r'resource_metadata="([^"]+)"', about)
    res = next((d for a in ([m[1]] if m else []) + _well_known(url, "oauth-protected-resource") if (d := _get(a))), {})
    issuer = (res.get("authorization_servers") or [f"{urllib.parse.urlsplit(url).scheme}://{urllib.parse.urlsplit(url).netloc}"])[0]
    for what in ("oauth-authorization-server", "openid-configuration"):
        for a in _well_known(issuer, what):
            d = _get(a)
            if d and d.get("authorization_endpoint") and d.get("token_endpoint"):
                if "S256" not in (d.get("code_challenge_methods_supported") or ["S256"]):
                    raise McpError(tr("This server's way of signing in isn't safe enough to use."))
                for k in ("authorization_endpoint", "token_endpoint"):
                    check_url(d[k])
                return {**d, "resource": res.get("resource") or url, "scopes": res.get("scopes_supported") or []}
    raise McpError(tr("This server wants you to sign in, but doesn't say how. It may need a key instead: add it under Headers."))


def sign_in(url: str, about: str, show, stop: threading.Event, limit: float = 300) -> dict:
    """show(address) opens the browser. Returns what goes into the wallet."""
    where, got = find(url, about), {}
    state = secrets.token_urlsafe(24)

    class Back(BaseHTTPRequestHandler):
        def log_message(self, *_a) -> None:
            pass

        def do_GET(self) -> None:                             # noqa: N802
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            ok = self.path.startswith("/done?") and secrets.compare_digest(q.get("state", ""), state)
            if ok:
                got.update(q)
            words = "You can close this page and go back to Ultron Chat." if ok and "code" in q else "Signing in didn't work."
            body = f"<!doctype html><meta charset=utf-8><title>Ultron Chat</title><p style='font:18px sans-serif;margin:4em'>{words}".encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    with HTTPServer(("127.0.0.1", 0), Back) as web:
        web.timeout = 0.2
        back = f"http://127.0.0.1:{web.server_port}/done"
        if not where.get("registration_endpoint"):
            raise McpError(tr("This server doesn't let new apps sign in by themselves. It may offer a key instead: add it under Headers."))
        me = _post(where["registration_endpoint"], {"client_name": "Ultron Chat", "redirect_uris": [back], "token_endpoint_auth_method": "none",
                                                    "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}, True)
        proof = secrets.token_urlsafe(48)
        seen = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode()
        ask = {"response_type": "code", "client_id": me.get("client_id", ""), "redirect_uri": back, "state": state, "code_challenge": seen,
               "code_challenge_method": "S256", "resource": where["resource"]}
        if where["scopes"]:
            ask["scope"] = " ".join(where["scopes"])
        show(where["authorization_endpoint"] + ("&" if "?" in where["authorization_endpoint"] else "?") + urllib.parse.urlencode(ask))
        end = time.monotonic() + limit
        while not got:
            web.handle_request()
            if stop.is_set() or time.monotonic() > end:
                raise McpError(tr("Signing in was stopped.") if stop.is_set() else tr("Nobody signed in, so the app stopped waiting."))
    if "code" not in got:
        raise McpError(tr("Signing in was refused."))
    keep = {"client_id": me.get("client_id", ""), "client_secret": me.get("client_secret", ""), "token_endpoint": where["token_endpoint"],
            "resource": where["resource"]}
    return _keep(keep, _token(keep, {"grant_type": "authorization_code", "code": got["code"], "redirect_uri": back, "code_verifier": proof}))


def _token(keep: dict, more: dict) -> dict:
    body = {**more, "client_id": keep["client_id"], "resource": keep["resource"]}
    if keep.get("client_secret"):
        body["client_secret"] = keep["client_secret"]
    d = _post(keep["token_endpoint"], body)
    if not d.get("access_token"):
        raise McpError(tr("Signing in didn't work: the server gave no key."))
    return d


def _keep(keep: dict, d: dict) -> dict:
    life = d.get("expires_in")
    return {**keep, "access_token": d["access_token"], "refresh_token": d.get("refresh_token") or keep.get("refresh_token", ""),
            "until": time.time() + float(life) if life else 0}


def fresh(keep: dict) -> dict:
    """The same keys, renewed when they are about to run out."""
    if not keep.get("until") or keep["until"] > time.time() + 60:
        return keep
    if not keep.get("refresh_token"):
        raise SignIn()
    try:
        return _keep(keep, _token(keep, {"grant_type": "refresh_token", "refresh_token": keep["refresh_token"]}))
    except McpError as e:
        raise SignIn() from e
