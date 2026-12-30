"""0.2.1: with Shield's helper, files are not opened one by one before the scan, and nothing else changes."""
import builtins
import os
import zipfile
from types import SimpleNamespace

import pytest

from future_archive import core
from future_shield import filecheck, scanfiles

Answer = scanfiles.Answer


@pytest.fixture
def scan(monkeypatch, tmp_path):
    """Answers for each file by its name; anything not listed is clean."""
    s = SimpleNamespace(says={}, asked=[])

    class Fake:
        def __init__(self, files, fallback, split=True):
            s.asked += files

        def __iter__(self):
            for f in s.asked:
                yield Answer(f, *s.says.get(os.path.basename(f), ("OK", "", f.endswith(".zip"))))
    monkeypatch.setattr(scanfiles, "helper", lambda: "/helper")
    monkeypatch.setattr(scanfiles, "Scan", Fake)
    conf = tmp_path / "clamd.conf"
    conf.write_text("MaxFileSize 2K\nMaxScanSize 3K\n")
    monkeypatch.setattr(filecheck, "CLAMD_CONF", conf)
    return s


@pytest.fixture
def out(tmp_path):
    d = tmp_path / "out"
    (d / "deep").mkdir(parents=True)
    (d / "a.txt").write_text("a")
    (d / "deep/b.txt").write_text("b")
    os.symlink("/etc/passwd", d / "link")
    return d


def test_clean_and_no_file_is_opened(out, scan, monkeypatch):
    real = builtins.open
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: pytest.fail(f"opened {p}") if str(out) in str(p) else real(p, *a, **k))
    core.scan_with_shield(out)
    assert scan.asked == [str(out / "a.txt"), str(out / "deep/b.txt")]          # links are not followed


def test_only_what_was_extracted(out, scan):
    core.scan_with_shield(out, [str(out / "deep/b.txt"), str(out / "deep")])
    assert scan.asked == [str(out / "deep/b.txt")]


def test_threat_first(out, scan):
    scan.says = {"a.txt": ("ERROR", "x"), "b.txt": ("FOUND", "Bad.Thing")}
    with pytest.raises(core.ThreatFound, match="Bad.Thing"):
        core.scan_with_shield(out)


def test_not_checked_is_not_clean(out, scan):
    scan.says = {"b.txt": ("ERROR", "no answer")}
    with pytest.raises(core.NotScanned):
        core.scan_with_shield(out)


def test_blocked_is_a_threat(out, scan, monkeypatch):
    scan.says = {"b.txt": ("ERROR", "Operation not permitted")}
    monkeypatch.setattr(filecheck, "blocked_by_realtime", lambda p: p.endswith("b.txt"))
    with pytest.raises(core.ThreatFound, match="real-time"):
        core.scan_with_shield(out)


def test_too_big_and_too_big_inside(out, scan):
    (out / "big.bin").write_bytes(b"x" * 2048)
    with zipfile.ZipFile(out / "in.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("x", b"0" * 5000)
    with pytest.raises(core.TooBig) as e:
        core.scan_with_shield(out)
    assert "Too big to check for viruses:\nbig.bin" in str(e.value) and "Too big to fully check for viruses:\nin.zip" in str(e.value)
    assert str(out / "big.bin") not in scan.asked


def test_limit_named_by_clamav(out, scan):
    scan.says = {"a.txt": ("FOUND", "Heuristics.Limits.Exceeded.MaxFiles")}
    with pytest.raises(core.TooBig):
        core.scan_with_shield(out)


@pytest.mark.skipif(os.getuid() == 0, reason="root can read everything")
def test_a_folder_that_cannot_be_read_is_not_clean(out, scan):
    scan.says = {"b.txt": ("ERROR", "Permission denied")}
    (out / "deep").chmod(0)
    try:
        with pytest.raises(core.NotScanned):
            core.scan_with_shield(out, [str(out / "deep/b.txt")])
    finally:
        (out / "deep").chmod(0o755)
