# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Preview, export, voice and reading aloud."""
import http.server
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

if QApplication.instance() is None:
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
if hasattr(os, "getuid") and os.getuid() == 0:
    os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"                            # tests run as root; the app never does

from future_chat import aloud_codes, app as A, approve, export, speech
from test_app import ANSWER, ask, qapp, shot, until, win                     # noqa: F401 - fixtures


def test_preview_of_a_page_is_closed_off(win, tmp_path):                      # noqa: F811
    pytest.importorskip("PySide6.QtWebEngineWidgets")
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    u = f"http://127.0.0.1:{s.server_port}"
    page = f"""<html><body style="font-family:sans-serif;padding:30px"><h1>Tea timer</h1><button>Start</button>
      <img src="{u}/img"><iframe src="file://{secret}"></iframe><script>
      let r = []; let n = 0; const end = x => {{ r.push(x); if (++n == 3) document.title = JSON.stringify(r) }};
      fetch("{u}/fetch").then(() => end("web!")).catch(() => end("no"));
      fetch("file://{secret}").then(x => x.text()).then(t => end(t)).catch(() => end("no"));
      try {{ const w = new WebSocket("ws://127.0.0.1:{s.server_port}/ws"); w.onopen = () => end("ws!"); w.onerror = () => end("no") }}
      catch (e) {{ end("no") }}
      window.open("{u}/popup"); new Image().src = "{u}/img2"; navigator.sendBeacon("{u}/beacon", "x");
      setTimeout(() => location.href = "{u}/go", 300)</script></body></html>"""
    win.preview(page, "html")
    v = win.side_view
    assert v.web is not None and v.isVisible()
    until(lambda: v.web.page().title().startswith("["), 25)
    assert json.loads(v.web.page().title()) == ["no", "no", "no"]
    end = time.time() + 1.5
    while time.time() < end:
        QApplication.processEvents()
    assert not [h for h in hits if h != "/ws"], hits
    print("websocket reached:", hits)
    assert not hits
    shot(win, "chat-preview")
    s.shutdown()


def test_preview_of_text_and_files(win, tmp_path, monkeypatch):               # noqa: F811
    win.preview("# Hi\n\n- one", "markdown")
    v = win.side_view
    assert v.stack.currentWidget() is v.notes and v.look.isChecked()
    v.code.click()
    assert v.words.toPlainText() == "# Hi\n\n- one"
    to = tmp_path / "out.md"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(to), ""))
    v._save()
    assert to.read_text() == "# Hi\n\n- one" and str(to) in win.notice.text()
    win.toggle_context()
    assert v.isHidden()
    f = tmp_path / "a.py"
    f.write_text("print(1)")
    win.open_attached({"name": "a.py", "path": str(f)})
    assert v.words.toPlainText() == "print(1)" and v.look.isHidden() and not v.open_.isHidden() and win.panel.isHidden()


def test_export(win, tmp_path, monkeypatch):                                  # noqa: F811
    ask(win, "How do I <remove> duplicates?")
    files = iter([tmp_path / "c.md", tmp_path / "c.pdf", "/nowhere/x.pdf"])
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(next(files)), ""))
    for _ in range(2):
        win.export_chat(win.chat)
    md = (tmp_path / "c.md").read_text()
    assert md.startswith("# How do I <remove> duplicates?") and ANSWER in md and "## Ultron" in md
    pdf = subprocess.run(["pdftotext", "-layout", str(tmp_path / "c.pdf"), "-"], capture_output=True, text=True).stdout
    for want in ("How do I <remove> duplicates?", "Three ways to do it", "seen = set()", "Keeps order", "Ultron"):
        assert want in pdf, pdf
    out = os.environ.get("FAN_PICTURES")
    if out:
        subprocess.run(["pdftoppm", "-r", "70", "-png", "-singlefile", str(tmp_path / "c.pdf"), out + "/chat-pdf"], check=False)
    win.export_chat(win.chat)
    assert "couldn't be saved" in win.notice.text()


def test_long_export_has_pages(qapp, tmp_path):                               # noqa: F811
    from future_chat.store import Message
    export.save("Long", [Message(i, 1, None, "assistant", ANSWER, created=1) for i in range(12)], str(tmp_path / "l.pdf"))
    t = subprocess.run(["pdftotext", str(tmp_path / "l.pdf"), "-"], capture_output=True, text=True).stdout
    pages = t.count("\f")
    # Qt draws a line that touches a page's edge on both pages and clips one copy away: it can't be seen, but pdftotext finds it
    assert pages >= 4 and 12 <= t.count("Three ways to do it") < 12 + pages


FAKE_VOICE = """import json, sys
print(json.dumps({"event": "ready"}), flush=True)
n = 0
for line in sys.stdin:
    m = json.loads(line)
    print(line.strip(), file=open(sys.argv[1], "a"))
    if m["cmd"] == "quit":
        break
    if m["cmd"] == "listen":
        n += 1
        print(json.dumps({"event": "listening", "turn": m["turn"]}), flush=True)
        if n == 1:
            print(json.dumps({"event": "heard", "turn": m["turn"], "text": "What is btrfs?"}), flush=True)
    if m["cmd"] == "say":
        print(json.dumps({"event": "speaking", "turn": m["turn"], "text": m["text"]}), flush=True)
"""


@pytest.fixture
def voice(win, tmp_path, monkeypatch):                                        # noqa: F811
    from future_orb import talk
    f, log = tmp_path / "v.py", tmp_path / "said"
    f.write_text(FAKE_VOICE)
    log.write_text("")
    monkeypatch.setattr(talk, "engine_command", lambda: [sys.executable, str(f), str(log)])
    monkeypatch.setattr(talk, "free_mb", lambda *a: 9999)
    win._speech = True
    return lambda: [json.loads(x) for x in log.read_text().splitlines()]


def test_talking(win, voice):                                                 # noqa: F811
    win.fake.script = lambda ctx, emit, stop, think: [emit("text", t) for t in ("It is a file ", "system. It keeps", " snapshots.")]
    win.press_talk()
    until(lambda: sum(m["cmd"] == "listen" for m in voice()) == 2, 15)
    assert [m["text"] for m in voice() if m["cmd"] == "say"] == ["It is a file system.", "It keeps snapshots."]
    assert win.path[0].text == "What is btrfs?" and A.SPOKEN in win.fake.asked[0][0].system
    win.box.setPlainText("typed now")
    win.send()
    assert not win.talking() and win.talk_button.text() == "Talk"
    until(lambda: not win.job)
    assert A.SPOKEN not in win.fake.asked[1][0].system


def test_talk_says_when_it_needs_permission_and_passes_on_notes(win, voice):  # noqa: F811
    def script(ctx, emit, stop, think):
        r = approve.Rules("/tmp").describe("1", "shell", {"command": "ls"})
        emit("action", {"id": "1", "kind": "run", "title": r.title, "detail": r.detail, "state": "waiting"})
        emit("ask", r)
        r.wait(stop)
        emit("text", "Done.")
    win.fake.script = script
    win.press_talk()
    until(lambda: any("permission" in m.get("text", "") for m in voice()), 15)
    win.stop()
    until(lambda: not win.job)
    win.talk.note.emit("Ultron is already talking with you in another window.")
    assert "another window" in win.notice.text()


def test_reading_aloud(win, tmp_path, monkeypatch):                           # noqa: F811
    from future_orb import talk
    out = tmp_path / "read"
    code = f"import sys, time; open({str(out)!r}, 'w').write(sys.stdin.read()); time.sleep(float(sys.argv[1])); sys.exit(int(sys.argv[2]))"
    monkeypatch.setattr(talk, "free_mb", lambda *a: 9999)
    win._speech = True
    ask(win, "hello")
    v = win.views[win.path[-1].id]
    assert not v.speak.isHidden()
    monkeypatch.setattr(speech.Aloud, "command", staticmethod(lambda: [sys.executable, "-c", code, "20", "0"]))
    v.speak.click()
    until(lambda: out.exists() and out.read_text() == ANSWER)
    assert v.speak.text() == "Stop reading"
    v.speak.click()
    assert v.speak.text() == "Read aloud" and win.aloud._p is None
    monkeypatch.setattr(speech.Aloud, "command", staticmethod(lambda: [sys.executable, "-c", code, "0", str(aloud_codes.TAKEN)]))
    v.speak.click()
    until(lambda: "another window" in win.notice.text())
    monkeypatch.setattr(talk, "free_mb", lambda *a: 100)
    v.speak.click()
    assert "enough free memory" in win.notice.text()


def test_real_reading_aloud(tmp_path):
    """The real voice, with the sound going to a file instead of the speakers."""
    if not speech.available():
        pytest.skip("no speech files here")
    (tmp_path / "pacat").write_text(f"#!/bin/sh\nexec cat > {tmp_path}/sound\n")
    (tmp_path / "pacat").chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "XDG_RUNTIME_DIR": str(tmp_path)}
    t = time.time()
    r = subprocess.run([sys.executable, "-m", "future_chat.aloud"], input="Hello **there**. This is Ultron.\n```py\nx=1\n```", text=True, env=env,
                       capture_output=True, timeout=60)
    size = (tmp_path / "sound").stat().st_size
    print(f"{size / 2 / 22050:.1f} s of speech made in {time.time() - t:.1f} s")
    assert r.returncode == 0, r.stderr
    assert size > 22050 * 2 * 2
