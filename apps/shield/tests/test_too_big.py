"""0.2.2: a file bigger than the scanner can check is shown as that, never as clean and never as a threat."""
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

from future_shield import checks, filecheck, helper, scanner

EICAR = "X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-" + "STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
REAL = os.path.exists("/run/clamav/clamd.ctl")


@pytest.fixture
def small_limit(tmp_path, monkeypatch):
    conf = tmp_path / "clamd.conf"
    conf.write_text("MaxFileSize 1K\nMaxScanSize 100M\n")
    monkeypatch.setattr(filecheck, "CLAMD_CONF", conf)


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "files"
    d.mkdir()
    (d / "small.txt").write_text("x" * 1023)
    (d / "movie.mkv").write_text("x" * 1024)
    return d


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A scanner that says `word` about every file in its list."""
    def make(word):
        p = tmp_path / "fake.py"
        p.write_text("import sys\nfor f in open(sys.argv[1].split('=',1)[1]):\n    print(f.strip() + ': " + word + "')\n")
        monkeypatch.setenv("FUTURE_SHIELD_SCANNER", f"{sys.executable}|{p}")
    return make


def test_scan_lists_big_files_apart(folder, small_limit, fake):
    fake("OK")
    r = scanner.ScanJob("custom", [folder]).run()
    assert r.too_big == [str(folder / "movie.mkv")] and r.files_scanned == r.files_total == 1 and not r.threats


def test_one_big_file_chosen_by_hand(folder, small_limit, fake):
    fake("OK")
    r = scanner.ScanJob("custom", [folder / "movie.mkv"]).run()
    assert r.too_big == [str(folder / "movie.mkv")] and r.files_scanned == 0


def test_limit_reported_by_clamav_is_not_a_threat(folder, fake):
    fake("Heuristics.Limits.Exceeded.MaxScanSize FOUND")
    r = scanner.ScanJob("custom", [folder]).run()
    assert len(r.partly) == 2 and not r.threats


def test_excluded_big_files_are_left_out(folder, small_limit, fake):
    fake("OK")
    assert not scanner.ScanJob("custom", [folder], exclusions=[str(folder / "movie.mkv")]).run().too_big


def test_quick_scan(folder, small_limit, monkeypatch):
    monkeypatch.setattr(checks.shutil, "which", lambda n: "/usr/bin/" + n)
    with pytest.raises(RuntimeError, match="Too big to check for viruses.*movie.mkv"):
        checks.quick_scan(folder, lambda cmd: (0, ""))
    assert checks.quick_scan(folder, lambda cmd: (1, "/a/x: Eicar-Test-Signature FOUND"))[0] == 1
    with pytest.raises(RuntimeError, match="Too big"):
        checks.quick_scan(folder / "small.txt", lambda cmd: (1, "/a/x: Heuristics.Limits.Exceeded.MaxFileSize FOUND"))


@pytest.mark.parametrize("size, word, infected, big", [(2000, "OK", False, True), (10, "OK", False, False),
                                                       (10, "Heuristics.Limits.Exceeded.MaxScanSize FOUND", False, True),
                                                       (10, "Eicar-Test-Signature FOUND", True, False)])
def test_vault_scan_again(tmp_path, small_limit, monkeypatch, size, word, infected, big):
    class Item:
        id, key = "a", "00"

    class Vault:
        def get(self, *a, **k):
            return Item

        def _dir(self, i):
            return tmp_path
    (tmp_path / "data").write_bytes(b"x" * size)
    monkeypatch.setattr(helper, "state_root", lambda: tmp_path)
    monkeypatch.setattr(helper, "_scanner_for", lambda p: [sys.executable, "-c", f"print({p!r} + ': {word}')"])
    r = helper.cmd_vault_rescan(Vault(), 0, type("A", (), {"id": "a"}))
    assert (r["still_infected"], r["too_big"]) == (infected, big)


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from future_shield import app, tools
    qapp = QApplication.instance() or QApplication([])
    log = []

    def slow_check():
        time.sleep(0.3)
        return [checks.Status("Antivirus", checks.GOOD, "On")]
    monkeypatch.setattr(checks, "run_all", slow_check)
    monkeypatch.setattr(tools, "log_event", lambda kind, text, **k: log.append({"kind": kind, "text": text, "time": 9e9, **k}))
    monkeypatch.setattr(tools, "history", lambda *a, **k: log[::-1])
    w = app.Window()
    yield app, w, log
    end = time.time() + 5
    while time.time() < end and (w.status_worker.isRunning() or not w.statuses):
        qapp.processEvents()
        time.sleep(0.01)
    assert w.statuses
    w.close()
    qapp.processEvents()


def result(**k):
    return scanner.ScanResult("quick", ["/x"], 1.0, 2.0, files_total=5, files_scanned=5, **k)


def test_window_shows_it_as_a_warning(window):
    app, w, log = window
    w._scan_done(result(too_big=["/x/movie.mkv"]))
    assert "1 file was too big to check for viruses" in w.scan_title.text()
    assert app.COLOURS[checks.WARN] in w.scan_title.styleSheet()
    assert "movie.mkv" in w.scan_file.text() and log[-1]["too_big"] == 1
    assert "too big" in w.dash_scan_text.text() and w.threat_table.rowCount() == 0
    w._scan_done(result())
    assert "too big" not in w.scan_title.text() and app.COLOURS[checks.GOOD] in w.scan_title.styleSheet()


def test_scan_that_ends_during_the_status_check_does_not_crash(window):
    _, w, _ = window
    first = w.status_worker
    assert first.isRunning() and not w.statuses
    w._scan_done(result())
    assert w.status_worker is first


def test_window_shows_partly_checked_archives(window):
    app, w, log = window
    w._scan_done(result(partly=["/x/pack.zip"]))
    assert "1 archive was too big to fully check" in w.scan_title.text()
    assert app.COLOURS[checks.WARN] in w.scan_title.styleSheet()
    assert "pack.zip" in w.scan_file.text() and log[-1]["partly"] == 1 and "fully check" in w.dash_scan_text.text()


def test_threats_still_come_first(window):
    app, w, _ = window
    w._scan_done(result(too_big=["/x/movie.mkv"], threats=[scanner.Threat("/x/a", "Eicar-Test-Signature")]))
    assert "1 threat" in w.scan_title.text() and "1 too big to check" in w.scan_summary.text()


@pytest.mark.skipif(not REAL, reason="needs the real virus scanner")
def test_real_scanner_30_mb_test_virus(tmp_path):
    big = tmp_path / "big.zip"
    with zipfile.ZipFile(big, "w", zipfile.ZIP_STORED) as z:
        z.writestr("test.txt", EICAR)
        z.writestr("fill.bin", os.urandom(30_000_000))
    (tmp_path / "ok.txt").write_text("hello")
    r = scanner.ScanJob("custom", [tmp_path]).run()
    assert r.too_big == [str(big)] and r.files_scanned == 1 and not r.threats and r.engine == "clamd"
    with pytest.raises(RuntimeError, match="Too big"):
        checks.quick_scan(Path(tmp_path))


def zip_with(path, n, size):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(n):
            z.writestr(f"z{i}.bin", b"\0" * size)
    return path


def test_archive_with_a_lot_inside_is_still_scanned(tmp_path, small_limit, fake):
    p = zip_with(tmp_path / "pack.zip", 1, 5000)
    fake("OK")
    r = scanner.ScanJob("custom", [p]).run()
    assert r.partly == [str(p)] and r.files_scanned == 1 and not r.too_big
    fake("Eicar-Test-Signature FOUND")
    r = scanner.ScanJob("custom", [p]).run()
    assert len(r.threats) == 1 and not r.partly
    with pytest.raises(RuntimeError, match="fully check.*pack.zip"):
        checks.quick_scan(p, lambda cmd: (0, ""))


@pytest.mark.skipif(not REAL, reason="needs the real virus scanner")
def test_real_scanner_156_kb_zip_with_160_mb_inside(tmp_path):
    p = zip_with(tmp_path / "pack.zip", 8, 20_000_000)
    assert p.stat().st_size < 200_000
    r = scanner.ScanJob("custom", [tmp_path]).run()
    assert r.partly == [str(p)] and not r.threats and not r.too_big
