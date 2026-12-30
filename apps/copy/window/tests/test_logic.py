import json
import os

import pytest

from future_copy_window import logic
from future_copy_window.logic import State


def line(**k):
    return json.dumps(k).encode() + b"\n"


def progress(b, f=0, total=1_000_000_000, files=10, **k):
    return line(event="progress", files=f, total_files=files, bytes=b, total_bytes=total, counting=False, tidying=False, **k)


def test_speed_and_time_left():
    s = State()
    for i in range(11):
        s.feed(progress(i * 50_000_000), i * 0.5)
    assert s.speed == pytest.approx(100_000_000)
    assert s.detail() == "0 of 10 files  ·  500 MB of 1.0 GB  ·  100 MB a second  ·  about 5 seconds left"


def test_lines_cut_in_the_middle_and_rubbish():
    s, d = State(), b"rubbish\n" + progress(7) + progress(9)
    for i in range(len(d)):
        s.feed(d[i:i + 1], i)
    assert s.bytes == 9


def test_fraction():
    s = State()
    assert s.fraction is None and "still counting" in s.detail()
    s.feed(progress(0, 0, 0, 0), 0)
    assert s.fraction == 1.0                         # only empty folders
    s.feed(progress(0, 5, 0, 10), 1)
    assert s.fraction == 0.5                         # empty files count too


@pytest.mark.parametrize("n, text", [(0, "0 bytes"), (999, "999 bytes"), (1500, "2 KB"), (999_999, "1.0 MB"), (12_400_000, "12 MB"), (2_147_483_648, "2.1 GB"), (3e12, "3.0 TB")])
def test_human(n, text):
    assert logic.human(n) == text


@pytest.mark.parametrize("s, text", [(2, "a few seconds left"), (31, "about 30 seconds left"), (60, "about 1 minute left"), (600, "about 10 minutes left"), (7300, "about 2 hours left")])
def test_time_left(s, text):
    assert logic.time_left(s) == text


def test_errors_in_plain_words():
    s = State()
    s.feed(line(event="error", path="/a", kind="permission", message="Permission denied (os error 13)")
           + line(event="error", path="/b", kind="other", message="is a device or socket, which cannot be copied")
           + line(event="error", path="/c", kind="other", message="Host is down (os error 112)")
           + line(event="done", result="errors", errors=3, files=4), 0)
    assert s.problems == [("/a", "You don't have permission to read or change this."),
                          ("/b", "It is a device or socket, which cannot be copied."), ("/c", "Host is down.")]
    assert s.outcome() == "3 items could not be copied. The other 4 files were."


@pytest.mark.parametrize("move, d, text", [
    (False, dict(result="ok"), "Copied."), (True, dict(result="ok"), "Moved."),
    (False, dict(result="ok", skipped=1), "Done. 1 file already there was left alone."),
    (True, dict(result="cancelled", files=3), "Cancelled. No originals were removed."),
    (False, dict(result="cancelled", files=3), "Cancelled. 3 files were already copied."),
    (True, dict(result="disk-full"), "The disk is full. Your originals are all still there."),
    (False, {}, "Something went wrong, and the copying stopped.")])
def test_outcomes(move, d, text):
    s = State(move=move)
    s.feed(line(event="done", **d), 0)
    assert s.outcome() == text


def test_clipboard():
    f = logic.clipboard_files
    assert f(b"file:///home/a%20b/%C3%BC.txt\r\n# note\r\nfile://localhost/x\r\n", b"") == (["/home/a b/ü.txt", "/x"], False, 0)
    assert f(b"file:///a\n", b"1") == (["/a"], True, 0)
    assert f(b"smb://pc/a\nfile:///a\ntrash:/b\n", b"0") == (["/a"], False, 2)
    assert os.fsencode(f(b"file:///bad%FF", b"")[0][0]) == b"/bad\xff"        # a name that is not UTF-8


def test_copy_next_to_itself(tmp_path):
    for n in ("a.txt", "a (copy).txt", "b.tar.gz", ".hidden"):
        (tmp_path / n).touch()
    (tmp_path / "v1.5").mkdir()
    p = [str(tmp_path / n) for n in ("a.txt", "b.tar.gz", "v1.5", ".hidden")]
    jobs = logic.plan(p + ["/etc/hosts"], str(tmp_path), False)
    assert (jobs[0].sources, jobs[0].target) == (["/etc/hosts"], str(tmp_path))
    assert [os.path.basename(j.target) for j in jobs[1:]] == ["a (copy 2).txt", "b (copy).tar.gz", "v1.5 (copy)", ".hidden (copy)"]
    assert logic.plan(p, str(tmp_path), True) == []


def test_command():
    a, names = logic.command(logic.Job(["/a", "/-b\nc"], "/t"), True, "skip")
    assert a == ["--progress=json", "--stdin0", "--move", "--skip", "--", "/t"] and names == b"/a\0/-b\nc\0"
    assert "--check" in logic.command(logic.Job(["/a"], "/t"), False, check=True)[0]
