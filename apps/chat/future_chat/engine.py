# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The two ways to reach the AI, behind one call: ask(). It blocks, so the window runs it in a thread.

Goose    `goose acp`, its agent protocol: JSON-RPC, one message a line, over stdin and stdout. No port is opened.
         Used where Ultron may act on this PC (8 GB and more), or when the user set Goose up themselves.
Direct   Ollama on this PC, for everything else: chat only, and far quicker on a small PC because Goose's list of
         tools doesn't have to be read first.

What happens is passed on through emit(kind, value):
  text, think    a piece of the answer or of the model's own reasoning (never made up here)
  ask            an approve.Request: show a card and call reply()
  action         a dict: id, tool, kind, title, detail, state (waiting, running, done, failed, refused), result, undo
  usage          {"in": tokens given, "out": tokens written, "exact": bool}
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import approve, context
from .bridge import Bridge
from .store import data_dir
from .undo import Undo
from future_lang import tr

OLLAMA = "http://127.0.0.1:11434"
GOOSE = os.environ.get("FUTURE_GOOSE", "/usr/local/bin/goose")
EXTRA_TOOLS = ("apps", "extensionmanager", "summon", "chatrecall", "code_execution", "todo", "tom", "skills", "analyze",
               "orchestrator", "summarize")
TOOL_COST = 1300                 # tokens Goose's own tool list takes


class EngineError(Exception):
    """Something to tell the user, in plain words."""


class Stopped(EngineError):
    pass


ROUNDS = 8                                       # how often a model may use tools for one answer


class Tags:
    """Splits a stream into answer and <think> parts, for models that write the tags into the answer."""

    def __init__(self, emit) -> None:
        self.emit, self.rest, self.inside = emit, "", False

    def feed(self, text: str, last: bool = False) -> None:
        self.rest += text
        while self.rest:
            tag = "</think>" if self.inside else "<think>"
            at = self.rest.find(tag)
            if at < 0:
                keep = 0 if last else next((n for n in range(min(len(tag) - 1, len(self.rest)), 0, -1)
                                            if self.rest.endswith(tag[:n])), 0)
                out, self.rest = self.rest[:len(self.rest) - keep], self.rest[len(self.rest) - keep:]
                if out:
                    self.emit("think" if self.inside else "text", out)
                return
            if at:
                self.emit("think" if self.inside else "text", self.rest[:at])
            self.rest, self.inside = self.rest[at + len(tag):], not self.inside


class Direct:
    """Ollama on this PC."""
    acts = False

    def __init__(self, model: str, url: str = OLLAMA) -> None:
        self.model = model
        u = urlsplit(url)
        if u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise EngineError(tr("The offline AI has to be on this PC."))
        self.host, self.port = u.hostname, u.port or 80
        self._can: list[str] | None = None

    def _call(self, path: str, body: dict | None, timeout: float, stop: threading.Event | None = None,
              over: threading.Event | None = None) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.connect()
            if stop:            # from here on: Ollama sends nothing, not even a header, until its first word
                threading.Thread(target=self._hang_up, args=(conn.sock, stop, over), daemon=True).start()
            conn.request("POST" if body is not None else "GET", path, json.dumps(body).encode() if body is not None else None,
                         {"Content-Type": "application/json"})
            r = conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            if stop and stop.is_set():
                raise Stopped("Stopped.") from e
            raise EngineError(tr("The offline AI isn't running. It starts with the PC: wait a minute, or restart.")) from e
        if r.status != 200:
            said = r.read(2000).decode(errors="replace")
            conn.close()
            try:
                said = json.loads(said).get("error", said)
            except ValueError:
                pass
            if r.status == 404:
                raise EngineError(tr("The model {model} isn't on this PC. Choose another one.", model=self.model))
            raise EngineError(tr("The offline AI couldn't answer: {said}", said=said))
        return conn, r

    def can(self, what: str) -> bool:
        """What the model says it can do: "vision", "thinking", "tools"."""
        if self._can is None:
            try:
                conn, r = self._call("/api/show", {"model": self.model}, 10)
                self._can = json.loads(r.read()).get("capabilities") or []
                conn.close()
            except (EngineError, ValueError, OSError):
                return False
        return what in self._can

    def ask(self, ctx: context.Context, emit, stop: threading.Event, think: bool = False, images: list[bytes] = (),
            tools=None) -> None:
        """tools: a Toolbox. The model may use it a few times before it answers."""
        msgs = [{"role": "system", "content": ctx.system}]
        for m in ctx.turns:
            role = "user" if m.role == "summary" else m.role
            msgs.append({"role": role, "content": ("Summary of earlier messages:\n" if m.role == "summary" else "") + context.body(m)})
        msgs[-1]["content"] = ctx.sources + msgs[-1]["content"]
        if images:
            msgs[-1]["images"] = [base64.b64encode(i).decode() for i in images]
        body = {"model": self.model, "messages": msgs, "stream": True, "keep_alive": "30m",
                "options": {"num_ctx": ctx.room, "temperature": 0.6 if think else 0.4}}
        if self.can("thinking"):
            body["think"] = bool(think)
        if tools and tools.all:
            if self.can("tools"):
                body["tools"] = tools.specs()
            else:
                emit("note", tr("{model} can't use tools, so it can only talk in this chat. Choose another model for more.", model=self.model))
        total = {"in": 0, "out": 0, "exact": True, "speed": 0, "cut": False}
        for left in range(getattr(tools, "rounds", ROUNDS), -1, -1):
            if not left:
                body.pop("tools", None)                       # enough: now it has to answer with what it has
            words, calls = self._turn(ctx, body, emit, stop, total)
            if not calls:
                break
            msgs.append({"role": "assistant", "content": words, "tool_calls": calls})
            for c in calls:
                f = c.get("function") or {}
                out, _ok = tools.call(str(f.get("name", "")), f.get("arguments") or {}, emit, stop)
                if stop.is_set():
                    raise Stopped("Stopped.")
                msgs.append({"role": "tool", "tool_name": str(f.get("name", "")), "content": out})
            self._shorten(msgs, ctx.room)
            if words:
                emit("text", "\n\n")

    @staticmethod
    def _shorten(msgs: list[dict], room: int) -> None:
        """Older tool results make way when the room runs out, or Ollama would drop the user's question instead."""
        size = lambda: sum(context.guess(str(m.get("content", ""))) + 8 for m in msgs)
        for m in [m for m in msgs if m["role"] == "tool"]:
            if size() < room * 0.7:
                return
            if len(m["content"]) > 400:
                m["content"] = m["content"][:300] + "\n[the rest was left out to make room]"

    def _turn(self, ctx, body: dict, emit, stop: threading.Event, total: dict) -> tuple[str, list[dict]]:
        """One request: streams what the model says, and returns it with the tools it wants."""
        over = threading.Event()
        try:
            conn, r = self._call("/api/chat", body, 600, stop, over)       # a small PC may read for minutes first
        except EngineError:
            over.set()
            raise
        said, calls = [], []

        def out(kind, v) -> None:
            if kind == "text":
                said.append(v)
            emit(kind, v)
        tags, finished = Tags(out), False
        try:
            for line in r:
                if stop.is_set():
                    break
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("error"):
                    raise EngineError(tr("The offline AI had a problem: {d_error}", d_error=d['error']))
                m = d.get("message") or {}
                if m.get("thinking"):
                    emit("think", m["thinking"])
                tags.feed(m.get("content") or "")
                calls += [c for c in m.get("tool_calls") or [] if isinstance(c, dict)]
                if d.get("done"):
                    finished = True
                    total["in"], total["out"] = d.get("prompt_eval_count") or ctx.used, total["out"] + (d.get("eval_count") or 0)
                    total["cut"] = d.get("done_reason") == "length"
                    if d.get("eval_duration"):
                        total["speed"] = round(d["eval_count"] / (d["eval_duration"] / 1e9), 1)
                    emit("usage", dict(total))
                    break
        except (OSError, http.client.HTTPException, AttributeError, ValueError) as e:
            if not stop.is_set():
                raise EngineError(tr("The offline AI stopped in the middle of the answer. It may have run out of memory: "
                                  "close an app or two and try again.")) from e
        finally:
            over.set()
            conn.close()
        tags.feed("", last=True)
        if stop.is_set():
            raise Stopped("Stopped.")
        if not finished:
            raise EngineError(tr("The offline AI stopped in the middle of the answer. Try again."))
        return "".join(said), calls

    @staticmethod
    def _hang_up(sock, stop: threading.Event, over: threading.Event) -> None:
        """Stop must work while waiting for the first word: closing the socket is what stops Ollama."""
        while not over.wait(0.1):
            if stop.is_set():
                try:
                    sock.shutdown(2)
                except OSError:
                    pass
                return

    def heard(self, _ident: int) -> None:
        pass

    def close(self) -> None:
        pass


class Goose:
    """One `goose acp` process, for one chat."""
    acts = True

    def __init__(self, model: str, folder: str, room: int, own: bool = True, undo: Undo | None = None,
                 command: list[str] | None = None, root: Path | None = None, only_talk: bool = False) -> None:
        """own: use settings written here (offline model). Otherwise Goose keeps the settings the user gave it."""
        self.model, self.folder, self.room, self.own = model, folder, room, own
        self.command = command or [GOOSE, "acp"]
        self.only_talk = only_talk
        self.acts = not only_talk
        self.bridge = None                          # this app's own tools, while there are any
        self.root = root or data_dir() / "goose"
        self.undo = undo or Undo()
        self.rules = approve.Rules(folder)
        self.p: subprocess.Popen | None = None
        self.q: queue.Queue = queue.Queue()
        self.session = ""
        self._id = 0
        self._given: list[int] | None = None        # the messages this session has read
        self._system = ""
        self.size = 0                               # Goose's own figure for the model's window (online models)

    def mode(self) -> str:
        """Goose's own names. "chat" has no tools at all; with ours, Goose's are refused below."""
        return "chat" if self.only_talk and not self.bridge else "approve"

    def _ours(self, call: dict, tool: str) -> bool:
        """Is this one of this app's tools? They ask the user themselves, so Goose's question is only passed through."""
        name = self.bridge.name if self.bridge else None
        return bool(name) and (tool.startswith(name + "__") or str(call.get("title", "")).startswith((name + "__", name + ":", name + " ")))

    # ---- the process
    def _settings(self, system: str) -> dict:
        env = dict(os.environ, GOOSE_MODE=self.mode(), GOOSE_TELEMETRY_OFF="1", GOOSE_DISABLE_SESSION_NAMING="true",
                   GOOSE_CLI_SHOW_THINKING="true")
        if not self.own:
            return env
        conf = self.root / "config"
        (conf / "prompts").mkdir(parents=True, exist_ok=True, mode=0o700)
        off = "".join(f"  {n}:\n    enabled: false\n    type: platform\n    name: {n}\n" for n in EXTRA_TOOLS)
        (conf / "config.yaml").write_text(
            f"GOOSE_PROVIDER: ollama\nGOOSE_MODEL: {json.dumps(self.model)}\nGOOSE_MODE: {self.mode()}\n"
            "GOOSE_TELEMETRY_ENABLED: false\nextensions:\n  developer:\n    enabled: true\n    type: builtin\n"
            "    name: developer\n    timeout: 300\n" + off)
        # Goose reads this as a template: the user's words must stay words
        (conf / "prompts" / "system.md").write_text("{% raw %}" + system.replace("{%", "{ %") + "{% endraw %}")
        env |= {"GOOSE_PATH_ROOT": str(self.root), "OLLAMA_HOST": OLLAMA, "GOOSE_CONTEXT_LIMIT": str(self.room),
                "GOOSE_INPUT_LIMIT": str(self.room), "GOOSE_DISABLE_KEYRING": "1"}
        return env

    def _start(self, system: str) -> None:
        self.close()
        os.makedirs(self.folder, exist_ok=True)
        self.q = q = queue.Queue()
        try:
            self.p = p = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          text=True, encoding="utf-8", errors="replace", env=self._settings(system),
                                          cwd=self.folder, start_new_session=True)
        except OSError as e:
            raise EngineError(tr("Goose, the part of Ultron that does things on this PC, isn't installed.")) from e

        def read() -> None:
            for line in p.stdout:
                try:
                    q.put(json.loads(line))
                except ValueError:
                    pass
            q.put(None)
        threading.Thread(target=read, daemon=True).start()
        self._system = system
        never = threading.Event()
        self._rpc("initialize", {"protocolVersion": 1, "clientCapabilities":
                                 {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}}, never)
        s = self._rpc("session/new", {"cwd": self.folder, "mcpServers": [self.bridge.spec()] if self.bridge else []}, never)
        self.session = s["sessionId"]
        if (s.get("modes") or {}).get("currentModeId") != self.mode():
            self._rpc("session/set_mode", {"sessionId": self.session, "modeId": self.mode()}, never)
        self._given = []

    def _send(self, d: dict) -> None:
        try:
            self.p.stdin.write(json.dumps({"jsonrpc": "2.0", **d}) + "\n")
            self.p.stdin.flush()
        except (OSError, ValueError, AttributeError) as e:
            raise EngineError(tr("Goose stopped unexpectedly. Try again.")) from e

    def _rpc(self, method: str, params: dict, stop: threading.Event, handle=None, limit: float = 60) -> dict:
        self._id += 1
        me, told, end = self._id, 0.0, time.monotonic() + limit
        self._send({"id": me, "method": method, "params": params})
        while True:
            if stop.is_set() and not told:
                told = time.monotonic()
                self._send({"method": "session/cancel", "params": {"sessionId": self.session}})
            if (told and time.monotonic() - told > 5) or (not handle and time.monotonic() > end):
                self.close()
                raise Stopped("Stopped.") if told else EngineError(tr("Goose didn't start in time. Try again."))
            try:
                m = self.q.get(timeout=0.1)
            except queue.Empty:
                continue
            if m is None:
                self.close()
                raise Stopped("Stopped.") if stop.is_set() else EngineError(tr("Goose stopped unexpectedly. Try again."))
            if "method" in m:
                if handle:
                    handle(m)
                elif "id" in m:
                    self._send({"id": m["id"], "error": {"code": -32601, "message": "not available"}})
            elif m.get("id") == me:
                if "error" in m:
                    e = m["error"]
                    raise EngineError(tr("Goose had a problem: ") + str(e.get("data") or e.get("message") or e)[:400])
                return m.get("result") or {}

    # ---- one question
    def ask(self, ctx: context.Context, emit, stop: threading.Event, think: bool = False, images: list[bytes] = (),
            tools=None) -> None:
        self._join(tools if tools and tools.all else None)
        if self.bridge:
            self.bridge.emit, self.bridge.stop = emit, stop
        try:
            self._ask(ctx, emit, stop, think, images)
        finally:
            if self.bridge:
                self.bridge.emit = None

    def _join(self, tools) -> None:
        """Goose learns which tools there are when it starts, so a change means a new start."""
        now = (id(tools), tuple(tools.all)) if tools else None
        if now != getattr(self, "_joined", None):
            self.close()
            if self.bridge:
                self.bridge.close()
            self.bridge, self._joined = Bridge(tools) if tools else None, now

    def _ask(self, ctx: context.Context, emit, stop: threading.Event, think: bool, images: list[bytes]) -> None:
        before, last = [m.id for m in ctx.turns[:-1]], ctx.turns[-1]
        text = ctx.sources + context.body(last)
        if self.p is None or self.p.poll() is not None or self._given != before or self._system != ctx.system:
            self._start(ctx.system)
            if len(ctx.turns) > 1:
                text = ("The conversation so far:\n\n" + context.transcript(ctx.turns[:-1]) +
                        "\n\nCarry on from there. The user now says:\n\n" + text)
            if not self.own:
                text = ctx.system + "\n\n" + text
        if self.own and self.model.startswith("qwen3"):
            text += " /think" if think else " /no_think"    # qwen3's own switch: Goose has none to pass on
        self._given = None                                  # until this turn ends well
        tags, actions, records, passed = Tags(emit), {}, {}, set()

        def act(ident: str, **new) -> None:
            actions[ident].update(new)
            emit("action", dict(actions[ident]))

        def finish(ident: str) -> None:
            if ident in records:
                rec = self.undo.after(records.pop(ident))
                if rec:
                    act(ident, undo=rec["id"], files=[f["path"] for f in rec["files"]])

        def handle(m: dict) -> None:
            params = m.get("params") or {}
            if m["method"] == "session/request_permission":
                call = params.get("toolCall") or {}
                ident = call.get("toolCallId") or str(m["id"])
                known = actions.get(ident) or {}
                ours = ident in passed or self._ours(call, known.get("tool") or "")
                if ours or self.only_talk:                    # with Actions off, Goose's own tools aren't used at all
                    want = "allow_once" if ours else "reject_once"
                    option = next((o["optionId"] for o in params.get("options", []) if o.get("kind") == want), None)
                    self._send({"id": m["id"], "result": {"outcome": {"outcome": "selected", "optionId": option} if option and not stop.is_set()
                                                          else {"outcome": "cancelled"}}})
                    return
                req = self.rules.describe(ident, known.get("tool") or str(call.get("title", "")).split(" ")[0],
                                          call.get("rawInput") or known.get("args") or {})
                actions.setdefault(ident, {"id": ident, "tool": req.tool, "result": "", "args": req.args})
                info = {"kind": req.kind, "title": req.title, "detail": req.detail, "asked": True}
                if self.rules.allowed(req):
                    answer = approve.ONCE
                else:
                    act(ident, state="waiting", **info)
                    emit("ask", req)
                    answer = req.wait(stop)
                if answer == approve.ALWAYS:
                    self.rules.remember(req)
                if answer != approve.NO:
                    target = req.path if req.kind == "change" else self.folder
                    if req.kind in ("change", "run"):
                        try:
                            records[ident] = self.undo.before(req.kind, target)
                        except OSError:
                            records[ident] = None
                    info["can_undo"] = records.get(ident) is not None
                act(ident, state="refused" if answer == approve.NO else "running", **info)
                want = "reject_once" if answer == approve.NO else "allow_once"      # never Goose's own "always"
                option = next((o["optionId"] for o in params.get("options", []) if o.get("kind") == want), None)
                if stop.is_set():
                    option = None
                self._send({"id": m["id"], "result": {"outcome": {"outcome": "selected", "optionId": option} if option
                                                      else {"outcome": "cancelled"}}})
                return
            if "id" in m:
                self._send({"id": m["id"], "error": {"code": -32601, "message": "not available"}})
                return
            u = params.get("update") or {}
            kind = u.get("sessionUpdate")
            words = (u.get("content") or {}).get("text", "") if isinstance(u.get("content"), dict) else ""
            if kind == "agent_message_chunk":
                tags.feed(words)
            elif kind == "agent_thought_chunk":
                emit("think", words)
            elif kind == "tool_call":
                ident = u.get("toolCallId", "")
                tool = (((u.get("_meta") or {}).get("goose") or {}).get("toolCall") or {}).get("toolName") or \
                    str(u.get("title", "")).split(" ")[0]
                if self._ours(u, tool):                       # it makes its own card
                    passed.add(ident)
                    return
                req = self.rules.describe(ident, tool, u.get("rawInput") or {})
                actions[ident] = {"id": ident, "tool": tool, "args": req.args, "kind": req.kind, "title": req.title,
                                  "detail": req.detail, "state": "running", "result": "", "asked": False}
                emit("action", dict(actions[ident]))
            elif kind == "tool_call_update" and u.get("toolCallId") in actions and u.get("status") in ("completed", "failed"):
                ident = u["toolCallId"]
                out = "\n".join((c.get("content") or {}).get("text", "") for c in u.get("content") or []
                                if isinstance(c.get("content"), dict))
                state = actions[ident]["state"]
                act(ident, result=out[:20000], state=state if state == "refused" else "done" if u["status"] == "completed" else "failed")
                finish(ident)
            elif kind == "usage_update":
                self.size = u.get("size") or 0

        prompt = [{"type": "text", "text": text}] + [{"type": "image", "mimeType": "image/png",
                                                      "data": base64.b64encode(i).decode()} for i in images]
        try:
            r = self._rpc("session/prompt", {"sessionId": self.session, "prompt": prompt}, stop, handle)
        finally:
            tags.feed("", last=True)
            for ident in list(records):                     # stopped half way: what was done can still be undone
                finish(ident)
            for ident, a in actions.items():
                if a["state"] in ("running", "waiting"):
                    act(ident, state="stopped")
        u = r.get("usage") or {}
        emit("usage", {"in": u.get("inputTokens") or ctx.used, "out": u.get("outputTokens") or 0, "exact": bool(u),
                       "speed": 0, "cut": r.get("stopReason") == "max_tokens"})
        if stop.is_set() or r.get("stopReason") == "cancelled":
            raise Stopped("Stopped.")
        self._given = before + [last.id]

    def heard(self, ident: int) -> None:
        """The answer just given was stored as this message."""
        if self._given is not None:
            self._given.append(ident)

    def close(self) -> None:
        p, self.p, self._given = self.p, None, None
        if p:
            for sig, wait in ((signal.SIGTERM, 2), (signal.SIGKILL, 2)):
                try:
                    os.killpg(p.pid, sig)
                    p.wait(wait)
                    break
                except (ProcessLookupError, PermissionError):
                    break
                except subprocess.TimeoutExpired:
                    continue
        if self.own:                                        # Goose's own copy of what was said, and its logs
            for d in ("data", "state"):
                shutil.rmtree(self.root / d, ignore_errors=True)
