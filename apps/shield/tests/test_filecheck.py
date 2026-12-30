"""The one check shared by Shield, Archive, Mail and the Windows app runner."""
import errno
import io
import os
import subprocess
import tarfile
import zipfile

import pytest

from future_shield import filecheck as fc

EICAR = "X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-" + "STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
real = pytest.mark.skipif(not os.path.exists("/run/clamav/clamd.ctl"), reason="needs the real virus scanner")


@pytest.fixture
def limits(tmp_path, monkeypatch):
    conf = tmp_path / "clamd.conf"
    conf.write_text("MaxFileSize 10K\nMaxScanSize 40K\n")
    monkeypatch.setattr(fc, "CLAMD_CONF", conf)


@pytest.fixture
def clam(monkeypatch):
    class Clam:
        have, answers, cmds = ("clamdscan", "clamscan"), [], []
    c = Clam()
    c.answers, c.cmds = [(0, "")], []

    def run(cmd, **kw):
        c.cmds.append(cmd)
        a = c.answers[min(len(c.cmds), len(c.answers)) - 1]
        if isinstance(a, Exception):
            raise a
        return subprocess.CompletedProcess(cmd, a[0], a[1].format(f=cmd[-1]), "")
    monkeypatch.setattr(fc.shutil, "which", lambda n: "/usr/bin/" + n if n in c.have else None)
    monkeypatch.setattr(fc.subprocess, "run", run)
    return c


@pytest.mark.parametrize("text, limit", [
    ("MaxFileSize 25M\nMaxScanSize 100M", 25 << 20), ("MaxFileSize 200M\nMaxScanSize 100M", 100 << 20),
    ("MaxFileSize 0\nMaxScanSize 100m", 100 << 20), ("MaxFileSize 0\nMaxScanSize 0", 2 << 30),
    ("MaxFileSize 5000", 5000), ("#MaxFileSize 1K", 25 << 20), ("MaxFileSize lots", 25 << 20), (None, 25 << 20)])
def test_limit_comes_from_the_scanner_settings(tmp_path, monkeypatch, text, limit):
    conf = tmp_path / "c.conf"
    if text is not None:
        conf.write_text(text)
    monkeypatch.setattr(fc, "CLAMD_CONF", conf)
    assert fc.size_limit() == limit


def make(path, kind, sizes):
    if kind == "zip":
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for i, n in enumerate(sizes):
                z.writestr(f"{i}.bin", b"\0" * n)
    elif kind == "7z":
        py7zr = pytest.importorskip("py7zr")
        with py7zr.SevenZipFile(path, "w") as z:
            for i, n in enumerate(sizes):
                z.writestr(b"\0" * n, f"{i}.bin")
    else:
        with tarfile.open(path, "w:" + kind) as t:
            for i, n in enumerate(sizes):
                info = tarfile.TarInfo(f"{i}.bin")
                info.size = n
                t.addfile(info, io.BytesIO(b"\0" * n))
    return path


@pytest.mark.parametrize("kind", ["zip", "7z", "", "gz", "bz2", "xz"])
@pytest.mark.parametrize("sizes, over", [([9000, 9000], False), ([100, 10240], True), ([9000] * 5, True), ([], False)])
def test_sizes_listed_inside(tmp_path, limits, kind, sizes, over):
    assert fc.too_big_inside(make(tmp_path / "a", kind, sizes)) is over


def test_nothing_is_unpacked(tmp_path, limits, monkeypatch):
    p = make(tmp_path / "a.zip", "zip", [20000])
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda *a, **k: pytest.fail("unpacked"))
    before = sorted(os.listdir(tmp_path))
    assert fc.too_big_inside(p) and sorted(os.listdir(tmp_path)) == before


@pytest.mark.parametrize("data", [b"", b"hello", b"PK\x03\x04 broken", b"7z\xbc\xaf\x27\x1c broken"])
def test_not_an_archive(tmp_path, limits, data):
    (tmp_path / "x").write_bytes(data)
    assert fc.too_big_inside(tmp_path / "x") is False


@pytest.mark.parametrize("answers, state", [
    ([(0, "{f}: OK")], fc.CLEAN), ([(1, "{f}: Win.Test FOUND")], fc.THREAT), ([(1, "")], fc.THREAT),
    ([(1, "{f}: Heuristics.Limits.Exceeded.MaxFiles FOUND")], fc.PARTLY),
    ([(2, "ERROR: Could not connect")], fc.UNCHECKED), ([(2, ""), (0, "{f}: OK")], fc.CLEAN),
    ([(2, ""), (1, "{f}: Win.Test FOUND")], fc.THREAT), ([subprocess.TimeoutExpired("x", 1)], fc.UNCHECKED)])
def test_answers(tmp_path, limits, clam, answers, state):
    (tmp_path / "x").write_text("hi")
    clam.answers = answers
    assert fc.check(tmp_path / "x").state == state
    assert "--fdpass" in clam.cmds[0]


def test_other_reasons(tmp_path, limits, clam, monkeypatch):
    (tmp_path / "big").write_bytes(b"x" * 10240)
    assert fc.check(tmp_path / "big").state == fc.TOO_BIG
    assert fc.check(tmp_path / "gone").state == fc.UNCHECKED
    assert fc.check(make(tmp_path / "p.zip", "zip", [20000])).state == fc.PARTLY
    (tmp_path / "x").write_text("hi")
    clam.answers = [(2, "{f}: Failed to open file")]
    monkeypatch.setattr(fc, "blocked_by_realtime", lambda p: True)
    assert fc.check(tmp_path / "x").state == fc.THREAT
    clam.have = ()
    assert fc.check(tmp_path / "x").state == fc.UNCHECKED


def test_only_eperm_means_blocked(monkeypatch):
    got = []
    for code in (errno.EPERM, errno.EACCES):
        with monkeypatch.context() as m:
            def refuse(*a, **k):
                raise OSError(code, "no")
            m.setattr("builtins.open", refuse)
            got.append(fc.blocked_by_realtime("/x"))
    assert got == [True, False]


@pytest.mark.parametrize("state, yes, code", [
    (fc.CLEAN, None, fc.CLEAN), (fc.THREAT, None, fc.THREAT), (fc.TOO_BIG, True, fc.CLEAN), (fc.TOO_BIG, False, fc.DECLINED),
    (fc.PARTLY, False, fc.DECLINED), (fc.UNCHECKED, False, fc.DECLINED), (fc.UNCHECKED, True, fc.CLEAN)])
def test_command(monkeypatch, state, yes, code):
    monkeypatch.setattr(fc, "check", lambda p: fc.Result(state, "x"))
    monkeypatch.setattr(fc, "ask", lambda p, s: pytest.fail("asked") if yes is None else yes)
    assert fc.main(["--ask", "f"]) == code and fc.main(["f"]) == state and fc.main([]) == fc.UNCHECKED


def test_question_defaults_to_no(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QMessageBox
    seen = []

    def shown(box):
        seen.append((box.text(), box.standardButton(box.defaultButton()), box.standardButton(box.escapeButton())))
        return box.standardButton(box.defaultButton())
    monkeypatch.setattr(QMessageBox, "exec", shown)
    assert fc.ask("/x/setup.exe", fc.TOO_BIG) is False
    assert seen == [("This file is too big to check for viruses. Run it anyway?", QMessageBox.No, QMessageBox.No)]
    assert fc.sentence(fc.UNCHECKED).startswith("Couldn't check") and "fully" in fc.sentence(fc.PARTLY)


@real
def test_real_scanner(tmp_path):
    (tmp_path / "ok").write_text("hi")
    (tmp_path / "bad").write_text(EICAR)
    (tmp_path / "big").write_bytes(os.urandom(30_000_000))
    make(tmp_path / "pack", "zip", [20_000_000] * 8)
    assert [fc.check(tmp_path / n).state for n in ("ok", "bad", "big", "pack")] == [fc.CLEAN, fc.THREAT, fc.TOO_BIG, fc.PARTLY]
