# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The Code workspace without its window: git, checkpoints, the review, the closed box, the search and the tools."""
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from future_chat import approve, builtin, checkpoint, coding, create, index, repo, shell, toolbox, undo
from future_chat.builtin import ToolError

boxed = pytest.mark.skipif(not create.available(), reason="no bubblewrap here")


def g(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("XDG_DATA_HOME", str(h / "data"))
    (h / ".gitconfig").write_text("[user]\nname=Sam\nemail=sam@example.org\n[init]\ndefaultBranch=main\n")
    return h


@pytest.fixture
def proj(home):
    d = home / "shop"
    (d / "src").mkdir(parents=True)
    (d / "src/cart.py").write_text("class Cart:\n    def __init__(self):\n        self.items = []\n\n    def total(self):\n        return sum(self.items) + 1\n\n\ndef getUserName():\n    return 'Sam'\n")
    (d / "test_cart.py").write_text("import sys\nsys.path.insert(0, 'src')\nimport unittest\nfrom cart import Cart\n\n\nclass T(unittest.TestCase):\n    def test_total(self):\n        c = Cart()\n        c.items = [1, 2]\n        self.assertEqual(c.total(), 3)\n")
    (d / ".gitignore").write_text("*.log\nsecret.env\n")
    (d / "secret.env").write_text("KEY=1")
    (d / "README.md").write_text("# Shop\n\nA small shop.\n")
    g(d, "init", "-q")
    g(d, "add", "-A")
    g(d, "commit", "-qm", "first")
    return d


# ---------------------------------------------------------------- the folder
def test_files_rules_and_test_commands(proj):
    assert repo.is_repo(str(proj)) and repo.files(str(proj)) == [".gitignore", "README.md", "src/cart.py", "test_cart.py"]
    assert repo.tests(str(proj)) == ["python3 -m unittest"]
    (proj / "AGENTS.md").write_text("Use tabs.")
    (proj / "CLAUDE.md").write_text("Use tabs.")              # the same words count once
    (proj / "ULTRON.md").write_text("Be brief.\n")
    assert repo.rules(str(proj)) == [("ULTRON.md", "Be brief."), ("AGENTS.md", "Use tabs.")]
    os.symlink("/etc/passwd", proj / "x.md")
    (proj / "ULTRON.md").unlink()
    os.symlink("/etc/passwd", proj / "ULTRON.md")
    assert [n for n, _ in repo.rules(str(proj))] == ["AGENTS.md"]
    (proj / "package.json").write_text('{"scripts": {"test": "x", "lint": "y"}}')
    (proj / "Makefile").write_text("test:\n\ttrue\n")
    assert repo.tests(str(proj)) == ["npm test", "npm run lint", "python3 -m unittest", "make test"]


def test_git_starts_nothing_of_theirs(proj, home):
    """Somebody else's folder, with traps in its git settings."""
    trap = f"touch {home}/trapped"
    for k in ("core.fsmonitor", "core.pager", "core.editor", "diff.external", "core.sshCommand"):
        g(proj, "config", k, trap)
    for h in ("pre-commit", "post-checkout", "post-merge", "post-commit"):
        (proj / ".git/hooks").mkdir(exist_ok=True)
        (proj / ".git/hooks" / h).write_text(f"#!/bin/sh\n{trap}\n")
        (proj / ".git/hooks" / h).chmod(0o755)
    (proj / "README.md").write_text("changed")
    d = str(proj)
    assert repo.status(d) == [{"name": "README.md", "staged": False, "more": True, "kind": "changed"}]
    p = checkpoint.Checkpoints(d)
    p.changes(p.take())
    repo.stage(d, ["README.md"])
    repo.commit(d, "x")
    repo.new_branch(d, "b")
    repo.switch(d, "main")
    c, _ = repo.split_off(d, "s")
    (Path(c) / "n").write_text("x")
    repo.bring_back(c, "n")
    assert not (home / "trapped").exists()


def test_stage_commit_branch(proj):
    d = str(proj)
    (proj / "README.md").write_text("new words")
    (proj / "ä b.txt").write_text("x")
    (proj / "test_cart.py").unlink()
    assert {(f["name"], f["kind"], f["staged"]) for f in repo.status(d)} == {("README.md", "changed", False), ("ä b.txt", "new", False), ("test_cart.py", "deleted", False)}
    with pytest.raises(repo.GitError, match="Tick the files"):
        repo.commit(d, "x")
    repo.stage(d, ["ä b.txt", "README.md"])
    repo.stage(d, ["README.md"], False)
    assert repo.commit(d, "Add a file") and g(proj, "show", "--stat", "--format=%an %s").startswith("Sam Add a file")
    assert {f["name"] for f in repo.status(d)} == {"README.md", "test_cart.py"}
    repo.new_branch(d, "try/it")
    assert repo.branch(d) == "try/it" and set(repo.branches(d)) == {"main", "try/it"}
    for bad in ("a b", "-x", "a..b"):
        with pytest.raises(repo.GitError):
            repo.new_branch(d, bad)


def test_push_only_this_branch(proj, home):
    g(home, "init", "-q", "--bare", "far.git")
    g(proj, "remote", "add", "origin", str(home / "far.git"))
    assert repo.remote(str(proj)) == ("origin", str(home / "far.git"))
    repo.push(str(proj))
    assert g(home / "far.git", "branch") == "* main" or "main" in g(home / "far.git", "branch")
    for url, page in (("git@github.com:a/b.git", "https://github.com/a/b/compare/main?expand=1"), ("https://me:tok@github.com/a/b", "https://github.com/a/b/compare/main?expand=1"),
                      ("https://gitlab.example/a/b.git", "https://gitlab.example/a/b/-/merge_requests/new?merge_request%5Bsource_branch%5D=main"), ("/a/b", "")):
        g(proj, "remote", "set-url", "origin", url)
        assert repo.request_page(str(proj)) == page and "tok" not in repo.remote(str(proj))[1]


# ---------------------------------------------------------------- checkpoints and the review
def test_rewind(proj):
    p, before = checkpoint.Checkpoints(str(proj)), {}
    def state():
        return {str(f.relative_to(proj)): (f.read_bytes(), f.stat().st_mode & 0o111) for f in proj.rglob("*") if f.is_file() and ".git/" not in str(f)}
    (proj / "crlf.txt").write_bytes(b"a\r\nb\r\n")
    (proj / ".gitattributes").write_text("*.txt text eol=lf\n")
    (proj / "bin.dat").write_bytes(bytes(range(256)))
    before, mine = state(), g(proj, "status", "--porcelain")
    one = p.take()
    assert p.take() == one
    (proj / "src/cart.py").write_text("ruined")
    (proj / "README.md").unlink()
    (proj / "crlf.txt").write_bytes(b"x")
    (proj / "new/deep").mkdir(parents=True)
    (proj / "new/deep/f").write_text("x")
    (proj / "test_cart.py").chmod(0o755)
    after = state()
    now, touched = p.go_back(one)
    assert state() == before and len(touched) == 5 and not (proj / "new").exists() and g(proj, "status", "--porcelain") == mine
    p.go_back(now)                                            # and forward again
    assert state() == after
    assert (proj / "secret.env").read_text() == "KEY=1"       # never kept, never touched
    assert "secret" not in p._git("ls-files").decode()


def test_rewind_without_git_and_swapped_kinds(home):
    d = home / "plain"
    d.mkdir()
    (d / "a").write_text("file")
    os.symlink("a", d / "l")
    (d / "node_modules").mkdir()
    (d / "node_modules/x").write_text("x")
    p = checkpoint.Checkpoints(str(d))
    one = p.take()
    (d / "a").unlink()
    (d / "a").mkdir()
    (d / "a/b").write_text("now a folder")
    (d / "l").unlink()
    p.go_back(one)
    assert (d / "a").read_text() == "file" and os.readlink(d / "l") == "a" and (d / "node_modules/x").exists()


def test_rewind_never_through_a_link(home):
    d, out = home / "p", home / "out"
    (d / "s").mkdir(parents=True), out.mkdir()
    (d / "s/f").write_text("one")
    (out / "f").write_text("theirs")
    p = checkpoint.Checkpoints(str(d))
    one = p.take()
    (d / "s/f").unlink(), (d / "s").rmdir()
    os.symlink(out, d / "s")
    try:
        p.go_back(one)
    except repo.GitError:
        pass
    assert (out / "f").read_text() == "theirs"


TEXT = "".join(f"line {n}\n" for n in range(40))


def test_review_by_hunk(proj):
    f = proj / "t.txt"
    f.write_text(TEXT)
    p = checkpoint.Checkpoints(str(proj))
    base = p.take()
    rows = TEXT.split("\n")
    rows[2:3] = ["two", "and a half"]
    del rows[20]
    rows.insert(35, "extra")
    f.write_text("\n".join(rows))
    (proj / "new.txt").write_text("a\nb")
    (proj / "README.md").unlink()
    ch = {c.name: c for c in p.changes(base)}
    assert {n: c.kind for n, c in ch.items()} == {"t.txt": "changed", "new.txt": "new", "README.md": "deleted"}
    t = ch["t.txt"]
    assert len(t.hunks) == 3 and t.counts == (3, 2) and t.hunks[0].old == [b"line 2\n"] and ch["new.txt"].counts == (2, 0)
    base = p.accept(base, t, t.hunks[1])                      # keep the middle one
    t = next(c for c in p.changes(base) if c.name == "t.txt")
    assert len(t.hunks) == 2 and f.read_text() == "\n".join(rows)
    p.reject(t, t.hunks[0])                                   # put back the first
    assert f.read_text().split("\n")[:4] == ["line 0", "line 1", "line 2", "line 3"]
    with pytest.raises(repo.GitError, match="changed since"):
        p.reject(t, t.hunks[1])                               # an old picture of the file
    t = next(c for c in p.changes(base) if c.name == "t.txt")
    p.reject(t)
    now = f.read_text()
    assert "extra" not in now and "line 19\n" not in now and len(now.split("\n")) == 40
    p.reject(ch["README.md"])
    assert (proj / "README.md").exists()
    base = p.accept(base, ch["new.txt"])
    assert p.changes(base) == []


def test_review_edges(proj):
    f = proj / "t.txt"
    p = checkpoint.Checkpoints(str(proj))
    for was, now in (("a", "a\n"), ("", "x\n"), ("x\n", ""), ("a\r\nb\r\n", "a\r\nc\r\n"), ("a\n\n\nb", "a\n\nb\n"), ("\f\x85a\n", "\f\x85b\n")):
        f.write_bytes(was.encode())
        base = p.take()
        f.write_bytes(now.encode())
        c = p.changes(base)[0]
        for h in c.hunks[:1]:
            nxt = p.accept(base, c, h)
            assert len(c.hunks) > 1 or p.changes(nxt) == []
        while cs := p.changes(base):
            p.reject(cs[0], cs[0].hunks[0] if cs[0].hunks else None)
        assert f.read_bytes() == was.encode(), (was, now)
    f.write_bytes(b"\0\1")
    base = p.take()
    f.write_bytes(b"\0\2")
    c = p.changes(base)[0]
    assert c.binary and not c.hunks
    p.reject(c)
    assert f.read_bytes() == b"\0\1"


# ---------------------------------------------------------------- side by side
def test_two_sessions(proj):
    d = str(proj)
    (proj / "README.md").write_text("not saved yet")          # the user's own work stays in the main folder
    a, name = repo.split_off(d, "Fix the Total!")
    b, other = repo.split_off(d, "Fix the Total!")
    assert name == "ultron/fix-the-total" and other == "ultron/fix-the-total-2" and a != b and "small shop" in (Path(a) / "README.md").read_text()
    assert repo.main_folder(a) == d and repo.is_repo(a)
    (Path(a) / "src/cart.py").write_text("x = 1\n")
    with pytest.raises(repo.GitError, match="aren't committed"):
        repo.drop_copy(a)
    assert "into main" in repo.bring_back(a, "Fix the total")
    assert (proj / "src/cart.py").read_text() == "x = 1\n" and (proj / "README.md").read_text() == "not saved yet"
    repo.drop_copy(a)
    assert not Path(a).exists() and name not in repo.branches(d)
    (Path(b) / "src/cart.py").write_text("x = 2\n")           # now both changed it
    with pytest.raises(repo.GitError, match="nothing was merged: src/cart.py"):
        repo.bring_back(b, "Another way")
    assert (proj / "src/cart.py").read_text() == "x = 1\n" and [f["name"] for f in repo.status(d)] == ["README.md"]
    assert (Path(b) / "src/cart.py").read_text() == "x = 2\n"
    for bad in (repo.bring_back, lambda x, _w: repo.drop_copy(x)):
        with pytest.raises(repo.GitError, match="isn't a session"):
            bad(d, "x")


# ---------------------------------------------------------------- the closed box
@boxed
def test_box(proj, home):
    d = str(proj)
    (home / "private.txt").write_text("mine")
    r = shell.run(d, "python3 -m unittest 2>&1 | tail -3; echo made > made.txt; pwd")
    assert "FAILED" in r.output and d in r.output and (proj / "made.txt").exists() and r.ok
    r = shell.run(d, "exit 7")
    assert r.code == 7 and r.words() == "Exit code 7."
    shell.run(d, f"echo x > {home}/private.txt; echo x > /etc/x; echo x > /new")       # lands in the box's own empty space, if anywhere
    for bad in (f"cat {home}/private.txt", "echo x >> .git/config", "echo x > .git/hooks/pre-commit", "rm -rf .git/objects", "touch /usr/x",
                "ls /proc/1/root/home/*/private.txt", "mv .git old", "rm -rf .git"):
        assert not shell.run(d, bad).ok, bad
    assert (home / "private.txt").read_text() == "mine" and g(proj, "status", "--porcelain") == "?? made.txt"
    r = shell.run(d, "git log --oneline && git diff --stat")
    assert r.ok and "first" in r.output
    r = shell.run(d, "echo $HOME; echo keep > ~/f; env | grep -c XDG")
    assert "/box-home" in r.output and shell.run(d, "cat ~/f").output.strip() == "keep"


@boxed
def test_box_network_and_stop(proj):
    import socket
    s = socket.create_server(("127.0.0.1", 0))
    ask = f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {s.getsockname()[1]}), 2); print('reached')\""
    assert not shell.run(str(proj), ask).ok
    seen = []
    r = shell.run(str(proj), ask + " && echo x > downloaded", network=True, check=lambda ps: seen.extend(ps) or [f"{ps[0]}: Eicar-Test"])
    assert "reached" in r.output and [os.path.basename(x) for x in seen] == ["downloaded"]
    assert r.why == "shield" and not r.ok and "Eicar" in r.words()

    def broken(_ps):
        raise OSError("no scanner")
    r = shell.run(str(proj), "echo y > other", network=True, check=broken)
    assert "couldn't check the 1 new files" in r.output
    stop, words, began = threading.Event(), [], time.monotonic()
    threading.Timer(0.6, stop.set).start()
    r = shell.run(str(proj), "echo begun; sleep 30 & sleep 30", stop, heard=words.append)
    assert r.why == "stopped" and time.monotonic() - began < 4 and "".join(words) == "begun\n"
    assert shell.run(str(proj), "sleep 9", seconds=0.5).why == "time"


@boxed
def test_box_in_a_session_copy(proj):
    c, _ = repo.split_off(str(proj), "s")
    r = shell.run(c, "git status --short; git log --oneline; echo x > n.txt")
    assert r.ok and "first" in r.output and (Path(c) / "n.txt").exists()
    shell.run(c, f"echo x > {proj}/README.md")
    assert "small shop" in (proj / "README.md").read_text() and not shell.run(c, f"echo x >> {proj}/.git/config").ok
    assert not shell.run(c, "echo gitdir: /tmp > .git").ok


# ---------------------------------------------------------------- finding things
def test_index(proj):
    (proj / "web.ts").write_text("export class Basket {\n  addItem(x: number): void {\n  }\n}\nexport const fullPrice = (a: number) => a * 2;\nfunction plain() {}\n")
    (proj / "m.rs").write_text("pub struct Till;\nimpl Till {\n    pub fn open_till(&self) {}\n}\n")
    (proj / "m.go").write_text("package m\nfunc (t *Till) Close() {}\ntype Till struct {}\n")
    (proj / "m.c").write_text("static int add_up(int a,\n  int b)\n{\n}\nint later(int);\n")
    (proj / "pic.png").write_bytes(b"\x89PNG\0")
    i = index.Index(str(proj))
    assert i.sync() == 9 and i.sync() == 0
    named = {(f.symbol, f.kind, f.name) for n in ("Basket", "addItem", "fullPrice", "plain", "Till", "open_till", "Close", "add_up", "Cart", "total") for f in i.symbol(n, whole=True)}
    assert {("Basket", "class", "web.ts"), ("addItem", "method", "web.ts"), ("fullPrice", "function", "web.ts"), ("plain", "function", "web.ts"), ("Till", "class", "m.rs"),
            ("Till", "class", "m.go"), ("open_till", "function", "m.rs"), ("Close", "function", "m.go"), ("add_up", "function", "m.c"), ("Cart", "class", "src/cart.py"),
            ("total", "method", "src/cart.py")} <= named
    f = i.search("sum items")[0]
    assert (f.name, f.line) == ("src/cart.py", 6)
    assert i.search("user name")[0].name == "src/cart.py"      # getUserName
    assert i.names("cart") == ["src/cart.py", "test_cart.py"] and not i.search("zebra") and not i.search('" OR *')
    (proj / "src/cart.py").write_text("def other(): pass\n")
    (proj / "m.go").unlink()
    assert i.sync() == 2 and not i.symbol("Cart", whole=True) and i.symbol("other") and "m.go" not in i.names("m.go")


def test_index_speed(home):
    d = home / "big"
    d.mkdir()
    for n in range(1500):
        (d / f"f{n}.py").write_text("\n".join(f"def func_{n}_{k}(a, b):\n    return a + b * {k}\n" for k in range(12)))
    t = time.monotonic()
    i = index.Index(str(d))
    i.sync()
    first, t = time.monotonic() - t, time.monotonic()
    i.sync()
    again, t = time.monotonic() - t, time.monotonic()
    assert i.search("func_700_3")[0].name == "f700.py"
    p = checkpoint.Checkpoints(str(d))
    look, t = time.monotonic() - t, time.monotonic()
    p.take()
    take, t = time.monotonic() - t, time.monotonic()
    p.take()
    print(f"\nSPEED 1,500 files: index {first:.2f}s, again {again:.3f}s, search {look:.3f}s, checkpoint {take:.2f}s, again {time.monotonic() - t:.3f}s")
    assert first < 20 and again < 2


# ---------------------------------------------------------------- the model's tools
def test_swap():
    t = "def a():\n    x = 1\n    return x\n\n\ndef b():\n    x = 1\n"
    assert coding.swap(t, "return x", "return 2") == t.replace("return x", "return 2")
    with pytest.raises(ToolError, match="2 times"):
        coding.swap(t, "x = 1", "x = 2")
    assert coding.swap(t, "x = 1", "x = 2", True).count("x = 2") == 2
    assert coding.swap(t, "x = 1  \nreturn x", "y = 1\nreturn y") == t.replace("    x = 1\n    return x", "    y = 1\n    return y")       # lost its indentation
    assert coding.swap("a\r\nb\r\n", "a\nb", "a\nc") == "a\r\nc\r\n"
    for old, new in (("nope", "x"), ("", "x"), ("return x", "return x")):
        with pytest.raises(ToolError):
            coding.swap(t, old, new)


class User:
    def __init__(self, answer=approve.ONCE):
        self.answer, self.asked = answer, []

    def __call__(self, kind, v):
        if kind == "ask":
            self.asked.append(v)
            v.reply(self.answer)


@pytest.fixture
def make(proj, home):
    def go(**kw):
        s = coding.Session(str(proj), **kw)
        c = coding.Coder(s, check=lambda _p: [])
        b = toolbox.Toolbox(builtin.Place(lambda: str(proj)), undo.Undo(home / "u"), own=c.tools(), copies=False)
        b.s = s
        return b
    return go


def use(b, name, answer=approve.ONCE, **args):
    u = User(answer)
    out, ok = b.call(name, args, u, threading.Event())
    return out, ok, u


def test_modes(make, proj):
    b = make(mode="plan")
    assert set(b.all) == {"list_files", "read_file", "search_code", "make_plan"}
    out, ok, u = use(b, "make_plan", steps=["1. Look", "- Fix it"])
    assert ok and "wait" in out and [s["text"] for s in b.s.plan] == ["Look", "Fix it"] and not b.s.agreed and not u.asked
    b = make(mode="ask")
    out, ok, u = use(b, "edit_file", approve.NO, path="src/cart.py", old=") + 1", new=")")
    assert not ok and "-        return sum(self.items) + 1" in u.asked[0].detail and "+        return sum(self.items)" in u.asked[0].detail and "+ 1" in (proj / "src/cart.py").read_text()
    b = make(mode="edits")
    out, ok, u = use(b, "edit_file", path="src/cart.py", old=") + 1", new=")")
    assert ok and not u.asked and "+ 1" not in (proj / "src/cart.py").read_text()
    out, ok, u = use(b, "run_command", approve.NO, command="ls")
    assert not ok and len(u.asked) == 1                       # commands ask in every mode
    b.s.net = True
    assert "WITH internet" in coding.Coder(b.s).tools()[6].warning


def test_tools_stay_inside(make, proj, home):
    b = make(mode="edits")
    (home / "out").write_text("theirs")
    os.symlink(home / "out", proj / "l")
    for p in ("../out", "/etc/passwd", "l", ".git/config", "src/../../out", "~/x/../../out"):
        for name, args in (("read_file", {}), ("write_file", {"text": "x"}), ("edit_file", {"old": "theirs", "new": "x"}), ("delete_file", {})):
            assert not use(b, name, path=p, **args)[1], (name, p)
    assert (home / "out").read_text() == "theirs"
    assert use(b, "read_file", path=str(proj / "README.md"))[1] and "Did you mean: src/cart.py" in use(b, "read_file", path="cart.py")[0]


def test_edit_tells_of_mistakes_and_plan_ticks(make, proj):
    b = make(mode="edits", plan=[{"text": "One", "state": "todo"}, {"text": "Two", "state": "todo"}])
    assert "Line 1" in use(b, "write_file", path="a/new.py", text="def x(:\n")[0]
    assert "tried exactly this" in [use(b, "edit_file", path="README.md", old="zz", new="y")[0] for _ in range(2)][1]
    assert "step 2: Two" in use(b, "plan_step", number=1, state="done")[0] and "Every step" in use(b, "plan_step", number=2, state="done")[0]
    assert not use(b, "plan_step", number=3, state="done")[1] and [s["state"] for s in b.s.plan] == ["done", "done"]
    assert "2. [done] Two" in b.s.words()
    s = coding.Session.load(b.s.dump())
    assert s == b.s and coding.Session.load("") is None
    out = use(b, "read_file", path="src/cart.py", from_line=5, lines=2)[0]
    assert out.startswith("[lines 5 to 6 of") and "def total" in out
    assert "Defined here:\nsrc/cart.py:5" in use(b, "search_code", words="total()")[0]


@boxed
def test_command_and_hook(make, proj):
    b = make(mode="edits", after="echo '# tidy' >> {file}")
    out, ok, u = use(b, "write_file", path="n 'q'.py", text="x = 1\n")
    assert ok and (proj / "n 'q'.py").read_text() == "x = 1\n# tidy\n"
    out, ok, u = use(b, "run_command", command="python3 -m unittest")
    assert not ok and "AssertionError" in out and "Exit code 1" in out


def test_which_folders(home, proj):
    assert coding.outside(str(proj)) is None
    for bad in ("/", str(home), "/etc", str(home / "none"), str(home / ".ssh")):
        (home / ".ssh").mkdir(exist_ok=True)
        assert coding.outside(bad), bad


def test_a_tiny_project_goes_with_the_question(home):
    d = home / "tiny"
    d.mkdir()
    (d / "a.py").write_text("x = 1\n")
    (d / ".env").write_text("KEY=hidden\n")
    (d / "site.key").write_text("hidden\n")
    (d / "p.bin").write_bytes(b"\0\1")
    os.symlink("/etc/hostname", d / "link.txt")
    s = coding.Session(str(d))
    assert "--- a.py\nx = 1" in s.words() and "hidden" not in s.words() and "--- link.txt" not in s.words() and "--- p.bin" not in s.words()
    (d / "a.py").write_text("x = 1\n" * 600)                 # too much: only the names
    assert "x = 1" not in s.words() and "a.py" in s.words()
