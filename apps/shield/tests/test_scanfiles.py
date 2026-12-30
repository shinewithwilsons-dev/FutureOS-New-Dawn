"""0.2.3: scans use every core, each file gets exactly one answer, and none is ever left out quietly."""
import os
import sys
import threading
import time
import zipfile

import pytest

from future_shield import scanfiles, scanner

CLAM = '''import sys, time
args = [a for a in sys.argv[1:] if a.startswith("--file-list=")]
names = open(args[0].split("=", 1)[1], encoding="utf-8", errors="surrogateescape").read().split("\\n")[:-1]
open(sys.argv[0] + ".log", "a").write(f"{len(names)}\\n")
sys.stdout.reconfigure(errors="surrogateescape")
for f in names:
    if "slow" in f: time.sleep(20)
    if "forgotten" in f: continue
    print(f + (": Failed to open file" if "locked" in f else ": Bad.Thing FOUND" if "bad" in f else ": OK"), flush=True)
'''
HELP = '''#!%s
import os, sys
for n, f in enumerate(sys.stdin.buffer.read().split(b"\\0")[:-1]):
    if b"crash" in f: os._exit(9)
    if b"silent" in f: continue
    word = "ERROR" if b"denied" in f or b"locked" in f else "FOUND" if b"bad" in f else "OK"
    print(n, word, "a" if f.endswith(b".zip") else "", "Bad.Thing" if word == "FOUND" else "", sep="\\t", flush=True)
'''


@pytest.fixture
def clam(tmp_path):
    p = tmp_path / "clam.py"
    p.write_text(CLAM)

    def fallback(list_file):
        return [sys.executable, str(p), f"--file-list={list_file}"], "clamd"
    fallback.runs = lambda: [int(x) for x in (tmp_path / "clam.py.log").read_text().split()] if (tmp_path / "clam.py.log").exists() else []
    return fallback


@pytest.fixture
def helper(tmp_path, monkeypatch):
    p = tmp_path / "helper"
    p.write_text(HELP % sys.executable)
    p.chmod(0o755)
    monkeypatch.setattr(scanfiles, "helper", lambda: str(p))


@pytest.fixture
def no_helper(monkeypatch):
    monkeypatch.setattr(scanfiles, "helper", lambda: None)


def test_the_list_is_split_over_the_cores(clam, no_helper, monkeypatch):
    monkeypatch.setattr(scanfiles.os, "cpu_count", lambda: 4)
    files = [f"/a/{i}" for i in range(1001)]
    got = list(scanfiles.Scan(files, clam))
    assert sorted(a.path for a in got) == sorted(files) and {a.status for a in got} == {"OK"}
    assert sorted(clam.runs()) == [250, 250, 250, 251]


def test_a_few_files_need_one_scanner(clam, no_helper):
    list(scanfiles.Scan(["/a", "/b"], clam))
    assert clam.runs() == [2]


def test_clamscan_is_never_started_twice(clam, no_helper):
    list(scanfiles.Scan([f"/{i}" for i in range(500)], lambda f: (clam(f)[0], "clamscan")))
    assert clam.runs() == [500]                 # each one would load the whole virus list


def test_every_file_gets_an_answer(clam, no_helper):
    got = {a.path: a for a in scanfiles.Scan(["/ok", "/forgotten", "/new\nline", "/bad", "/locked", "/\udcff"], clam)}
    assert {p: a.status for p, a in got.items()} == {"/ok": "OK", "/forgotten": "ERROR", "/new\nline": "ERROR", "/bad": "FOUND",
                                                    "/locked": "ERROR", "/\udcff": "OK"}


def test_helper_first_and_the_rest_again(clam, helper):
    files = ["/ok", "/x.zip", "/new\nline", "/bad", "/\udcff", "/denied", "/silent", "/locked"]
    s = scanfiles.Scan(files, clam)
    got = list(s)
    assert sorted(a.path for a in got) == sorted(files) and s.engine == "clamd" and clam.runs() == [3]
    got = {a.path: (a.status, a.archive) for a in got}
    assert got["/x.zip"] == ("OK", True) and got["/ok"] == ("OK", False) and got["/bad"][0] == "FOUND"
    assert got["/denied"] == ("OK", None) and got["/silent"] == ("OK", None) and got["/locked"][0] == "ERROR"


def test_helper_that_crashes_loses_nothing(clam, helper):
    files = [f"/{i}" for i in range(50)] + ["/crash"] + [f"/n{i}" for i in range(50)]
    assert sorted(a.path for a in scanfiles.Scan(files, clam)) == sorted(files)


def test_a_helper_that_is_not_installed_safely_is_not_used(tmp_path, monkeypatch):
    p = tmp_path / "h"
    p.write_text("")
    p.chmod(0o4755)
    monkeypatch.setattr(scanfiles, "HELPER", str(p))
    assert scanfiles.helper() is None           # not root's
    monkeypatch.setattr(scanfiles, "HELPER", str(tmp_path / "none"))
    assert scanfiles.helper() is None


def test_stop(clam, no_helper):
    s = scanfiles.Scan(["/slow"] * 1 + [f"/slow{i}" for i in range(200)], clam)
    threading.Timer(1, s.stop).start()
    t = time.time()
    assert list(s) == [] and time.time() - t < 5


def test_shield_scan(tmp_path, clam, no_helper, monkeypatch):
    d = tmp_path / "f"
    d.mkdir()
    for n in ("ok", "bad", "forgotten"):
        (d / n).write_text("x")
    monkeypatch.delenv("FUTURE_SHIELD_SCANNER", raising=False)
    monkeypatch.setattr(scanner, "scanner_command", clam)
    r = scanner.ScanJob("custom", [d]).run()
    assert [t.path for t in r.threats] == [str(d / "bad")] and r.files_scanned == r.files_total == 3 and r.engine == "clamd"
    assert len(r.errors) == 1 and "forgotten" in r.errors[0]
    job = scanner.ScanJob("custom", [d])
    job.cancel()
    assert job.run().cancelled


@pytest.mark.skipif(not (scanfiles.helper() and os.path.exists("/run/clamav/clamd.ctl")), reason="needs the installed helper")
def test_real_helper_30_mb_test_virus_is_never_clean(tmp_path):
    """clamd itself says "OK" about a file over its limit, so it must be sorted out by size before the helper sees it."""
    virus = "X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-" + "STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    d = tmp_path / "f"
    d.mkdir()
    big, same = d / "big.zip", tmp_path / "same-but-small.zip"
    for path, size in ((big, 30_000_000), (same, 1000)):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
            z.writestr("test.txt", virus)
            z.writestr("fill.bin", os.urandom(size))
    assert [a.status for a in scanfiles.Scan([str(same)], None)] == ["FOUND"]
    (d / "small.txt").write_text("hello")
    asked = [a for a in scanfiles.Scan([str(big)], None)]
    assert [a.status for a in asked] == ["OK"]          # the reason for the size check
    r = scanner.ScanJob("custom", [d]).run()
    assert r.too_big == [str(big)] and r.files_scanned == r.files_total == 1 and r.engine == "clamd"
