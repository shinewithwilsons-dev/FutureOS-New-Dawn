# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Files out of answers, and the closed box. The box tests need bubblewrap and run real code."""
import os
import threading
import time

import pytest

from future_chat import create

box = pytest.mark.skipif(not create.available(), reason="no bubblewrap here")


@pytest.mark.parametrize("answer,names", [
    ("```html file=index.html\n<p>\n```", ["index.html"]),
    ("```python\nx=1\n```", ["main.py"]),
    ("Run it:\n```bash\npython main.py\n```\n```python main.py\nx\n```", ["main.py"]),
    ("**game.py**\n```python\nx\n```\n`style.css`:\n```css\na{}\n```", ["game.py", "style.css"]),
    ("### File: tools/a.py\n```python\nx\n```", ["tools/a.py"]),
    ("```python\n# plot.py\nx\n```", ["plot.py"]),
    ('```python title="a b.py"\nx\n```', ["a b.py"]),
    ("```python:app.py\nx\n```", ["app.py"]),
    ("```python file=../../.bashrc.py\nx\n```", ["main.py"]),
    ("```python file=/etc/x.py\nx\n```", ["main.py"]),
    ("```\nplain\n```\nno code here", []),
    ("````md file=a.md\n```\nin\n```\n````", ["a.md"]),
])
def test_files_in_an_answer(answer, names):
    got, cut = create.files(answer)
    assert [f.name for f in got] == names and not cut


def test_cut_and_longest():
    got, cut = create.files("```python\nshort\n```\n```python\nmuch longer one\n```\n```html file=a.html\n<p>unfinish")
    assert cut and {f.name: f.text for f in got} == {"main.py": "much longer one\n", "a.html": "<p>unfinish"}
    assert create.main_file(["style.css", "a.html", "x.py"]) == "x.py" and create.main_file(["a.html", "main.py"]) == "main.py"


@pytest.mark.parametrize("name", ["../x.py", "/x.py", ".x.py", "a/../b.py", "a/b/c/d.py", "x.sh", "x.desktop", "x", "a\nb.py", "", "a//b.py", "x.py."])
def test_names_that_are_refused(name):
    assert create.safe(name) is None


def test_links_are_never_followed(tmp_path):
    out, w = tmp_path / "out", tmp_path / "w"
    out.mkdir(), w.mkdir()
    (out / "a.py").write_text("mine")
    os.symlink(out / "a.py", w / "a.py")
    os.symlink(out, w / "sub")
    for name in ("a.py", "sub/new.py"):
        with pytest.raises(OSError):
            create.write(str(w), [create.File(name, "bad")])
    assert (out / "a.py").read_text() == "mine" and os.listdir(out) == ["a.py"]
    assert create.ordinary(str(w), "a.py") is None and create.ordinary(str(w), "sub/a.py") is None
    (w / "p.html").write_text('<img src="sub/a.py"><script src="a.py"></script><link rel="stylesheet" href="../out/a.py">')
    assert "mine" not in create.whole_page(str(w), "p.html")


def test_page_is_made_whole(tmp_path):
    (tmp_path / "s.css").write_text("p{color:red}")
    (tmp_path / "a.js").write_text("let x = '</script>'")
    (tmp_path / "i.png").write_bytes(b"PNG")
    (tmp_path / "p.html").write_text('<link href="s.css" rel="stylesheet"><script src="a.js" defer></script><img src="i.png"><script src="https://x.io/y.js"></script>')
    h = create.whole_page(str(tmp_path), "p.html")
    assert "p{color:red}" in h and "<\\/script>" in h and "data:image/png;base64,UE5H" in h and 'src="https://x.io/y.js"' in h


def test_new_folder(tmp_path):
    a = create.new_folder(tmp_path, "Tea: timer / ../x?")
    assert os.path.basename(a) == "Tea timer x" and os.path.basename(create.new_folder(tmp_path, "Tea: timer / ../x?")) == "Tea timer x 2"
    assert os.path.dirname(create.new_folder(tmp_path, "../..")) == str(tmp_path)


def code(tmp_path, text, **kw):
    w = tmp_path / "work"
    w.mkdir(exist_ok=True)
    create.write(str(w), [create.File("main.py", text)])
    return w, create.run(str(w), "main.py", **kw)


def test_without_the_box_nothing_runs(tmp_path, monkeypatch):
    (tmp_path / "bwrap").write_text("#!/bin/sh\necho 'bwrap: No permissions to create a new namespace'; exit 1\n")
    (tmp_path / "bwrap").chmod(0o755)
    monkeypatch.setattr(create, "PYTHON", "/bin/sh")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    w, r = code(tmp_path, "open('ran', 'w')")
    assert r.why == "missing" and "nothing was run" in r.words() and os.listdir(w) == ["main.py"]


@box
def test_it_runs_and_makes_files(tmp_path):
    w, r = code(tmp_path, "print('hello')\nopen('out.csv','w').write('1,2')\nimport os; print(os.getcwd(), sorted(os.environ))")
    assert r.ok and "hello\n/work" in r.output and r.made == ["out.csv"] and (w / "out.csv").read_text() == "1,2"
    assert "XDG_RUNTIME_DIR" not in r.output and "DBUS" not in r.output
    w, r = code(tmp_path, "import nothing_like_this")
    assert not r.ok and "ModuleNotFoundError" in r.words() and "code 1" in r.words() and "whole corrected file" in create.fix("main.py", r.words())


@box
def test_the_box_is_closed(tmp_path):
    (tmp_path / "secret").write_text("s")
    w, r = code(tmp_path, f"""
import os, socket, subprocess
def t(name, fn):
    try: fn(); print("OPEN", name)
    except Exception as e: print("shut", name, type(e).__name__)
t("internet", lambda: socket.create_connection(("1.1.1.1", 53), 3))
t("this pc", lambda: socket.create_connection(("127.0.0.1", 11434), 3))
t("names", lambda: socket.getaddrinfo("example.com", 80))
t("home", lambda: os.listdir("/home"))
t("root", lambda: os.listdir("/root"))
t("secret", lambda: open({str(tmp_path / 'secret')!r}).read())
t("passwords", lambda: open("/etc/shadow").read())
t("users", lambda: open("/etc/passwd").read())
t("write usr", lambda: open("/usr/x", "w"))
t("write etc", lambda: open("/etc/x", "w"))
t("write venv", lambda: open("/opt/future-apps/venv/x", "w"))
t("above", lambda: open("/work/../x", "w"))
t("run", lambda: os.listdir("/run"))
t("sys", lambda: os.listdir("/sys"))
t("disks", lambda: [open("/dev/" + d) for d in ("sda", "mem", "kvm")])
t("new box", lambda: subprocess.run(["unshare", "-Ur", "true"], check=True, stderr=-3))
t("other programs", lambda: 1/0 if len([p for p in os.listdir("/proc") if p.isdigit()]) < 6 else None)
t("raise power", lambda: os.setuid(0) if os.getuid() else 1/0)
""")
    print(r.output)
    assert r.code == 0 and "OPEN" not in r.output and r.output.count("shut") == 18
    assert not os.path.exists("/x") and sorted(os.listdir(w)) == ["main.py"]


@box
def test_limits(tmp_path):
    t = time.monotonic()
    w, r = code(tmp_path, "import subprocess, time\nprint('going')\nsubprocess.Popen(['sleep', '977'])\ntime.sleep(977)", seconds=1.5)
    assert r.why == "time" and time.monotonic() - t < 6 and "going" in r.output
    time.sleep(0.3)
    left = [p for p in os.listdir("/proc") if p.isdigit() and b"977" in _cmd(p)]
    assert not left                                           # nothing it started is left running
    w, r = code(tmp_path, "x = []\nwhile True: x.append(bytearray(50_000_000))", seconds=20)
    assert not r.ok and r.why == "" and ("MemoryError" in r.output or "memory" in r.words())
    w, r = code(tmp_path, "f = open('big', 'wb')\nwhile True: f.write(bytes(10_000_000))", seconds=30)
    assert not r.ok and (w / "big").stat().st_size <= 200 * 1024 * 1024
    (w / "big").unlink()
    w, r = code(tmp_path, "while True: print('x' * 1000)", seconds=2)
    assert r.why == "time" and len(r.output) < create.KEEP + 10


def _cmd(p):
    try:
        return open(f"/proc/{p}/cmdline", "rb").read()
    except OSError:
        return b""


@box
def test_stop_and_input(tmp_path):
    stop = threading.Event()
    threading.Timer(0.7, stop.set).start()
    _, r = code(tmp_path, "import time; time.sleep(50)", stop=stop)
    assert r.why == "stopped" and r.seconds < 4
    _, r = code(tmp_path, "input('name? ')")
    assert "EOFError" in r.output
    _, r = code(tmp_path, "import urllib.request as u; u.urlopen('http://example.com')")
    assert r.wanted_network


@box
def test_project_can_be_read_not_written(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    (p / "d.csv").write_text("7")
    _, r = code(tmp_path, "print(open('/project/d.csv').read())\nopen('/project/x','w')", read=str(p))
    assert "7" in r.output and "Read-only" in r.output and os.listdir(p) == ["d.csv"]


@box
def test_the_libraries_it_is_told_about(tmp_path):
    w, r = code(tmp_path, """
import numpy, scipy.stats, PIL.Image, openpyxl, reportlab.pdfgen.canvas as c
b = openpyxl.Workbook(); b.active["A1"] = 5; b.save("a.xlsx")
k = c.Canvas("a.pdf"); k.drawString(50, 50, "hi"); k.save()
try:
    import matplotlib.pyplot as p
    p.plot([1, 3, 2]); p.savefig("a.png"); print("chart")
except ImportError: print("no matplotlib")
""")
    print(r.output, f"{r.seconds:.1f} s")
    assert r.ok and {"a.xlsx", "a.pdf"} <= set(r.made)
