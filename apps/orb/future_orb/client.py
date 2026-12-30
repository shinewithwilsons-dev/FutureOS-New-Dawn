# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Ultron's engine: Goose, run locally. With the offline model nothing leaves this computer."""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid

from . import aiconfig, commands, music

GOOSE = os.environ.get("FUTURE_ORB_GOOSE", "goose")
OLLAMA = os.environ.get("FUTURE_ORB_OLLAMA", "http://127.0.0.1:11434")
LOADING = ("The offline AI is still loading. On a slower PC this can take a few minutes, "
           "and it keeps going in the background. Please ask again in a little while.")
NOT_INSTALLED = "Ultron's AI engine (Goose) isn't installed on this PC."
PERSONA = ("You are Ultron, the assistant built into FutureOS New Dawn, a Linux operating system. Answer briefly and "
           "plainly, in British English. If the user wants you to click or type on screen, use the future-pilot "
           "tools: the user approves every action in a box first.")
LOCKED = " You can't run commands or change files on this PC."
UNLOCKED = (" You may run commands and edit files when the user asks. Never delete or overwrite the user's files, "
            "change passwords, or use sudo without the user saying so in this conversation.")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
THINK = re.compile(r"<think>.*?(</think>|$)", re.S)
# The lighter model answers straight from Ollama, without Goose: Goose's long instructions and tool list take
# many minutes to read on a 4 GB PC with no graphics card (0.6.3 test: no answer after 15 minutes).
DIRECT_PERSONA = ("You are Ultron, the assistant built into FutureOS New Dawn, a Linux operating system. Answer briefly "
                  "and plainly, in British English, in a few sentences. You can't click, type, run commands or "
                  "change files on this PC.")
DIRECT_OPTIONS = {"num_ctx": 2048, "num_predict": 512, "temperature": 0.4}
DIRECT_HISTORY = 6          # earlier messages sent along, so short follow-ups still make sense


# Added when the question was spoken and the answer will be read aloud
SPOKEN = (" The user is talking to you by voice and will hear your answer: reply in one to three short sentences, "
          "with no lists, code or symbols. Their words came through speech recognition, so if something looks "
          "misheard, say what you understood.")
SPOKEN_UNLOCKED = (" Before running a command or changing a file, say what you are about to do and wait for the "
                   "user to say yes.")


class UltronError(Exception):
    pass


class Cancelled(UltronError):
    """The user stopped this answer. Nothing to report."""


class _ThinkFilter:
    """Passes streamed text on without the model's <think>…</think> part, even when a tag is split in two."""

    def __init__(self, out) -> None:
        self.out, self.buf, self.inside = out, "", False

    def feed(self, text: str, last: bool = False) -> None:
        self.buf += text
        while True:
            tag = "</think>" if self.inside else "<think>"
            i = self.buf.find(tag)
            if i >= 0:
                keep, self.buf = self.buf[:i], self.buf[i + len(tag):]
                if keep and not self.inside:
                    self.out(keep)
                self.inside = not self.inside
                continue
            hold = 0 if last else next((n for n in range(len(tag) - 1, 0, -1) if self.buf.endswith(tag[:n])), 0)
            keep, self.buf = self.buf[:len(self.buf) - hold], self.buf[len(self.buf) - hold:]
            if keep and not self.inside:
                self.out(keep)
            return


def _local_only(url: str) -> str:
    host = urllib.request.urlparse(url).hostname
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise UltronError("Future Orb only talks to an assistant on this computer")
    return url


class UltronClient:
    """Ultron's answers come from Goose (`goose run`), with the offline model through Ollama or an online
    provider the user set up in Goose. Each conversation is one named Goose session, so Goose keeps the history."""

    def __init__(self, timeout: float = 300.0, ollama: str = OLLAMA, goose: str = GOOSE) -> None:
        self.ollama = _local_only(ollama.rstrip("/"))
        self.goose = goose
        self.timeout = timeout
        self.messages: list[dict[str, str]] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._goose: subprocess.Popen | None = None
        self.reset()
        # Bypass any proxy: Ollama is a loopback call.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def healthy(self) -> bool:
        return shutil.which(self.goose) is not None

    # ----- the offline model (Ollama), loaded ahead of the first question -----
    def _get(self, path: str, timeout: float = 3) -> dict:
        with self._opener.open(self.ollama + path, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")

    def installed_models(self) -> list[str]:
        try:
            models = self._get("/api/tags").get("models") or []
        except (urllib.error.URLError, OSError, ValueError):
            return []
        return [str(m.get("name")) for m in models if m.get("name")]

    def local_model(self) -> str | None:
        """The offline model this PC should use (see aiconfig), or None when the offline AI is off."""
        installed = self.installed_models()
        return aiconfig.current(installed) if installed else None

    def model_loaded(self) -> bool:
        try:
            return bool(self._get("/api/ps").get("models"))
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def warm(self, keep_alive: str = "30m", timeout: float = 3600.0) -> bool:
        """Load the offline model with no time limit worth hitting. Ollama gives up a load when the
        caller hangs up, so a short wait (Ultron's own) never finishes on a slow PC; this one does."""
        model = self.local_model()
        if not model:
            return False
        if self.model_loaded():
            return True
        body = json.dumps({"model": model, "keep_alive": keep_alive}).encode()   # no prompt = load only
        req = urllib.request.Request(self.ollama + "/api/generate", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout) as r:
                r.read()
            return True
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def pull(self, model: str, progress=None, timeout: float = 7200.0) -> bool:
        """Download a model through Ollama. progress(fraction 0..1, status) is called as it goes."""
        body = json.dumps({"model": model, "stream": True}).encode()
        req = urllib.request.Request(self.ollama + "/api/pull", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        ok = False
        try:
            with self._opener.open(req, timeout=timeout) as r:
                for line in r:
                    try:
                        msg = json.loads(line.decode() or "{}")
                    except ValueError:
                        continue
                    if msg.get("error"):
                        raise UltronError(str(msg["error"]))
                    total, done = msg.get("total") or 0, msg.get("completed") or 0
                    if progress:
                        progress(done / total if total else 0.0, str(msg.get("status", "")))
                    ok = ok or msg.get("status") == "success"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise UltronError(f"The download stopped: {exc}") from exc
        return ok

    def remove_model(self, model: str) -> bool:
        req = urllib.request.Request(self.ollama + "/api/delete", data=json.dumps({"model": model}).encode(),
                                     method="DELETE", headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=60) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _loading(self) -> bool:
        return self.local_model() is not None and not self.model_loaded()

    def _offline_off(self) -> bool:
        return bool(self.installed_models()) and self.local_model() is None

    # ----- asking -----
    def cancel(self) -> None:
        """Stop the answer being worked on, from any thread. ask() then raises Cancelled."""
        with self._lock:
            self._stop.set()
            if self._goose is not None:
                self._kill(self._goose)
            sock = self._conn.sock if self._conn is not None else None
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)      # wakes the read; Ollama stops when we hang up
                except OSError:
                    pass

    @staticmethod
    def _kill(p: subprocess.Popen) -> None:
        """Goose and whatever it started (Future Pilot, a command)."""
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def _command(self, text: str, spoken: bool = False) -> list[str]:
        full = aiconfig.unlocked(aiconfig.current())
        persona = PERSONA + (UNLOCKED if full else LOCKED)
        if spoken:
            persona += SPOKEN + (SPOKEN_UNLOCKED if full else "")
        cmd = [self.goose, "run", "--quiet", "--name", self.conversation_id, "--max-turns", "8",
               "--system", persona, "--text", text]
        if self.messages:
            cmd.insert(2, "--resume")
        return cmd

    def direct(self) -> bool:
        """True when the lighter offline model should answer straight from Ollama (no Goose, no tools)."""
        if not aiconfig.managed_goose():
            return False                 # the user set Goose up themselves (an online AI, say): keep using it
        model = aiconfig.current()
        return model is not None and not aiconfig.capable(model)

    def _ask_direct(self, text: str, on_text=None, spoken: bool = False) -> str:
        model = self.local_model() or aiconfig.current()
        if not model:
            raise UltronError(aiconfig.off_hint())
        msgs = [{"role": "system", "content": DIRECT_PERSONA + (SPOKEN if spoken else "")}] + \
            self.messages[-DIRECT_HISTORY:] + [{"role": "user", "content": text}]
        body = json.dumps({"model": model, "messages": msgs, "stream": True, "think": False,
                           "keep_alive": "30m", "options": DIRECT_OPTIONS}).encode()
        parts: list[str] = []
        show = _ThinkFilter(on_text or (lambda _t: None))
        deadline = time.monotonic() + self.timeout
        # A plain loopback connection (never a proxy) that cancel() can hang up on.
        # The timeout is per chunk: a loading model may be slow to start, then words arrive steadily.
        url = urllib.request.urlparse(self.ollama)
        conn = http.client.HTTPConnection(url.hostname, url.port or 80, timeout=min(self.timeout, 600))
        try:
            conn.connect()
            with self._lock:
                self._conn = conn
            if self._stop.is_set():
                raise Cancelled("Stopped.")
            conn.request("POST", url.path + "/api/chat", body, {"Content-Type": "application/json"})
            r = conn.getresponse()
            if r.status != 200:
                raise OSError(f"HTTP {r.status}")
            for line in r:
                try:
                    msg = json.loads(line.decode() or "{}")
                except ValueError:
                    continue
                if msg.get("error"):
                    raise UltronError(f"Ultron had a problem answering. ({msg['error']})")
                part = (msg.get("message") or {}).get("content") or ""
                parts.append(part)
                show.feed(part)
                if msg.get("done") or self._stop.is_set():
                    break
                if time.monotonic() > deadline:
                    parts.append(" …")
                    break
        except (OSError, http.client.HTTPException) as exc:
            if self._stop.is_set():
                raise Cancelled("Stopped.") from exc
            if self._loading():
                raise UltronError(LOADING) from exc
            raise UltronError("Ultron took too long to answer. The offline AI is slow on a PC with less than "
                              "6 GB of memory. Try a shorter question or close some apps.") from exc
        finally:
            with self._lock:
                self._conn = None
            conn.close()
        if self._stop.is_set():
            raise Cancelled("Stopped.")
        show.feed("", last=True)
        reply = THINK.sub("", "".join(parts)).strip()
        if not reply:
            raise UltronError("Ultron had a problem answering. Please try again.")
        self.messages.append({"role": "user", "content": text})
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def _run_goose(self, cmd: list[str], env: dict, on_text=None) -> tuple[int, str, str]:
        """Run Goose, passing its answer on line by line as it is written. (exit code, answer, errors)"""
        with self._lock:
            if self._stop.is_set():
                raise Cancelled("Stopped.")
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, errors="replace", env=env, start_new_session=True)
            self._goose = p
        late = threading.Event()

        def give_up() -> None:
            late.set()
            self._kill(p)
        timer = threading.Timer(self.timeout, give_up)
        timer.start()
        errors: list[str] = []
        reader = threading.Thread(target=lambda: errors.append(p.stderr.read()), daemon=True)
        reader.start()
        lines: list[str] = []
        show = _ThinkFilter(on_text or (lambda _t: None))
        try:
            for line in p.stdout:
                lines.append(line)
                show.feed(ANSI.sub("", line))
            code = p.wait()
        finally:
            timer.cancel()
            with self._lock:
                self._goose = None
        reader.join(2)
        if self._stop.is_set():
            raise Cancelled("Stopped.")
        if late.is_set():
            raise subprocess.TimeoutExpired(cmd, self.timeout)
        show.feed("", last=True)
        return code, "".join(lines), "".join(errors)

    def ask(self, text: str, on_text=None, spoken: bool = False) -> str:
        """Ultron's answer. on_text(piece) is called as the words arrive; spoken=True asks for a short answer
        that sounds right read aloud."""
        self._stop.clear()
        said = commands.handle(text)         # "turn it up", "open the browser": done at once, without the AI
        if said is None:                     # "play something relaxing", "pause", "what's playing?"
            said = music.handle(commands.tidy(text) if spoken else text)
        if said is not None:
            return said
        if aiconfig.managed_goose() and aiconfig.current() is None:
            raise UltronError(aiconfig.off_hint())       # offline AI off and no online AI set up in Goose
        if self.direct():
            return self._ask_direct(text, on_text, spoken)
        env = {**os.environ, "OLLAMA_HOST": self.ollama, "NO_COLOR": "1", "GOOSE_CLI_THEME": "ansi",
               "GOOSE_TELEMETRY_OFF": "1"}
        try:
            code, out, err = self._run_goose(self._command(text, spoken), env, on_text)
        except Cancelled:
            if not self.messages:            # a half-made first session: start the next one under a new name
                self.conversation_id = f"orb-{uuid.uuid4().hex[:12]}"
            raise
        except FileNotFoundError as exc:
            raise UltronError(NOT_INSTALLED) from exc
        except subprocess.TimeoutExpired as exc:
            raise UltronError(LOADING if self._loading() else
                              "Ultron took too long to answer. Please try again." if aiconfig.big_enough() else
                              "Ultron took too long to answer. The offline AI is slow on a PC with less than "
                              "6 GB of memory. Try a shorter question, close some apps, or add an online AI "
                              "key (see the user manual, section 6).") from exc
        reply = THINK.sub("", ANSI.sub("", out)).strip()
        if (code != 0 or not reply) and not self.messages:
            # the failed first run may have left a half-made session under this name: start the next one fresh
            self.conversation_id = f"orb-{uuid.uuid4().hex[:12]}"
        if code != 0 or not reply:
            if self._loading():
                raise UltronError(LOADING)
            if self._offline_off():
                raise UltronError(aiconfig.off_hint())
            detail = ANSI.sub("", (err or out).strip())[-200:]
            raise UltronError("Ultron had a problem answering." + (f" ({detail})" if detail else ""))
        self.messages.append({"role": "user", "content": text})
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    def reset(self) -> None:
        self.messages = []
        self.conversation_id = f"orb-{uuid.uuid4().hex[:12]}"
