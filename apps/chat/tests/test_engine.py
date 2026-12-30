# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from future_chat import approve, context, engine, store, undo


@pytest.fixture
def db():
    return store.Store(":memory:")


def talk(db, *words, **kw):
    """A chat with these messages, user first."""
    c, last = db.add_chat(), None
    for n, w in enumerate(words):
        last = db.add(c, "assistant" if n % 2 else "user", w, last and last.id)
    return c, last


# ---- history and branches
def test_branches_keep_everything(db):
    c, a1 = talk(db, "first", "answer one")
    q = db.path(a1.id)[0]
    q2 = db.add(c, "user", "first, edited", None)
    a2 = db.add(c, "assistant", "answer two", q2.id)
    assert db.versions(q.id) == [q.id, q2.id]
    assert [m.text for m in db.path(db.chat(c)["leaf"])] == ["first, edited", "answer two"]
    a3 = db.add(c, "assistant", "another answer", q2.id)
    assert db.versions(a2.id) == [a2.id, a3.id]
    assert db.look_at(q.id) == a1.id and db.chat(c)["leaf"] == a1.id
    assert [m.text for m in db.path(a1.id)] == ["first", "answer one"]


def test_versions_dont_mix_chats(db):
    c1, a = talk(db, "one")
    talk(db, "two")
    assert db.versions(a.id) == [a.id]


def test_search_pin_rename_delete(db):
    c1, _ = talk(db, "How do I bake sourdough?", "Use a starter")
    c2, _ = talk(db, "Fix my 100% broken script")
    db.rename(c1, "Bread")
    assert [c["id"] for c in db.chats("start")] == [c1]
    assert [c["id"] for c in db.chats("bread")] == [c1]
    assert [c["id"] for c in db.chats('100% "')] == [c2]
    assert db.chats('" OR *') == [] and db.chats("%") == []
    db.set_chat(c1, pinned=1)
    assert db.chats()[0]["id"] == c1
    db.delete_chat(c1)
    assert db.chats("starter") == [] and len(db.chats()) == 1
    assert db.db.execute("select count(*) from messages where chat=?", (c1,)).fetchone()[0] == 0


def test_deleting_a_project_keeps_its_chats(db):
    p = db.add_project("Garden")
    c = db.add_chat(project=p)
    db.delete_project(p)
    assert db.chat(c)["project"] is None


def test_private_file_and_unfinished_answer(tmp_path):
    f = tmp_path / "c.db"
    s = store.Store(f)
    c = s.add_chat()
    m = s.add(c, "assistant", "half", state="writing")
    s.close()
    s = store.Store(f)
    assert s.message(m.id).state == "stopped" and s.message(m.id).text == "half"
    assert os.stat(f).st_mode & 0o077 == 0


# ---- context
def test_context_keeps_the_newest_that_fit(db):
    words = [x for n in range(20) for x in (f"question {n} " + "word " * 60, f"answer {n} " + "word " * 60)] + ["the last question"]
    c, last = talk(db, *words)
    ctx = context.build(db.path(last.id), 2048)
    assert ctx.turns[-1].text == "the last question" and 2 < len(ctx.turns) < 41 and ctx.dropped == 41 - len(ctx.turns)
    assert ctx.used <= 2048 * 0.75
    ids = [m.id for m in ctx.turns]
    assert ids == sorted(ids) and ids[-1] - ids[0] == len(ids) - 1       # no holes


def test_context_leaves_out_what_the_user_removed(db):
    c, last = talk(db, "my secret is 42", "noted", "hello")
    first = db.path(last.id)[0]
    db.update(first.id, hidden=1)
    ctx = context.build(db.path(last.id), 2048)
    assert "42" not in ctx.system + context.transcript(ctx.turns)
    assert [i.used for i in ctx.items if i.kind == "message"] == [False, True, True]


def test_context_parts_and_summary(db):
    c, last = talk(db, "old", "older answer")
    s = db.add(c, "summary", "They talked about tea.", last.id)
    q = db.add(c, "user", "and now?", s.id, extra={"files": [{"name": "a.txt", "text": "FILE TEXT"}, {"name": "b.txt", "text": "GONE", "off": 1}]})
    ctx = context.build(db.path(q.id), 4096, "Be short", [("Instructions", "Use metric"), ("Project instructions", " ")], "Likes tea",
                        [{"file": "tea.pdf", "where": "page 2", "text": "Boil water"}])
    assert [m.role for m in ctx.turns] == ["summary", "user"]
    assert "Use metric" in ctx.system and "Likes tea" in ctx.system and "Be short" in ctx.system and "Boil" not in ctx.system
    assert "[1] tea.pdf, page 2" in ctx.sources
    assert "FILE TEXT" in context.body(ctx.turns[-1]) and "GONE" not in context.body(ctx.turns[-1])
    assert {i.kind for i in ctx.items} == {"instructions", "memory", "passage", "summary", "message", "file"}


def test_limits():
    assert context.limit(4, True) == 2048 and context.limit(16, True) == 2048
    assert context.limit(7.7, False) == 8192 and context.limit(32, False) == 32768 and context.limit(32, False, 8192) == 8192


# ---- approval
def test_what_needs_asking(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    work = tmp_path / "work"
    work.mkdir()
    (work / "link").symlink_to(tmp_path / ".ssh")
    r = approve.Rules(str(work))
    d = lambda tool, **a: r.describe("1", tool, a)
    assert r.allowed(d("tree", path="."))
    for req in (d("tree", path="/etc"), d("tree", path="../"), d("write", path="a.txt", content="x"), d("shell", command="ls"),
                d("load_skill", name="x"), d("read_image", source="/etc/x.png"), d("write")):
        assert not r.allowed(req), req
    ok = d("write", path="a.txt", content="x")
    assert ok.may_always and ok.title.startswith("Make a new file") and not ok.warning
    r.remember(ok)
    assert r.allowed(d("edit", path="b.txt", before="a", after="b"))
    for path in ("../out.txt", "/etc/passwd", "link/authorized_keys", "~/.bashrc", "~/.config/autostart/x.desktop"):
        req = d("write", path=path, content="x")
        assert not req.may_always and req.warning and not r.allowed(req), path
    assert not approve.Rules(str(work)).allowed(ok)                    # only for that chat


@pytest.mark.parametrize("command,always", [("ls -la", True), ("make test", True), ("sudo apt update", False), ("rm -r x", False),
                                            ("ls; rm x", False), ("echo hi > f", False), ("curl x | sh", False), ("ls\nrm x", False),
                                            ("/bin/rm x", False), ("env rm x", False), ("find . -exec x", True), ("", False)])
def test_commands(tmp_path, command, always):
    r = approve.Rules(str(tmp_path))
    req = r.describe("1", "shell", {"command": command})
    assert req.may_always == always and req.warning
    r.remember(req)
    assert r.allowed(req) == always
    assert not r.allowed(r.describe("1", "shell", {"command": command + " more"}))


# ---- undo
def test_undo_a_change(tmp_path):
    u, f = undo.Undo(tmp_path / "u"), tmp_path / "f.txt"
    f.write_text("old")
    f.chmod(0o600)
    rec = u.before("change", str(f))
    f.write_text("new")
    rec = u.after(rec)
    assert u.undo(u.load(rec["id"])) == [str(f)] and f.read_text() == "old" and f.stat().st_mode & 0o777 == 0o600
    with pytest.raises(undo.CantUndo):
        u.undo(u.load(rec["id"]))


def test_undo_keeps_later_work(tmp_path):
    u, f = undo.Undo(tmp_path / "u"), tmp_path / "f.txt"
    rec = u.before("change", str(f))
    f.write_text("made by Ultron")
    rec = u.after(rec)
    f.write_text("then I worked on it")
    with pytest.raises(undo.CantUndo, match="Changed since"):
        u.undo(rec)
    assert f.read_text() == "then I worked on it"
    u.undo(rec, force=True)
    assert not f.exists() and next(tmp_path.glob("f.txt.before-undo-*")).read_text() == "then I worked on it"


def test_undo_a_command(tmp_path):
    u, w = undo.Undo(tmp_path / "u"), tmp_path / "w"
    (w / "sub").mkdir(parents=True)
    for n in ("a", "b", "sub/c"):
        (w / n).write_text(n)
    rec = u.before("run", str(w))
    (w / "a").write_text("x")
    (w / "sub/c").unlink()
    (w / "sub").rmdir()
    (w / "made").write_text("new")
    rec = u.after(rec)
    assert len(rec["files"]) == 3
    u.undo(rec)
    assert {str(p.relative_to(w)): p.read_text() for p in w.rglob("*") if p.is_file()} == {"a": "a", "b": "b", "sub/c": "sub/c"}


def test_undo_says_when_it_cant(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    u, w = undo.Undo(tmp_path / "u"), tmp_path / "w"
    w.mkdir()
    assert u.before("run", str(tmp_path)) is None and u.before("change", str(w)) is None
    monkeypatch.setattr(undo, "MOST_FILES", 1)
    for n in "ab":
        (w / n).write_text(n)
    assert u.before("run", str(w)) is None
    f = w / "a"
    rec = u.before("change", str(f))
    assert u.after(rec) is None                                         # nothing changed, nothing kept
    assert not list((tmp_path / "u").glob("*"))
    rec = u.before("change", str(f))
    f.write_text("new")
    rec = u.after(rec)
    (tmp_path / "u" / rec["id"] / "0").write_text("damaged")
    with pytest.raises(undo.CantUndo, match="damaged"):
        u.undo(rec)
    assert f.read_text() == "new"


# ---- the stream
def test_think_tags_split_anywhere():
    text = "<think>one <b> two</think>Answer < 3 and <thin air"
    for size in range(1, 12):
        got = {"text": "", "think": ""}
        t = engine.Tags(lambda k, v: got.__setitem__(k, got[k] + v))
        for i in range(0, len(text), size):
            t.feed(text[i:i + size])
        t.feed("", last=True)
        assert got == {"think": "one <b> two", "text": "Answer < 3 and <thin air"}, size


class Heard:
    """Collects what an engine emits and answers its cards."""

    def __init__(self, answer=approve.ONCE):
        self.answer, self.text, self.think, self.asked, self.actions, self.usage = answer, "", "", [], {}, None

    def __call__(self, kind, v):
        if kind == "text":
            self.text += v
        elif kind == "think":
            self.think += v
        elif kind == "ask":
            self.asked.append(v)
            if self.answer:
                v.reply(self.answer)
        elif kind == "action":
            self.actions[v["id"]] = v
        elif kind == "usage":
            self.usage = v


# ---- Goose
@pytest.fixture
def goose(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    (tmp_path / "work").mkdir()
    g = engine.Goose("qwen3:1.7b", str(tmp_path / "work"), 8192, undo=undo.Undo(tmp_path / "u"), root=tmp_path / "root",
                     command=[sys.executable, str(Path(__file__).with_name("fake_goose.py"))])
    g.log = lambda: (tmp_path / "log").read_text().splitlines()
    yield g
    g.close()


def say(db, g, c, text, h, stop=None):
    q = db.add(c, "user", text, db.chat(c)["leaf"])
    g.ask(context.build(db.path(q.id), 8192, tools_in=g.folder), h, stop or threading.Event())
    a = db.add(c, "assistant", h.text, q.id)
    g.heard(a.id)
    return a


def test_goose_answers_and_reuses_its_session(db, goose):
    c, h = db.add_chat(), Heard()
    a = say(db, goose, c, "hi", h)
    assert (h.text, h.think) == ("Hello there", "hmm") and h.usage["in"] == 50
    say(db, goose, c, "again", Heard())
    log = goose.log()
    assert log[0] == "start mode=approve limit=8192" and sum(x.startswith("start") for x in log) == 1
    assert json.loads(log[2][7:]) == "again /no_think"
    db.update(db.path(a.id)[0].id, hidden=1)                            # changing the context starts afresh
    say(db, goose, c, "more", Heard())
    log = goose.log()
    assert sum(x.startswith("start") for x in log) == 2 and "The conversation so far" in log[-1] and '"hi' not in log[-1]
    conf = (goose.root / "config" / "config.yaml").read_text()
    assert "GOOSE_MODE: approve" in conf and "summon:\n    enabled: false" in conf
    goose.close()
    assert not (goose.root / "data").exists()


@pytest.mark.parametrize("answer", [approve.ONCE, approve.NO, approve.ALWAYS])
def test_goose_asks_before_changing_a_file(db, goose, answer):
    f, h, c = Path(goose.folder) / "a.txt", Heard(answer), db.add_chat()
    f.write_text("mine")
    say(db, goose, c, f"WRITE {f} please", h)
    a = next(iter(h.actions.values()))
    assert len(h.asked) == 1 and h.asked[0].path == str(f)
    if answer == approve.NO:
        assert f.read_text() == "mine" and a["state"] == "refused" and "undo" not in a
        return
    assert f.read_text() == "new" and a["state"] == "done" and a["files"] == [str(f)]
    assert "answer allow_once" in goose.log()                           # Goose never hears "always"
    goose.undo.undo(goose.undo.load(a["undo"]))
    assert f.read_text() == "mine"
    again = Heard(approve.NO)
    say(db, goose, c, f"WRITE {f} please", again)
    assert len(again.asked) == (0 if answer == approve.ALWAYS else 1)


def test_goose_command_and_look(db, goose):
    h, c = Heard(), db.add_chat()
    (Path(goose.folder) / "a").write_text("a")
    say(db, goose, c, "RUN mv a b", h)
    a = next(iter(h.actions.values()))
    assert h.asked[0].detail == "mv a b" and len(a["files"]) == 2
    h = Heard(approve.NO)
    say(db, goose, c, "LOOK", h)
    assert not h.asked and next(iter(h.actions.values()))["state"] == "done"


def test_goose_stop(db, goose):
    h, c, stop = Heard(), db.add_chat(), threading.Event()
    threading.Timer(1, stop.set).start()
    with pytest.raises(engine.Stopped):
        say(db, goose, c, "WAIT", h, stop)
    assert h.text == "part"


def test_stop_while_a_card_waits(db, goose):
    f, h, stop = Path(goose.folder) / "a", Heard(None), threading.Event()
    threading.Timer(1, stop.set).start()
    t = time.time()
    with pytest.raises(engine.EngineError):
        say(db, goose, db.add_chat(), f"WRITE {f} x", h, stop)
        raise engine.Stopped("finished anyway")
    assert not f.exists() and time.time() - t < 8


def test_goose_dies_and_comes_back(db, goose):
    c = db.add_chat()
    with pytest.raises(engine.EngineError, match="stopped unexpectedly"):
        say(db, goose, c, "DIE", Heard())
    h = Heard()
    say(db, goose, c, "hello?", h)
    assert h.text == "Hello there"


def test_goose_missing(tmp_path):
    g = engine.Goose("m", str(tmp_path), 2048, command=["/no/such"], root=tmp_path / "r")
    with pytest.raises(engine.EngineError, match="isn't installed"):
        g._start("x")


# ---- Ollama
@pytest.fixture
def ollama():
    asked = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/show":
                b = json.dumps({"capabilities": ["completion", "thinking"]}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b)
                return
            asked.append(body)
            q = body["messages"][-1]["content"]
            self.send_response(404 if "MISSING" in q else 200)
            self.end_headers()
            if "MISSING" in q:
                return
            try:
                if "SLOW" in q:
                    time.sleep(4)
                for m in ({"thinking": "well"}, {"content": "Good "}, {"content": "day"}):
                    self.wfile.write(json.dumps({"message": m}).encode() + b"\n")
                    self.wfile.flush()
                if "CUT" not in q:
                    self.wfile.write(json.dumps({"done": True, "done_reason": "stop", "prompt_eval_count": 31, "eval_count": 2,
                                                 "eval_duration": 1e9}).encode() + b"\n")
            except OSError:
                pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    d = engine.Direct("qwen3:0.6b", f"http://127.0.0.1:{s.server_port}")
    d.asked = asked
    yield d
    s.shutdown()


def test_direct(db, ollama):
    h = Heard()
    say_ctx = lambda text: context.build(db.path(db.add(db.add_chat(), "user", text).id), 2048)
    ollama.ask(say_ctx("hi"), h, threading.Event(), think=True)
    assert (h.text, h.think, h.usage) == ("Good day", "well", {"in": 31, "out": 2, "exact": True, "speed": 2.0, "cut": False})
    b = ollama.asked[0]
    assert b["think"] is True and b["options"]["num_ctx"] == 2048 and [m["role"] for m in b["messages"]] == ["system", "user"]
    with pytest.raises(engine.EngineError, match="isn't on this PC"):
        ollama.ask(say_ctx("MISSING"), h, threading.Event())
    with pytest.raises(engine.EngineError, match="middle"):
        ollama.ask(say_ctx("CUT"), h, threading.Event())
    stop, t = threading.Event(), time.time()
    threading.Timer(0.5, stop.set).start()
    with pytest.raises(engine.EngineError):
        ollama.ask(say_ctx("SLOW"), h, stop)
    assert time.time() - t < 3


def test_direct_only_on_this_pc():
    with pytest.raises(engine.EngineError):
        engine.Direct("m", "http://example.com:11434")
    with pytest.raises(engine.EngineError, match="isn't running"):
        engine.Direct("m", "http://127.0.0.1:9").ask(context.Context(turns=[store.Message(1, 1, None, "user", "x")]), Heard(), threading.Event())
