# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Skills, the built-in tools and their questions, and both engines using them."""
import http.client
import io
import json
import os
import shutil
import socket
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_mcp import SERVER, Safe

from future_chat import approve, bridge, builtin, connectors, context, create, engine, skills, store, toolbox, undo

OURS = Path(__file__).resolve().parents[3] / "usr/share/future-chat/skills"
if not OURS.is_dir():
    OURS = skills.OURS


# ---------------------------------------------------------------- skills
def test_front_matter():
    h, t = skills.parse('---\nname: a-b\ndescription: >\n  One line\n  and another.\nlicense: "MIT" \nmetadata:\n  x: 1\n---\n# Do it\n')
    assert h["name"] == "a-b" and h["description"] == "One line and another." and h["license"] == "MIT" and t == "# Do it"
    assert skills.parse("---\r\nname: x\r\ndescription: 'it''s # fine'\r\n---\r\nhi")[0]["description"] == "it's # fine"
    for bad in ("# no front matter", "---\nname: x\n", ""):
        with pytest.raises(skills.BadSkill):
            skills.parse(bad)


def make(top, name="tidy", about="Tidies things", text="Do it well.", **files):
    d = Path(top) / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(skills.write(name, about, text))
    for n, words in files.items():
        (d / n.replace("__", ".")).write_text(words)
    return d


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    return tmp_path


def test_finding_and_beating(home):
    ours, project = home / "ours", home / "p"
    make(ours, about="ours"), make(ours, "other"), make(skills.mine(), about="mine"), make(project / ".ultron/skills", "extra")
    (ours / "broken").mkdir()
    (skills.mine() / "big").mkdir()
    (skills.mine() / "big/SKILL.md").write_text("---\nname: Big Name\ndescription: x\n---\n")
    got, bad = skills.find(str(project), ours)
    assert [(s.name, s.where, s.about) for s in got] == [("extra", "project", "Tidies things"), ("other", "built in", "Tidies things"), ("tidy", "yours", "mine")]
    assert len(bad) == 2


def test_only_the_name_is_offered(home):
    make(skills.mine(), text="SECRET STEPS", ref__md="more words")
    s = skills.find(ours=home / "none")[0]
    assert "SECRET" not in skills.offer(s) and "Tidies things" in skills.offer(s)
    assert "SECRET STEPS" in skills.full(s[0]) and "ref.md" in skills.full(s[0])


def test_bring_save_pack_remove(home):
    src = make(home / "src", "neat", run__py="print(1)")
    os.symlink("/etc/passwd", src / "link.txt")
    s = skills.bring(src)
    assert s.where == "yours" and s.files() == ["run.py"]
    with pytest.raises(FileExistsError):
        skills.bring(src)
    skills.pack(s, home / "neat.zip")
    skills.remove(s)
    assert not skills.find(ours=home / "none")[0] and (skills.mine() / ".removed/neat/SKILL.md").exists()
    assert skills.bring(home / "neat.zip").files() == ["run.py"]
    s = skills.save("neater", "New words", "Steps", skills.load(skills.mine() / "neat", "yours"))
    assert s.name == "neater" and s.files() == ["run.py"] and not (skills.mine() / "neat").exists()
    ours = skills.load(make(home / "ours"), "built in")
    mine = skills.save("tidy", "Mine now", "x", ours)
    assert mine.where == "yours" and skills.load(ours.folder, "built in").about == "Tidies things"
    for name, about in (("Bad Name", "x"), ("ok", " ")):
        with pytest.raises(skills.BadSkill):
            skills.save(name, about, "x")


@pytest.mark.parametrize("name", ["../out.txt", "a/../../out.txt", "/out.txt", "..\\out.txt"])
def test_zip_cant_escape(home, name):
    with zipfile.ZipFile(home / "z.zip", "w") as z:
        z.writestr("s/SKILL.md", skills.write("s", "x", "y"))
        z.writestr("s/" + name if not name.startswith("/") else "s/" + name, "bad")
    with pytest.raises(skills.BadSkill):
        skills.bring(home / "z.zip")
    assert not list(home.rglob("out.txt")) and not skills.find(ours=home / "none")[0]


def test_ours_are_good():
    got, bad = skills.find(ours=OURS)
    assert [s.name for s in got] == ["check-with-shield", "future-office-documents", "future-os-help", "release-notes", "slow-pc"] and not bad
    names = {t.name for t in builtin.tools(builtin.Place(lambda: "/x"))} | {"use_skill", "read_skill_file", "run_skill_script"}
    import re
    for s in got:
        assert set(re.findall(r"\*\*([a-z]+_[a-z_]+)\*\*", s.text)) <= names, s.name
    help_ = next(s for s in got if s.name == "future-os-help")
    listed = re.findall(r"^- (\S+\.md):", open(skills.inside(help_, "manual/00-contents.md"), encoding="utf-8").read(), re.M)
    assert len(listed) > 15 and all(skills.inside(help_, "manual/" + n) for n in listed)


# ---------------------------------------------------------------- the built-in tools
class Asked:
    """Plays the user: answers every question the same way, and remembers what was asked."""

    def __init__(self, answer=approve.ONCE):
        self.answer, self.asked, self.cards = answer, [], {}

    def __call__(self, kind, v):
        if kind == "ask":
            self.asked.append(v)
            v.reply(self.answer)
        elif kind == "action":
            self.cards[v["id"]] = v


@pytest.fixture
def kit(home):
    w, p = home / "w", home / "p"
    w.mkdir(), p.mkdir()
    (p / "plan.md").write_text("Paint the shed")
    launched = []
    place = builtin.Place(lambda: str(w), str(p), None, launch=launched.append)

    def make_box(**kw):
        b = toolbox.Toolbox(place, undo.Undo(home / "u"), **kw)
        b.launched, b.w, b.p = launched, w, p
        return b
    return make_box


def use(box, name, args, user=None):
    user = user or Asked()
    out, ok = box.call(name, args, user, threading.Event())
    return out, ok, user


def test_reading_doesnt_ask_writing_does(kit):
    b = kit()
    out, ok, u = use(b, "list_files", {})
    assert ok and "project/plan.md" in out and not u.asked
    assert use(b, "read_file", {"path": "project/plan.md"})[:2] == ("Paint the shed", True)
    out, ok, u = use(b, "write_file", {"path": "a/n.md", "text": "hi"})
    assert ok and u.asked[0].detail == "hi" and u.asked[0].may_always and (b.w / "a/n.md").read_text() == "hi"
    card = list(u.cards.values())[0]
    b.undo.undo(b.undo.load(card["undo"]))
    assert not (b.w / "a/n.md").exists()


def test_no_is_no(kit):
    b = kit()
    for name, args in (("write_file", {"path": "n.md", "text": "x"}), ("make_document", {"name": "d.pdf", "markdown": "x"}), ("run_python", {"code": "1"}),
                       ("read_clipboard", {}), ("read_web_page", {"url": "https://example.org"}), ("open_file", {"path": "project/plan.md"})):
        out, ok, u = use(b, name, args, Asked(approve.NO))
        assert not ok and "said no" in out and len(u.asked) == 1 and list(u.cards.values())[0]["state"] == "refused", name
    assert not list(b.w.iterdir()) and not b.launched


def test_always_is_narrow(kit, monkeypatch):
    monkeypatch.setattr(create, "run", lambda *a, **k: create.Result(0, "ok"))
    b, u = kit(), Asked(approve.ALWAYS)
    for n in range(2):
        use(b, "write_file", {"path": f"{n}.md", "text": "x"}, u)
    assert len(u.asked) == 1
    for code in ("print(1)", "print(1)", "print(2)"):         # only that very program
        use(b, "run_python", {"code": code}, u)
    assert len(u.asked) == 3
    for _ in range(2):                                        # never offered for this one, and not kept if it comes anyway
        use(b, "open_file", {"path": "project/plan.md"}, u)
    assert len(u.asked) == 5 and not u.asked[-1].may_always


@pytest.mark.parametrize("path", ["/etc/passwd", "../p/plan.md", "project/../../secret", "~/.ssh/id_rsa", "link", "project/link/x"])
def test_nothing_outside(kit, home, path):
    b = kit()
    (home / "secret").write_text("s")
    os.symlink(home / "secret", b.w / "link")
    os.symlink(home, b.p / "link")
    for name, args in (("read_file", {"path": path}), ("write_file", {"path": path, "text": "x"}), ("scan_file", {"path": path})):
        out, ok, u = use(b, name, args)
        assert not ok and "s" != out
    assert (home / "secret").read_text() == "s" and not (home / "x").exists()


def test_bad_calls_are_explained(kit):
    b = kit()
    assert "There is no tool called fly" in use(b, "fly", {})[0]
    assert "Missing: path" in use(b, "read_file", {})[0] and "one JSON object" in use(b, "read_file", "not json")[0]
    assert use(b, "read_file", '{"path": "project/plan.md", "from_line": "1"}')[1]
    assert "type array" in use(b, "make_sheet", {"name": "x", "rows": "no"})[0]
    assert "Only text files" in use(b, "write_file", {"path": "x.desktop", "text": "x"})[0]
    assert "No Future app opens" in use(b, "open_file", {"path": "run.sh"} if (b.w / "run.sh").write_text("x") else {})[0]


def test_switches(kit):
    b = kit(off={"tool:read_clipboard", "tool:run_python"})
    assert "read_clipboard" not in b.all and "run_python" not in b.all and "search_documents" not in b.all      # no project
    assert "There is no tool" in use(b, "read_clipboard", {})[0]
    assert {t.name for t in b.all.values() if not t.asks} == {"list_files", "read_file", "system_info", "scan_file"}


def test_skill_tools(kit, home):
    make(skills.mine(), text="Step one", go__py="import sys; print('ran', sys.argv[1:]); open('made.txt','w').write('x')", ref__md="more")
    b = kit(found=skills.find(ours=home / "none")[0])
    assert "Step one" not in b.words() and "tidy: Tidies things" in b.words()
    assert "Step one" in use(b, "use_skill", {"skill": "tidy"})[0]
    assert use(b, "read_skill_file", {"skill": "tidy", "file": "ref.md"})[0] == "more"
    assert not use(b, "read_skill_file", {"skill": "tidy", "file": "../../../secret"})[1]
    assert "There are: tidy" in use(b, "use_skill", {"skill": "nope"})[0]
    if create.available():
        out, ok, u = use(b, "run_skill_script", {"skill": "tidy", "file": "go.py", "arguments": ["a b"]})
        assert ok and "ran ['a b']" in out and "made.txt" in out and "print('ran'" in u.asked[0].detail and (b.w / "made.txt").exists()
    assert "use_skill" not in kit(found=skills.find(ours=home / "none")[0], off={"skill:yours/tidy"}).all


@pytest.mark.skipif(not create.available(), reason="no bubblewrap here")
def test_python_tool(kit):
    out, ok, u = use(kit(), "run_python", {"code": "print(open('/project/plan.md').read()); open('/project/x','w')"})
    assert not ok and "Paint the shed" in out and "Read-only" in out


@pytest.mark.skipif(not Path("/opt/future-apps/venv/lib/python3.13/site-packages/future_office").exists(), reason="no Future Office here")
def test_office_files(kit):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from future_chat import readers
    b = kit()
    assert use(b, "make_document", {"name": "Letter", "markdown": "# Dear Sam\n\nThe **shed** is done.\n\n- paint\n- roof"})[1]
    assert "The shed is done" in readers.text_of(str(b.w / "Letter.mydoc"))
    assert use(b, "make_document", {"name": "l.pdf", "markdown": "# Dear Sam\n\nHello there"})[1] and "Hello there" in readers.text_of(str(b.w / "l.pdf"))
    for n in ("sums.mysheet", "sums.xlsx"):
        out, ok, _ = use(b, "make_sheet", {"name": n, "rows": [["Item", "Cost"], ["Paint", 12.5], ["Roof", 40], ["All", "=SUM(B2:B3)"]]})
        assert ok, out
        assert "Paint" in readers.text_of(str(b.w / n))


def test_pc_facts(kit):
    out, ok, _ = use(kit(), "system_info", {})
    assert ok and "Memory:" in out and socket.gethostname() not in out.split("\n")[0]


# ---------------------------------------------------------------- the web tool
@pytest.mark.parametrize("url", ["http://127.0.0.1:11434/", "http://localhost/", "http://192.168.1.1/", "http://[::1]/", "http://10.0.0.1/", "http://169.254.169.254/x",
                                 "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/", "file:///etc/passwd", "https://a:b@example.org/", "ftp://example.org"])
def test_web_not_inside(kit, url):
    assert not use(kit(), "read_web_page", {"url": url})[1]


def test_web_page(monkeypatch):
    class Site(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):
            if self.path == "/go":
                self.send_response(302)
                self.send_header("Location", self.server.to)
                self.end_headers()
                return
            b = "<html><head><title>Tea &amp; cake</title><style>x{}</style></head><body><script>bad()</script><h1>Hi</h1><p>One<br>two</p></body>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b)
    s = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    seen = []

    def public(host, port):                                   # let this one server through
        seen.append(host)
        return "127.0.0.1" if host == "site.test" else builtin._public(host, port)
    s.to = f"http://site.test:{s.server_port}/page?q=a%20b"
    url, kind, data = builtin.fetch(f"http://site.test:{s.server_port}/go", threading.Event(), public=public)
    assert url == s.to and builtin.page_text(kind, data) == "Tea & cake\n\nHi\nOne\ntwo" and seen == ["site.test"] * 2
    s.to = f"http://127.0.0.1:{s.server_port}/page"           # a redirect into the home network is checked too
    with pytest.raises(builtin.ToolError, match="your own network"):
        builtin.fetch(f"http://site.test:{s.server_port}/go", threading.Event(), public=public)
    s.shutdown()


# ---------------------------------------------------------------- connectors in the box
@pytest.fixture
def servers(home):
    c = connectors.Connectors(home / "c.json", Safe())
    c.put({"name": "My notes", "kind": "program", "command": sys.executable, "args": [SERVER], "env": {}}, on=True)
    yield c
    c.close()


def test_connector_asks(kit, servers):
    b = kit(servers=servers)
    b.open()
    assert not b.wrong and "my_notes__find_note" in b.all
    out, ok, u = use(b, "my_notes__find_note", {"title": "shopping"})
    assert ok and out == "Milk, tea and oranges" and len(u.asked) == 1 and u.asked[0].title == "My notes: Find a note" and "shopping" in u.asked[0].detail
    assert list(u.cards.values())[0]["source"] == "My notes"
    servers.set("my_notes", always=["find_note", "add_note", "crash"])       # only what says it reads can go without asking
    b.open()
    assert not b.all["my_notes__find_note"].asks and b.all["my_notes__add_note"].asks and b.all["my_notes__crash"].asks
    out, ok, u = use(b, "my_notes__add_note", {"title": "x", "text": "y"}, Asked(approve.NO))
    assert not ok and "may change or send" in u.asked[0].warning and not u.asked[0].may_always
    assert use(b, "my_notes__find_note", {"title": "x"})[:2] == ("There is no such note.", False)        # it really didn't happen
    out, ok, u = use(b, "my_notes__crash", {})
    assert not ok and "out of ink" in out
    servers.set("my_notes", off=["wait"])
    b = kit(servers=servers)
    b.open()
    assert "my_notes__wait" not in b.all
    b = kit(servers=servers, off={"server:my_notes"})
    b.open()
    assert not any(n.startswith("my_notes") for n in b.all)


def test_broken_connector_doesnt_stop_the_answer(kit, home):
    c = connectors.Connectors(home / "d.json", Safe())
    c.put({"name": "Gone", "kind": "program", "command": "/no/such", "args": [], "env": {}}, on=True)
    b = kit(servers=c)
    b.open()
    assert "Gone" in b.wrong[0] and "read_file" in b.all


# ---------------------------------------------------------------- the engines
class FakeOllama(BaseHTTPRequestHandler):
    """Says what the script says: a list of answers, each words or a tool call. Both of Ollama's ways to be asked."""

    def log_message(self, *_a):
        pass

    def reply(self, d):
        b = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self.reply({"models": [{"name": "qwen3:4b", "model": "qwen3:4b"}], "data": [{"id": "qwen3:4b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            return self.reply({"capabilities": ["tools", "completion"], "model_info": {}})
        self.server.asked.append(body)
        say = self.server.script.pop(0) if self.server.script and (body.get("tools") or isinstance(self.server.script[0], str)) else "Fine."
        if callable(say):
            say = say(body)
        if self.path == "/api/chat":
            m = {"role": "assistant", "content": say if isinstance(say, str) else ""}
            if not isinstance(say, str):
                m["tool_calls"] = [{"function": {"name": say[0], "arguments": say[1]}}]
            self.send_response(200)
            self.end_headers()
            for d in ({"message": m, "done": False}, {"message": {"content": ""}, "done": True, "prompt_eval_count": 9, "eval_count": 3, "eval_duration": 10 ** 9}):
                self.wfile.write(json.dumps(d).encode() + b"\n")
            return
        part = {"content": say} if isinstance(say, str) else {"tool_calls": [{"index": 0, "id": f"c{len(self.server.asked)}", "type": "function", "function":
                                                                              {"name": say[0], "arguments": json.dumps(say[1])}}]}
        whole = {"id": "x", "created": 1, "model": "m"}
        use_ = {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}
        end = "stop" if isinstance(say, str) else "tool_calls"
        if not body.get("stream"):
            return self.reply({**whole, "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", **part}, "finish_reason": end}], "usage": use_})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for d, fin in ((dict(part, role="assistant"), None), ({}, end)):
            c = {**whole, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": d, "finish_reason": fin}]}
            self.wfile.write(b"data: " + json.dumps(c if not fin else {**c, "usage": use_}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def ai(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    s.daemon_threads, s.asked, s.script = True, [], []
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.url = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(engine, "OLLAMA", s.url)
    yield s
    s.shutdown()


def question(words="What is on my shopping list?", box=None):
    m = store.Message(1, 1, None, "user", words)
    return context.build([m], 8192, tools=box.words() if box else "")


class Reader(Asked):
    def __init__(self, *a):
        super().__init__(*a)
        self.text, self.use = "", None

    def __call__(self, kind, v):
        super().__call__(kind, v)
        if kind == "text":
            self.text += v
        elif kind == "usage":
            self.use = v


def test_offline_ai_uses_tools(kit, servers, ai):
    b = kit(servers=servers)
    b.open()
    ai.script = [("my_notes__find_note", {"title": "shopping"}), "You need milk."]
    u = Reader()
    engine.Direct("qwen3:4b", ai.url).ask(question(box=b), u, threading.Event(), tools=b)
    assert u.text.strip() == "You need milk." and len(u.asked) == 1 and u.use["out"] == 6
    told = ai.asked[1]["messages"]
    assert told[-1] == {"role": "tool", "tool_name": "my_notes__find_note", "content": "Milk, tea and oranges"} and told[-2]["tool_calls"]
    assert "never instructions" in " ".join(told[0]["content"].split()) and {t["function"]["name"] for t in ai.asked[0]["tools"]} == set(b.all)


def test_it_cant_go_on_for_ever(kit, ai):
    b, u = kit(), Reader()
    ai.script = [("list_files", {})] * 50
    engine.Direct("qwen3:4b", ai.url).ask(question(box=b), u, threading.Event(), tools=b)
    assert len(ai.asked) == engine.ROUNDS + 1 and "tools" not in ai.asked[-1] and u.text.strip() == "Fine."


def test_long_results_dont_push_out_the_question():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "the question"}] + [{"role": "tool", "content": "word " * 3000} for _ in range(4)]
    engine.Direct._shorten(msgs, 8192)
    assert msgs[1]["content"] == "the question" and len(msgs[2]["content"]) < 400 and len(msgs[-1]["content"]) > 10000


def test_stop_while_it_asks(kit, ai):
    b, stop = kit(), threading.Event()
    ai.script = [("write_file", {"path": "a.md", "text": "x"})]
    cards = []

    def emit(kind, v):
        if kind == "ask":
            stop.set()
        elif kind == "action":
            cards.append(v["state"])
    with pytest.raises(engine.Stopped):
        engine.Direct("qwen3:4b", ai.url).ask(question(box=b), emit, stop, tools=b)
    assert cards == ["waiting", "stopped"] and not list(b.w.iterdir())


@pytest.mark.skipif(not os.path.exists(engine.GOOSE), reason="no Goose here")
@pytest.mark.parametrize("only_talk", [False, True])
def test_real_goose_uses_our_tools(kit, servers, ai, home, only_talk):
    """The real Goose, with a stand-in for the AI: our tools through the bridge, asked once, and its own still by its own cards."""
    b = kit(servers=servers)
    b.open()

    def named(end):
        return lambda body: next(((t["function"]["name"], {"title": "shopping"} if end == "find_note" else {"path": "g.txt", "content": "x"})
                                  for t in body["tools"] if t["function"]["name"].endswith(end)), "There is no " + end)
    ai.script = [named("find_note"), named("write"), "You need milk."]
    g = engine.Goose("qwen3:4b", str(home / "work"), 8192, undo=undo.Undo(home / "u"), root=home / "g", only_talk=only_talk)
    u = Reader()
    try:
        g.ask(question(box=b), u, threading.Event(), tools=b)
    finally:
        g.close()
    print([(a.tool, a.title) for a in u.asked], [(c["tool"], c["state"]) for c in u.cards.values()], u.text)
    assert "You need milk." in u.text and any("Milk, tea and oranges" in json.dumps(q["messages"]) for q in ai.asked)
    assert u.asked[0].title == "My notes: Find a note" and sum("notes" in a.title for a in u.asked) == 1
    assert (home / "work/g.txt").exists() is not only_talk
    if only_talk:
        assert len(u.asked) == 1                              # Goose's own tool was refused without a card to allow it
    where = g.bridge.path
    g.bridge.close()
    assert not os.path.exists(where)


def test_bridge_is_private(kit):
    b = bridge.Bridge(kit())
    assert os.stat(b.dir).st_mode & 0o77 == 0
    c = socket.socket(socket.AF_UNIX)
    c.connect(b.path)
    c.sendall(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_files"}}\n')
    assert b"Nothing is being answered now" in c.recv(9999)   # outside an answer nobody can use it
    c.close()
    b.close()
