# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from future_orb import aiconfig, commands, talk, voice, voiceconf
from future_orb.client import Cancelled, UltronClient, _ThinkFilter
from future_orb.speech import LONGEST, Sentences, clean


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "sys"))
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 4.0)
    aiconfig.set_mode("on")
    return tmp_path


# ----- what is said -----
def feed(text, size=3):
    s, out = Sentences(), []
    for i in range(0, len(text), size):
        out += s.feed(text[i:i + size])
    return out + s.finish()


def test_sentences_as_they_arrive():
    s = Sentences()
    assert s.feed("Paris is the cap") == [] and s.feed("ital. It") == ["Paris is the capital."]
    assert s.finish() == ["It"]
    for size in (1, 3, 50):
        assert feed("Use a tool, e.g. a file. It is 3.5 GB! Done?", size) == \
            ["Use a tool, e.g. a file.", "It is 3.5 GB!", "Done?"]
        assert feed("Do this:\n1. Open **Files**\n2. Click `Copy`\n", size) == \
            ["Do this:", "1. Open Files", "2. Click Copy"]
        assert feed("Try this:\n```\nrm -rf x. y\n```\nThat's it.", size) == \
            ["Try this:", "I've put the details on screen.", "That's it."]
    assert feed("...\n\n---\n") == []
    long = feed("word " * 100)
    assert len(long) > 1 and all(len(x) <= LONGEST for x in long) and " ".join(long).split() == ["word"] * 100


def test_clean():
    assert clean("# Hello *there* 😀 [docs](https://a.b/c) https://x.y") == "Hello there docs the link on screen"
    assert clean("my_file_name is __big__") == "my_file_name is big"


def test_think_filter():
    for size in (1, 4, 100):
        out = []
        f = _ThinkFilter(out.append)
        text = "<think>hmm. a < b</think>Yes, a <b> tag."
        for i in range(0, len(text), size):
            f.feed(text[i:i + size])
        f.feed("", last=True)
        assert "".join(out) == "Yes, a <b> tag."


# ----- commands -----
def desktop(folder: Path, file: str, name: str, cmd: str, extra=""):
    d = folder / "applications"
    d.mkdir(parents=True, exist_ok=True)
    (d / file).write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={cmd}\n{extra}\n"
                          "[Desktop Action new]\nName=Other\nExec=wrong\n")


def test_commands(home):
    p = commands.parse
    assert p("Turn the volume down to 30%.") == ("volume", 30) == p("Hey Ultron, set the volume to thirty percent")
    assert p("volume 55") == ("volume", 55) and p("Set volume to seventy-five per cent.") == ("volume", 75)
    assert p("turn it up please") == ("step", 10) and p("Can you turn the volume down a bit?") == ("step", -10)
    assert p("Mute.") == ("mute", True) and p("unmute the sound") == ("mute", False)
    assert p("What time is it") == ("time", None) and p("Actually, what day is it today?") == ("date", None)
    assert p("Lock the screen.") == ("lock", None)
    for ai in ("What is the volume of a sphere?", "Volume of a cube", "What time is it in Tokyo?", "open the pod bay doors",
               "How do I lock the screen?", "Tell me about Ultron", "turn the heating down to 20", "okay"):
        assert p(ai) is None, ai


def test_open_apps(home):
    desktop(home / "sys", "future-browser.desktop", "Future Browser", "future-browser %U")
    desktop(home / "sys", "htop.desktop", "Htop", "htop", "Terminal=true")
    desktop(home / "sys", "hid.desktop", "Hidden Thing", "x", "NoDisplay=true")
    for said in ("Open the browser.", "Could you please open Future Browser?", "launch my web browser", "start browser app", "open a browser"):
        what, app = commands.parse(said)
        assert what == "open" and commands.app_command(app) == ["future-browser"], said
    assert commands.app_command(commands.find_app("htop")) == ["konsole", "-e", "htop"]
    assert commands.parse("open hidden thing") is None and commands.parse("open brow") is None
    desktop(home / "data", "future-browser.desktop", "Future Browser", "mine")       # the user's own entry wins
    assert commands.app_command(commands.find_app("browser")) == ["mine"]


def test_goodbye():
    for t in ("Goodbye.", "That's all, thank you.", "Bye Ultron!", "No thanks.", "Ultron, stop listening", "Okay, bye."):
        assert commands.goodbye(t), t
    for t in ("stop", "Stop the music", "How do I say goodbye in French?", "that's all I know, tell me more", "thank you"):
        assert not commands.goodbye(t), t


# ----- settings -----
def test_settings(home, monkeypatch):
    root = home / "voice"
    monkeypatch.setenv("FUTURE_VOICE_DIR", str(root))
    assert voiceconf.enabled() and not voiceconf.available()
    (root / "voices" / "norman").mkdir(parents=True)
    (root / "voices" / "norman" / "tokens.txt").write_text("")
    assert voiceconf.voice() == "norman"                    # the default isn't installed
    assert voiceconf.set_voice("norman") and not voiceconf.set_voice("../../x")
    voiceconf.set_enabled(False)
    assert not voiceconf.enabled() and json.loads(voiceconf.settings_file().read_text()) == {"voice": "norman", "on": False}


# ----- stopping an answer -----
class SlowOllama(BaseHTTPRequestHandler):
    asked = threading.Event()

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"models": [{"name": "qwen3:0.6b"}]}')

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
        SlowOllama.system = q[0]["content"]
        SlowOllama.asked.set()
        if q[-1]["content"] == "slow":
            time.sleep(3)
        self.send_response(200)
        self.end_headers()
        try:
            for w in ("Hello ", "there. ", "Bye."):
                self.wfile.write((json.dumps({"message": {"content": w}}) + "\n").encode())
            self.wfile.write(b'{"done": true}\n')
        except OSError:
            pass                                            # cancelled: the Orb hung up


@pytest.fixture
def ollama():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), SlowOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    SlowOllama.asked.clear()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def cancel_soon(c, ready):
    def go():
        ready()
        time.sleep(0.2)
        c.cancel()
    threading.Thread(target=go, daemon=True).start()


def test_stream_and_cancel_direct(ollama):
    c, got = UltronClient(ollama=ollama), []
    assert c.ask("hi", got.append, spoken=True) == "Hello there. Bye." and "".join(got) == "Hello there. Bye."
    assert "by voice" in SlowOllama.system
    SlowOllama.asked.clear()
    cancel_soon(c, SlowOllama.asked.wait)
    t = time.monotonic()
    with pytest.raises(Cancelled):
        c.ask("slow")
    assert time.monotonic() - t < 2 and len(c.messages) == 2
    c.ask("again")                                          # and it still works afterwards
    assert "by voice" not in SlowOllama.system


def test_stream_and_cancel_goose(home, monkeypatch):
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 8.0)
    pid = home / "child"
    g = home / "goose"
    g.write_text(f"#!{sys.executable}\nimport subprocess, sys, time\n"
                 "text = sys.argv[sys.argv.index('--text') + 1]\nprint('One.', flush=True)\n"
                 f"if text == 'slow':\n    c = subprocess.Popen(['sleep', '30']); open({str(pid)!r}, 'w').write(str(c.pid)); c.wait()\n"
                 "print('Two.' if 'wait for the user to say yes' in ' '.join(sys.argv) else 'Typed.')\n")
    g.chmod(0o755)
    c, got = UltronClient(goose=str(g), ollama="http://127.0.0.1:9"), []
    assert c.ask("hi", got.append, spoken=True) == "One.\nTwo." and got == ["One.\n", "Two.\n"]
    assert c.ask("hi") == "One.\nTyped."
    cancel_soon(c, lambda: [time.sleep(0.05) for _ in range(100) if not (pid.exists() and pid.read_text())])
    with pytest.raises(Cancelled):
        c.ask("slow")
    time.sleep(0.2)
    stat = Path(f"/proc/{pid.read_text()}/stat")
    assert not stat.exists() or stat.read_text().split()[2] == "Z"      # what Goose started has gone too


# ----- a conversation, with a pretend speech engine -----
FAKE = """
import json, sys
def out(**e): print(json.dumps(e), flush=True)
heard = {heard!r}
out(event="ready")
for line in sys.stdin:
    m = json.loads(line); print(line.strip(), file=open({log!r}, "a"))
    if m["cmd"] == "quit": break
    if m["cmd"] == "say": out(event="speaking", turn=m["turn"], text=m["text"])
    if m["cmd"] == "listen":
        out(event="listening", turn=m["turn"])
        if not heard: out(event="silence", turn=m["turn"], muted=False)
        elif heard[0] == "crash": sys.exit(3)
        else: out(event="hearing", turn=m["turn"]); out(event="heard", turn=m["turn"], text=heard.pop(0))
"""


@pytest.fixture
def panel(home, monkeypatch, ollama):
    from PySide6.QtWidgets import QApplication
    from future_orb import app as A, talk
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(voiceconf, "installed", lambda: True)
    monkeypatch.setattr(talk, "free_mb", lambda: 4000)
    log = home / "engine.log"
    made = []

    def make(heard):
        monkeypatch.setattr(talk, "engine_command", lambda: [sys.executable, "-c", FAKE.format(heard=heard, log=str(log))])
        p = A.Panel(UltronClient(ollama=ollama))
        p.states = []
        p.talk.state.connect(p.states.append)
        p.show()
        made.append(p)

        def until(cond, secs=10):
            end = time.monotonic() + secs
            while not cond() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            assert cond(), (p.states, p.log.toPlainText())
        p.until = until
        p.sent = lambda: [json.loads(x) for x in log.read_text().splitlines()]
        return p
    yield make
    for p in made:
        p.shut_down()
        p.close()


def test_conversation(panel):
    p = panel(["hello there", "That's all, thanks."])
    p.press_talk()
    p.until(lambda: p.states[-1:] == ["off"])
    assert p.states == ["starting", "listening", "hearing", "thinking", "speaking", "listening", "hearing", "off"]
    assert [m["text"] for m in p.sent() if m["cmd"] == "say"] == ["Hello there.", "Bye."]
    assert "hello there" in p.log.toPlainText() and p.log.toPlainText().count("Hello there. Bye.") == 1
    assert p.talk_button.text() == "Talk" and p.status.isHidden()


def test_silence_ends_it_and_crash_is_explained(panel):
    p = panel([])
    p.press_talk()
    p.until(lambda: p.states[-1:] == ["off"])
    assert "stopped listening" in p.log.toPlainText()
    p = panel(["crash"])
    p.press_talk()
    p.until(lambda: p.states[-1:] == ["off"])
    assert "stopped unexpectedly" in p.log.toPlainText()


def test_stop_while_thinking_and_hide(panel):
    p = panel(["slow"])
    p.press_talk()
    p.until(lambda: p.talk.now == "thinking" and p._thread is not None and SlowOllama.asked.is_set())
    p.hide()                                                # Esc
    assert not p.talk.on and p.states[-1] == "off"
    p.until(lambda: p._thread is None, 2)                    # the AI was told to stop
    assert "Problem" not in p.log.toPlainText()


def test_off_and_low_memory(panel, monkeypatch):
    from future_orb import talk
    p = panel([])
    monkeypatch.setattr(talk, "free_mb", lambda: 100)
    p.press_talk()
    assert not p.talk.on and "enough free memory" in p.log.toPlainText()
    voiceconf.set_enabled(False)
    p.press_talk()
    assert not p.talk.on and "Voice is turned off" in p.log.toPlainText() and p.talk_button.isHidden()


# ----- one conversation at a time -----
def test_only_one_talks_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    hold = "from future_orb.voice import only_one; import time; place = only_one(); assert place; print('ok', flush=True); time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", hold], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "ok\n"
        assert voice.only_one(0.2) is None
        r = subprocess.run([sys.executable, "-m", "future_orb.voice", "serve"], input="", capture_output=True, text=True)
        assert json.loads(r.stdout)["text"] == voice.BUSY and r.returncode == 1      # said before loading the models
    finally:
        p.kill()                                            # even a crash gives the place back
        p.wait()
    place = voice.only_one(0.2)
    assert place
    place.close()


def test_second_conversation_is_told_why(home, monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(home))
    monkeypatch.setattr(talk, "free_mb", lambda: 9999)
    place, notes, c = voice.only_one(0), [], talk.Conversation()
    c.note.connect(notes.append)
    c.start()
    end = time.monotonic() + 15
    while not notes and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    c.shut_down()
    place.close()
    assert notes == [voice.BUSY] and c.now == "off"


# ----- the real engine, where the speech files are installed -----
@pytest.mark.skipif(not voiceconf.installed(), reason="speech files not installed (set FUTURE_VOICE_DIR)")
def test_real_engine_hears_itself(home, monkeypatch):
    import subprocess
    import numpy as np
    from future_orb.voice import Models
    rate, pcm = Models().speak("Open the browser and turn the volume down.")
    x = np.frombuffer(pcm, "<i2").astype("float32")
    n = int(len(x) * 16000 / rate)
    x16 = np.interp(np.arange(n) * rate / 16000, np.arange(len(x)), x).astype("<i2")
    clip = home / "q.raw"
    clip.write_bytes(b"\0\0" * 8000 + x16.tobytes() + b"\0\0" * 24000)
    env = {**os.environ, "FUTURE_VOICE_RECORD": f"cat {clip}", "FUTURE_VOICE_PLAY": f"tee -a {home}/played"}
    e = subprocess.Popen([sys.executable, "-m", "future_orb.voice", "serve"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, env=env)
    e.stdin.write('{"cmd": "say", "text": "Hello.", "turn": 1}\n{"cmd": "listen", "turn": 1}\n')
    e.stdin.flush()
    seen = []
    for line in e.stdout:
        seen.append(json.loads(line))
        if seen[-1]["event"] in ("heard", "silence", "error"):
            break
    e.stdin.write('{"cmd": "quit"}\n')
    e.stdin.close()
    assert e.wait(5) == 0
    order = [m["event"] for m in seen if m["event"] != "level"]
    assert order == ["ready", "speaking", "listening", "hearing", "heard"]
    said = seen[-1]["text"].lower()                         # the voice varies a little each time ("a browser")
    assert "turn the volume down" in said
    assert (home / "played").stat().st_size > 10000
