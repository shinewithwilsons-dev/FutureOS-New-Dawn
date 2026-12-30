"""0.1.1: extracted files are really scanned, and it says so when they could not be."""
import logging
import os
import subprocess
import zipfile

import pytest

from future_archive import cli, core
from future_shield import filecheck
from future_archive.core import NotScanned, ThreatFound, extract


@pytest.fixture
def archive(tmp_path):
    p = tmp_path / "in.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("letters/password.txt", "hello")
        z.writestr("letters/b.txt", "there")
    return p


@pytest.fixture
def scanner(monkeypatch):
    """A stand-in for ClamAV. Set .rc/.out/.err to what it should answer; .cmd is what it was asked."""
    class Scanner:
        rc, out, err, cmd, have = 0, "", "", None, ("clamdscan",)
    s = Scanner()

    def run(cmd, **kw):
        s.cmd = cmd
        return subprocess.CompletedProcess(cmd, s.rc, s.out, s.err)
    monkeypatch.setattr(core.shutil, "which", lambda n: f"/usr/bin/{n}" if n in s.have else None)
    monkeypatch.setattr(core.subprocess, "run", run)
    if core.scanfiles is not None:              # these are about clamdscan; test_scan_helper.py has the helper
        monkeypatch.setattr(core.scanfiles, "helper", lambda: None)
    return s


def test_clean_scan_hands_over_open_files_and_uses_all_cores(archive, tmp_path, scanner):
    out = tmp_path / "out"
    assert extract(archive, out) == out
    assert {"--fdpass", "--multiscan"} <= set(scanner.cmd)
    assert scanner.cmd[-1] == str((out / "letters").resolve())       # only what was unpacked, not the whole folder


@pytest.mark.parametrize("rc, out, err", [
    (2, "{f}: File path check failure: Permission denied. ERROR", ""),
    (2, "{f}/b.txt: Failed to open file", ""),
    (2, "", "ERROR: Could not connect to clamd on LocalSocket /var/run/clamav/clamd.ctl: Connection refused"),
    (2, "/some/where/else: words we do not know ERROR", ""),
    (2, "", ""),
    (-9, "", ""),
])
def test_a_scan_that_fails_is_not_called_clean(archive, tmp_path, scanner, caplog, rc, out, err):
    caplog.set_level(logging.WARNING, logger="future-archive")
    dest = tmp_path / "out"
    scanner.rc, scanner.out, scanner.err = rc, out.format(f=(dest / "letters").resolve()), err
    with pytest.raises(NotScanned) as e:
        extract(archive, dest)
    assert str(e.value).startswith("Couldn't check these files for viruses")
    assert (dest / "letters" / "b.txt").exists()                     # the files are there, and the message says where
    assert str(dest.resolve()) in str(e.value)
    assert [r for r in caplog.records if r.name == "future-archive" and "Couldn't check" in r.getMessage()]


def test_no_scanner_installed(archive, tmp_path, scanner):
    scanner.have = ()
    with pytest.raises(NotScanned):
        extract(archive, tmp_path / "out")


def test_older_files_that_cannot_be_read_do_not_matter(archive, tmp_path, scanner):
    old = tmp_path / "out" / "old: notes" / "secret.db"
    old.parent.mkdir(parents=True)
    old.write_text("x")
    scanner.rc, scanner.out = 2, f"{old.resolve()}: Failed to open file"
    extract(archive, tmp_path / "out")


def test_threat_wins_over_unreadable(archive, tmp_path, scanner):
    f = (tmp_path / "out" / "letters").resolve()
    scanner.rc, scanner.out = 2, f"{f}/b.txt: Eicar-Test-Signature FOUND\n{f}/password.txt: Failed to open file"
    with pytest.raises(ThreatFound, match="Eicar"):
        extract(archive, tmp_path / "out")


def test_file_blocked_by_realtime_protection_is_a_threat(archive, tmp_path, scanner, monkeypatch):
    f = str((tmp_path / "out" / "letters" / "b.txt").resolve())
    scanner.rc, scanner.out = 2, f + ": Failed to open file"
    monkeypatch.setattr(filecheck, "blocked_by_realtime", lambda p: p == f)
    with pytest.raises(ThreatFound, match="real-time"):
        extract(archive, tmp_path / "out")


def test_slow_scanner_looks_inside_folders(archive, tmp_path, scanner):
    scanner.have = ("clamscan",)
    extract(archive, tmp_path / "out")
    assert "--recursive" in scanner.cmd and "--fdpass" not in scanner.cmd


def test_many_loose_files_scan_the_folder_once(tmp_path, scanner):
    p = tmp_path / "many.zip"
    with zipfile.ZipFile(p, "w") as z:
        for i in range(100):
            z.writestr(f"{i}.txt", "x")
    extract(p, tmp_path / "out")
    assert scanner.cmd[-1] == str((tmp_path / "out").resolve()) and scanner.cmd[-2].startswith("--")


def test_command_line_warns(archive, tmp_path, scanner, capsys):
    scanner.rc = 2
    assert cli.main(["extract", str(archive), "-o", str(tmp_path / "out")]) == 3
    io = capsys.readouterr()
    assert "Couldn't check these files for viruses" in io.err and "Extracted" not in io.out


@pytest.mark.parametrize("rc, kind, words", [(0, "information", "Extracted to"),
                                             (2, "warning", "Couldn't check these files for viruses"),
                                             (1, "warning", "found a threat")])
def test_window_tells_the_user(archive, tmp_path, scanner, monkeypatch, rc, kind, words):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from future_archive.gui import Window
    app = QApplication.instance() or QApplication([])
    f = (tmp_path / "out" / "letters" / "password.txt").resolve()
    scanner.rc = rc
    scanner.out = {0: "", 1: f"{f}: Eicar-Test-Signature FOUND", 2: f"{f}: Failed to open file"}[rc]
    said = []
    for k in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, k, lambda *a, k=k: said.append((k, a[2])))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path / "out"))
    monkeypatch.setattr(Window, "ask_password", lambda *a: pytest.fail("asked for a password"))
    w = Window(str(archive))
    w.extract_current()
    assert len(said) == 1 and said[0][0] == kind and words in said[0][1]
    w.close()
    app.processEvents()


# ------------------------------------------------------------------ files over the scanner's size limits
@pytest.fixture
def small_limit(tmp_path, monkeypatch):
    conf = tmp_path / "clamd.conf"
    conf.write_text("# x\nMaxScanSize 100M\nMaxFileSize 1K\n")
    monkeypatch.setattr(filecheck, "CLAMD_CONF", conf)


@pytest.fixture
def big_archive(tmp_path):
    p = tmp_path / "big.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("small.txt", "x" * 1023)
        z.writestr("film/movie.mkv", "x" * 1024)
    return p


def test_too_big_is_never_clean(big_archive, tmp_path, scanner, small_limit, caplog):
    caplog.set_level(logging.WARNING, logger="future-archive")
    with pytest.raises(core.TooBig) as e:
        extract(big_archive, tmp_path / "out")
    assert str(e.value).startswith("Too big to check for viruses")
    assert "movie.mkv" in str(e.value) and "small.txt" not in str(e.value)
    assert any("Too big" in r.getMessage() for r in caplog.records)


def test_big_file_that_was_there_before_does_not_matter(archive, tmp_path, scanner, small_limit):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "old.iso").write_text("x" * 5000)
    extract(archive, tmp_path / "out")


def test_threat_and_failure_come_before_too_big(big_archive, tmp_path, scanner, small_limit):
    f = (tmp_path / "out" / "small.txt").resolve()
    scanner.rc, scanner.out = 1, f"{f}: Eicar-Test-Signature FOUND"
    with pytest.raises(ThreatFound):
        extract(big_archive, tmp_path / "out")
    scanner.rc, scanner.out = 2, f"{f}: Failed to open file"
    with pytest.raises(NotScanned) as e:
        extract(big_archive, tmp_path / "out")
    assert str(e.value).startswith("Couldn't check") and "movie.mkv" in str(e.value)


def test_limit_reported_by_clamav_is_not_a_threat(archive, tmp_path, scanner):
    f = (tmp_path / "out" / "letters" / "b.txt").resolve()
    scanner.rc, scanner.out = 1, f"{f}: Heuristics.Limits.Exceeded.MaxScanSize FOUND"
    with pytest.raises(core.TooBig, match="b.txt"):
        extract(archive, tmp_path / "out")


def test_command_line_says_too_big(big_archive, tmp_path, scanner, small_limit, capsys):
    assert cli.main(["extract", str(big_archive), "-o", str(tmp_path / "out")]) == 3
    io = capsys.readouterr()
    assert "Too big to check for viruses" in io.err and "Extracted" not in io.out


def test_window_says_too_big(big_archive, tmp_path, scanner, small_limit, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from future_archive.gui import Window
    app = QApplication.instance() or QApplication([])
    said = []
    for k in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, k, lambda *a, k=k: said.append((k, a[2])))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path / "out"))
    w = Window(str(big_archive))
    w.extract_current()
    assert len(said) == 1 and said[0][0] == "warning" and said[0][1].startswith("Too big to check for viruses")
    w.close()
    app.processEvents()


EICAR = "X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-" + "STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@pytest.mark.skipif(not core.shutil.which("clamdscan") or not os.path.exists("/run/clamav/clamd.ctl"),
                    reason="needs the real virus scanner")
def test_real_scanner_30_mb_test_virus(tmp_path):
    inner, outer = tmp_path / "inner.zip", tmp_path / "outer.zip"
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_STORED) as z:
        z.writestr("test.txt", EICAR)
        z.writestr("fill.bin", os.urandom(30_000_000))
    with zipfile.ZipFile(outer, "w", zipfile.ZIP_STORED) as z:
        z.write(inner, "docs/inner.zip")
    with pytest.raises(core.TooBig, match="inner.zip"):
        extract(outer, tmp_path / "out")


def test_small_archive_with_a_lot_inside(tmp_path, scanner, small_limit):
    with zipfile.ZipFile(tmp_path / "inner.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.bin", b"\0" * 5000)
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as z:
        z.write(tmp_path / "inner.zip", "docs/inner.zip")
        z.writestr("ok.txt", "x")
    with pytest.raises(core.TooBig) as e:
        extract(outer, tmp_path / "out")
    assert str(e.value).startswith("Too big to fully check") and "inner.zip" in str(e.value) and "ok.txt" not in str(e.value)


def test_without_shield_it_does_not_say_clean(archive, tmp_path, scanner, monkeypatch):
    monkeypatch.setattr(core, "filecheck", None)
    with pytest.raises(NotScanned):
        extract(archive, tmp_path / "out")


@pytest.mark.skipif(not core.shutil.which("clamdscan") or not os.path.exists("/run/clamav/clamd.ctl"),
                    reason="needs the real virus scanner")
def test_real_scanner_156_kb_zip_with_160_mb_inside(tmp_path):
    inner, outer = tmp_path / "inner.zip", tmp_path / "outer.zip"
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(8):
            z.writestr(f"z{i}.bin", b"\0" * 20_000_000)
    assert inner.stat().st_size < 200_000
    with zipfile.ZipFile(outer, "w") as z:
        z.write(inner, "docs/inner.zip")
    with pytest.raises(core.TooBig, match="fully check"):
        extract(outer, tmp_path / "out")
