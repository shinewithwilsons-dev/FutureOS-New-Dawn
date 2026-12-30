"""0.2.2: the quick scan can read private folders, and a scan that failed is never "no threats"."""
import pytest

from future_shield import checks, scanner


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(checks.shutil, "which", lambda n: "/usr/bin/" + n)


def answer(rc, out="", seen=None):
    def run(cmd):
        if seen is not None:
            seen.extend(cmd)
        return rc, out
    return run


def test_command(tmp_path):
    seen = []
    assert checks.quick_scan(tmp_path, answer(0, "", seen)) == (0, [])
    assert seen[0] == "clamdscan" and {"--fdpass", "--multiscan"} <= set(seen) and seen[-1] == str(tmp_path)


def test_fallback_command(tmp_path, monkeypatch):
    monkeypatch.setattr(checks.shutil, "which", lambda n: None if n == "clamdscan" else "/usr/bin/" + n)
    seen = []
    checks.quick_scan(tmp_path, answer(0, "", seen))
    assert seen[0] == "clamscan" and "--recursive" in seen and "--fdpass" not in seen


def test_threats(tmp_path):
    n, lines = checks.quick_scan(tmp_path, answer(1, "/a/x: Eicar-Test-Signature FOUND"))
    assert n == 1 and "Eicar" in lines[0]


@pytest.mark.parametrize("rc, out", [(2, "/a: File path check failure: Permission denied. ERROR"),
                                     (2, "/a/x: Failed to open file"), (2, "ERROR: Could not connect to clamd"),
                                     (1, "")])                    # 1 and no words: the scanner could not run
def test_failed_scan_is_not_clean(tmp_path, rc, out):
    with pytest.raises(RuntimeError, match="Couldn't check"):
        checks.quick_scan(tmp_path, answer(rc, out))


def test_not_installed(tmp_path):
    with pytest.raises(RuntimeError, match="not installed"):
        checks.quick_scan(tmp_path, answer(127))


def test_blocked_by_realtime_protection_counts_as_a_threat(tmp_path, monkeypatch):
    monkeypatch.setattr(scanner, "blocked_by_realtime", lambda p: p == "/a/x")
    n, lines = checks.quick_scan(tmp_path, answer(2, "/a/x: Failed to open file"))
    assert n == 1 and "real-time" in lines[0]


def test_a_long_scan_is_not_cut_off(monkeypatch, tmp_path):
    got = {}

    class Done:
        returncode, stdout, stderr = 0, "", ""
    monkeypatch.setattr(checks.subprocess, "run", lambda cmd, **kw: got.update(kw) or Done())
    checks.quick_scan(tmp_path)
    assert got["timeout"] is None
    checks.run(["systemctl"])
    assert got["timeout"] == 20
