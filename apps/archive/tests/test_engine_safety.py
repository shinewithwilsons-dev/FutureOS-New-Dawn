"""Passwords, archives that try to do harm, stopping, full disks, and the window."""
import gzip
import io
import json
import os
import shutil
import signal
import stat
import struct
import subprocess
import tarfile
import threading
import time
import zipfile
import zlib
from pathlib import Path

import pytest

from future_archive import core, engine
from helpers import FORMATS, LOCKED, left, look

ENGINE = engine.find()
pytestmark = pytest.mark.skipif(not ENGINE, reason="the engine is not built")


# ------------------------------------------------------------------------------------------ passwords
@pytest.mark.parametrize("fmt", LOCKED)
def test_wrong_password(tree, tmp_path, fmt):
    a = core.create([tree], tmp_path / f"a.{fmt}", password="right")
    for bad in (None, "wrong", "Right"):
        with pytest.raises(core.ArchiveError, match="Wrong or missing password"):
            core.extract(a, tmp_path / "o", bad, scan=False)
        assert not (tmp_path / "o").exists()
    if fmt == "7z":                                        # the names are secret too
        with pytest.raises(core.ArchiveError, match="password"):
            core.list_entries(a)
        assert "run.sh".encode("utf-16le") not in a.read_bytes()
    else:
        assert any(e.encrypted for e in core.list_entries(a))
    assert b"#!/bin/sh" not in a.read_bytes()


def test_changed_encrypted_data_is_noticed(tmp_path):
    (tmp_path / "a.bin").write_bytes(os.urandom(3 << 20))
    a = core.create([tmp_path / "a.bin"], tmp_path / "a.zip", password="p")
    b = bytearray(a.read_bytes())
    b[2 << 20] ^= 1
    a.write_bytes(b)
    with pytest.raises(core.ArchiveError):
        core.extract(a, tmp_path / "o", "p", scan=False)
    assert not (tmp_path / "o").exists()


def test_password_is_not_on_the_command_line(tree, tmp_path, monkeypatch):
    seen, real = [], subprocess.Popen
    monkeypatch.setattr(engine.subprocess, "Popen", lambda cmd, **k: (seen.append([str(x) for x in cmd]), real(cmd, **k))[1])
    core.create([tree / "run.sh"], tmp_path / "a.zip", password="hunter2-xyz")
    assert seen and not any("hunter2-xyz" in x for c in seen for x in c)


# ------------------------------------------------------------------------------- archives that do harm
BAD_NAMES = ["../evil.txt", "a/../../evil.txt", "/tmp/evil-from-archive.txt", "ok/../../../evil.txt"]


def make_tar(path, *members):
    with tarfile.open(path, "w:gz") as t:
        for name, kind, data in members:
            i = tarfile.TarInfo(name)
            if kind == "file":
                i.size = len(data)
                t.addfile(i, io.BytesIO(data))
            else:
                i.type, i.linkname = {"link": tarfile.SYMTYPE, "hard": tarfile.LNKTYPE, "fifo": tarfile.FIFOTYPE, "dev": tarfile.CHRTYPE}[kind], data
                t.addfile(i)
    return path


@pytest.mark.parametrize("name", BAD_NAMES)
@pytest.mark.parametrize("fmt", ["zip", "7z", "tar.gz"])
def test_path_traversal_is_refused(tmp_path, fmt, name):
    a = tmp_path / f"a.{fmt}"
    if fmt == "zip":
        with zipfile.ZipFile(a, "w") as z:
            z.writestr("good.txt", "x")
            z.writestr(name, "evil")
    elif fmt == "7z":
        py7zr = pytest.importorskip("py7zr")
        with py7zr.SevenZipFile(a, "w") as z:
            z.writestr("x", "good.txt")
            z.writestr("evil", "placeholder")
            z.files.files_list[-1]["filename"] = name
    else:
        make_tar(a, ("good.txt", "file", b"x"), (name, "file", b"evil"))
    with pytest.raises(core.ArchiveError, match="Blocked unsafe path"):
        core.extract(a, tmp_path / "deep" / "o", scan=False)
    assert left(tmp_path) == [f"a.{fmt}", "deep"] and not os.path.exists("/tmp/evil-from-archive.txt")


def zip_with_links(path, *members):
    with zipfile.ZipFile(path, "w") as z:
        for name, kind, data in members:
            i = zipfile.ZipInfo(name)
            i.create_system = 3
            i.external_attr = ((stat.S_IFLNK if kind == "link" else stat.S_IFREG) | 0o777) << 16
            z.writestr(i, data)
    return path


@pytest.mark.parametrize("make", [zip_with_links, make_tar])
def test_nothing_is_written_through_a_link(tmp_path, make):
    out = tmp_path / "outside"
    out.mkdir()
    a = make(tmp_path / ("a.zip" if make is zip_with_links else "a.tar.gz"),
             ("door", "link", str(out)), ("door/evil.txt", "file", b"evil"), ("abs", "link", "/etc/passwd"),
             ("up", "link", "../../outside"), ("d/one", "link", ".."), ("two", "link", "d/one/.."), ("three", "link", "d/../two/outside"),
             ("fine", "link", "d"))
    notes = []
    core.extract(a, tmp_path / "x" / "o", scan=False, notes=notes)
    o = tmp_path / "x" / "o"
    assert left(out) == []
    assert (o / "door" / "evil.txt").read_bytes() == b"evil" and not (o / "door").is_symlink()
    for p in o.rglob("*"):
        assert p.resolve().is_relative_to(o), p
    assert os.readlink(o / "fine") == "d"
    assert len(notes) >= 4 and any("two" in n for n in notes)


def test_a_link_that_was_there_before_is_not_followed_out(tmp_path):
    (tmp_path / "outside").mkdir()
    (tmp_path / "o").mkdir()
    (tmp_path / "o" / "door").symlink_to(tmp_path / "outside")
    (tmp_path / "o" / "note.txt").symlink_to(tmp_path / "outside" / "note.txt")
    a = tmp_path / "a.zip"
    with zipfile.ZipFile(a, "w") as z:
        z.writestr("note.txt", "new")
    core.extract(a, tmp_path / "o", scan=False)
    assert (tmp_path / "o" / "note.txt").read_text() == "new" and left(tmp_path / "outside") == []
    with zipfile.ZipFile(a, "w") as z:
        z.writestr("door/evil.txt", "evil")
    with pytest.raises(core.ArchiveError, match="Blocked"):
        core.extract(a, tmp_path / "o", scan=False)
    assert left(tmp_path / "outside") == []


def test_devices_and_foreign_hard_links(tmp_path):
    notes = []
    a = make_tar(tmp_path / "a.tar.gz", ("pipe", "fifo", ""), ("dev", "dev", ""), ("a", "file", b"x"), ("b", "hard", "a"))
    core.extract(a, tmp_path / "o", scan=False, notes=notes)
    assert left(tmp_path / "o") == ["a", "b"] and len(notes) == 2 and (tmp_path / "o" / "b").read_bytes() == b"x"
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "mine").write_text("mine")
    a = make_tar(tmp_path / "b.tar.gz", ("b", "hard", "mine"))
    with pytest.raises(core.ArchiveError):
        core.extract(a, tmp_path / "p", scan=False)
    assert left(tmp_path / "p") == ["mine"]


def test_hard_links_stay_one_file(tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a").write_bytes(b"z" * 5000)
    os.link(tmp_path / "s" / "a", tmp_path / "s" / "b")
    a = core.create([tmp_path / "s"], tmp_path / "a.tar.gz")
    core.extract(a, tmp_path / "o", scan=False)
    assert (tmp_path / "o/s/a").stat().st_ino == (tmp_path / "o/s/b").stat().st_ino


def test_special_powers_are_taken_away(tmp_path):
    with tarfile.open(tmp_path / "a.tar", "w") as t:
        i = tarfile.TarInfo("su")
        i.mode = 0o6777
        t.addfile(i)
    core.extract(tmp_path / "a.tar", tmp_path / "o", scan=False)
    assert (tmp_path / "o" / "su").stat().st_mode & 0o7777 == 0o755


def bomb_zip(path, mb):
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    zero, crc = bytes(1 << 24), 0
    data = b""
    for _ in range(mb // 16):
        data += c.compress(zero)
        crc = zlib.crc32(zero, crc)
    data += c.flush()
    n = (mb // 16) << 24
    zi = struct.pack("<HHQQ", 1, 16, n, len(data))
    mid = struct.pack("<HHHHHIII", 45, 0, 8, 0, 33, crc, 0xFFFFFFFF, 0xFFFFFFFF)
    head = b"PK\x03\x04" + mid + struct.pack("<HH", 8, len(zi)) + b"zero.bin" + zi + data
    cd = b"PK\x01\x02\x2d\x03" + mid + struct.pack("<HHHHHII", 8, len(zi), 0, 0, 0, 0o644 << 16, 0) + b"zero.bin" + zi
    path.write_bytes(head + cd + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, len(cd), len(head), 0))
    return path


def test_zip_bomb_is_flagged(tmp_path):
    a = bomb_zip(tmp_path / "a.zip", 1200)
    assert a.stat().st_size < 3_000_000
    with pytest.raises(core.Bomb, match="trap"):
        core.extract(a, tmp_path / "o", scan=False)
    assert not (tmp_path / "o").exists()


def test_tar_bomb_is_flagged_while_unpacking(tmp_path):
    a = tmp_path / "a.tar.gz"
    i = tarfile.TarInfo("zero.bin")
    i.size = 3 << 30
    with gzip.open(a, "wb", 1) as g:
        g.write(i.tobuf())
        for _ in range(3 * 64):
            g.write(bytes(1 << 24))
        g.write(bytes(1024))
    if shutil.disk_usage(tmp_path).free < 2 << 30:
        pytest.skip("not enough room")
    with pytest.raises(core.Bomb):
        core.extract(a, tmp_path / "o", scan=False)
    assert not (tmp_path / "o").exists()


def test_zip_that_lies_about_its_size(tmp_path):
    a = tmp_path / "a.zip"
    with zipfile.ZipFile(a, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a", b"\0" * 5_000_000)
    a.write_bytes(a.read_bytes().replace(struct.pack("<I", 5_000_000), struct.pack("<I", 50)))
    with pytest.raises(core.ArchiveError, match="more than it says"):
        core.extract(a, tmp_path / "o", scan=False)
    assert not (tmp_path / "o").exists()


def test_zip_with_overlapping_files(tmp_path):
    a = tmp_path / "a.zip"
    with zipfile.ZipFile(a, "w") as z:
        z.writestr("a", b"x" * 1000)
        z.writestr("b", b"x" * 1000)
        z.filelist[1].header_offset = 0
    with pytest.raises(core.ArchiveError, match="overlap"):
        core.extract(a, tmp_path / "o", scan=False)


def test_damaged_archives(tree, tmp_path):
    """Cut off, and with bytes changed: always a clear answer, never a crash, and nothing left behind."""
    crashed = []
    for fmt in FORMATS:
        a = core.create([tree / "deep"], tmp_path / f"a.{fmt}")
        good = a.read_bytes()
        cases = [good[:len(good) * n // 5] for n in range(5)]
        for n in range(24):
            b = bytearray(good)
            for k in range(3):
                b[(n * 7919 + k * 104729) * 31 % len(b)] ^= 1 + n * 9 % 255
            cases.append(bytes(b))
        for n, b in enumerate(cases):
            a.write_bytes(b)
            r = subprocess.run([ENGINE, "extract", a, tmp_path / "o"], capture_output=True, text=True, timeout=30)
            last = json.loads(r.stdout.splitlines()[-1]) if r.stdout else {"t": "nothing"}
            if last["t"] not in ("done", "error") or r.stderr:
                crashed.append((fmt, n, r.returncode, r.stderr[-300:]))
            if last["t"] == "error" and (tmp_path / "o").exists():
                crashed.append((fmt, n, "left something behind"))
            shutil.rmtree(tmp_path / "o", ignore_errors=True)
    assert not crashed


# ---------------------------------------------------------------------------- stopping, and a full disk
@pytest.mark.parametrize("fmt", FORMATS)
def test_cancel(tmp_path, fmt):
    src = tmp_path / "src"
    src.mkdir()
    for i in range(8):
        (src / f"{i}.bin").write_bytes(os.urandom(1 << 20) * (4 if fmt in ("7z", "tar.xz") else 12))
    with open(src / "0.hole", "wb") as f:                   # takes no room, but keeps every packer busy long enough
        f.truncate(6 << 30)
    old = tmp_path / f"a.{fmt}"
    old.write_text("the older archive")
    stop, stopped = threading.Event(), []

    def now(done, total, name):
        if done and not stopped:
            stopped.append(time.time())
            stop.set()
    with pytest.raises(core.Cancelled):
        core.create([src], old, progress=now, cancel=stop, level=9)
    assert time.time() - stopped[0] < 2
    assert old.read_text() == "the older archive" and left(tmp_path) == sorted([f"a.{fmt}", "src", "src/0.hole", *[f"src/{i}.bin" for i in range(8)]])
    (src / "0.hole").unlink()
    core.create([src], old, level=0)
    p = subprocess.Popen([ENGINE, "extract", old, tmp_path / "o"], stdout=subprocess.PIPE, text=True)
    while not (tmp_path / "o").exists() and p.poll() is None:
        time.sleep(.002)
    p.send_signal(signal.SIGTERM)
    last = json.loads(p.communicate()[0].splitlines()[-1])
    assert last["t"] == "error" and last["kind"] == "cancelled" and not (tmp_path / "o").exists()
    shutil.rmtree(src)
    old.unlink()


@pytest.fixture
def tiny_disk():
    """A 40 MB disk, given by the script that runs the tests (it needs root to make one)."""
    d = Path(os.environ.get("FUTURE_ARCHIVE_TINY_DISK", "/nowhere"))
    if not d.is_dir():
        pytest.skip("no tiny disk")
    yield d
    for p in d.iterdir():
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()


@pytest.mark.parametrize("fmt", FORMATS)
def test_full_disk(tmp_path, tiny_disk, fmt):
    src = tmp_path / "src"
    src.mkdir()
    for i in range(30):
        (src / f"{i}.bin").write_bytes(os.urandom(2 << 20))
    a = core.create([src], tmp_path / f"a.{fmt}", level=0)
    (tiny_disk / "o").mkdir()
    (tiny_disk / "o" / "mine.txt").write_text("mine")
    with pytest.raises(core.ArchiveError, match="(?i)full|not enough room"):
        core.extract(a, tiny_disk / "o", scan=False)
    assert left(tiny_disk) == ["o", "o/mine.txt"]
    with pytest.raises(core.ArchiveError, match="full"):
        core.create([src], tiny_disk / f"b.{fmt}")
    assert left(tiny_disk) == ["o", "o/mine.txt"]


def test_failure_keeps_the_files_that_were_there(tmp_path):
    a = tmp_path / "a.zip"
    with zipfile.ZipFile(a, "w") as z:
        z.writestr("letter.txt", "from the archive")
        z.writestr("other.txt", "y" * 300)
    b = a.read_bytes()
    (tmp_path / "o").mkdir()
    (tmp_path / "o" / "letter.txt").write_text("mine")
    a.write_bytes(b.replace(b"y" * 300, b"z" * 300))
    with pytest.raises(core.ArchiveError):
        core.extract(a, tmp_path / "o", scan=False)
    assert left(tmp_path / "o") == ["letter.txt"] and (tmp_path / "o" / "letter.txt").read_text() == "mine"
    a.write_bytes(b)
    core.extract(a, tmp_path / "o", scan=False)
    assert (tmp_path / "o" / "letter.txt").read_text() == "from the archive"


# --------------------------------------------------------------------------------------- the small things
def test_archive_inside_the_folder_that_is_packed(tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "a").write_text("a")
    for _ in range(2):
        a = core.create([tmp_path / "s"], tmp_path / "s" / "all.zip")
        assert [e.name for e in core.list_entries(a)] == ["s/", "s/a"]


def test_same_name_twice_and_outside_links(tmp_path):
    for d in ("x", "y"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "note.txt").write_text(d)
    (tmp_path / "x" / "l").symlink_to("../y/note.txt")
    a = core.create([tmp_path / "x" / "note.txt", tmp_path / "y" / "note.txt", tmp_path / "x"], tmp_path / "a.zip")
    core.extract(a, tmp_path / "o", scan=False)
    o = tmp_path / "o"
    assert (o / "note.txt").read_text() == "x" and (o / "note (2).txt").read_text() == "y"
    assert (o / "x" / "l").read_text() == "y" and not (o / "x" / "l").is_symlink()


def test_missing_source(tmp_path):
    with pytest.raises(core.ArchiveError, match="Not found"):
        core.create([tmp_path / "nope"], tmp_path / "a.zip")
    assert left(tmp_path) == []


def test_names_that_are_not_text(tmp_path):
    n = os.fsdecode(b"caf\xe9.txt")
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / n).write_text("x")
    a = core.create([tmp_path / "s"], tmp_path / "a.tar.gz")
    assert core.list_entries(a)[1].name == "s/" + n
    core.extract(a, tmp_path / "o", scan=False)
    assert (tmp_path / "o" / "s" / n).read_text() == "x"


def test_more_than_65535_files(tmp_path, python):
    with tarfile.open(tmp_path / "many.tar", "w") as t:
        for i in range(66_000):
            t.addfile(tarfile.TarInfo(f"m/{i // 1000}/{i}"))
    core.extract(tmp_path / "many.tar", tmp_path, scan=False)
    a = core.create([tmp_path / "m"], tmp_path / "a.zip")
    n = len(core.list_entries(a))
    python()
    assert n == len(core.list_entries(a)) > 66_000


def test_shield_checks_what_the_engine_unpacked(tree, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(core, "scan_with_shield", lambda folder, names: asked.append((folder, set(names))))
    a = core.create([tree / "deep", tree / "run.sh"], tmp_path / "a.zip")
    (tmp_path / "o").mkdir()
    (tmp_path / "o" / "older").write_text("x")
    core.extract(a, tmp_path / "o")
    folder, names = asked[0]
    assert folder == (tmp_path / "o").resolve()
    assert names == {str(folder / x) for x in left(folder) if x != "older"}


def test_falls_back_to_python(tree, tmp_path, monkeypatch):
    fake = tmp_path / "fake"
    fake.write_text("#!/bin/sh\necho oh no >&2\nexit 134\n")
    fake.chmod(0o755)
    for exe in (str(fake), "off", str(tmp_path / "missing")):
        monkeypatch.setenv("FUTURE_ARCHIVE_ENGINE", exe)
        a = core.create([tree / "run.sh"], tmp_path / "a.zip")
        core.extract(a, tmp_path / "o", scan=False)
        assert (tmp_path / "o" / "run.sh").read_text() == "#!/bin/sh\n"
    assert "tar.zst" not in core.formats()


def test_window_asks_before_a_bomb_and_can_be_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from future_archive.gui import Window
    app = QApplication.instance() or QApplication([])
    a, said = bomb_zip(tmp_path / "a.zip", 1200), []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *x: str(tmp_path / "o"))
    monkeypatch.setattr(QMessageBox, "information", lambda *x: said.append(x[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *x: (said.append(x[2]), QMessageBox.No)[1])
    w = Window(str(a))
    w.extract_current()
    assert len(said) == 1 and "trap" in said[0] and not (tmp_path / "o").exists()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QProgressDialog, QPushButton
    monkeypatch.setattr(QMessageBox, "warning", lambda *x: (said.append(x[2]), QMessageBox.Yes)[1])
    monkeypatch.setattr(core, "scan_with_shield", lambda *x: pytest.fail("it was stopped"))

    def press():
        box = (w.findChildren(QProgressDialog) or [None])[-1]        # the first one may still be on its way out
        if box and (tmp_path / "o").exists():
            box.findChild(QPushButton).click()
        else:
            QTimer.singleShot(20, press)
    QTimer.singleShot(20, press)
    w.extract_current()
    assert len(said) == 2 and not (tmp_path / "o").exists()
    w.close()
    app.processEvents()
