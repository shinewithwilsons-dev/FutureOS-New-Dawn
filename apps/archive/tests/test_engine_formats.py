"""The engine against the old Python way, and against archives that try to do harm.

Every test that makes or reads an archive does it with a different program on the other side, so that a mistake
the engine makes twice does not pass.
"""
import os
import shutil
import subprocess
import time
import zipfile

import pytest

from future_archive import core, engine
from helpers import FORMATS, LOCKED, left, look

ENGINE = engine.find()
pytestmark = pytest.mark.skipif(not ENGINE, reason="the engine is not built")


# ------------------------------------------------------------------------------------- there and back
@pytest.mark.parametrize("password", [None, "pä55 wörd ✓"])
@pytest.mark.parametrize("fmt", FORMATS)
def test_round_trip(tree, tmp_path, fmt, password):
    if password and fmt not in LOCKED:
        with pytest.raises(core.ArchiveError, match="password protected"):
            core.create([tree], tmp_path / f"a.{fmt}", password=password)
        return
    a = core.create([tree], tmp_path / f"a.{fmt}", password=password)
    assert left(tmp_path) == [f"a.{fmt}"]
    core.extract(a, tmp_path / "o", password, scan=False)
    assert look(tmp_path / "o") == look(tree.parent)


@pytest.mark.parametrize("level", [0, 1, 9])
@pytest.mark.parametrize("fmt", ["zip", "7z", "tar.gz", "tar.bz2", "tar.xz", "tar.zst"])
def test_levels(tree, tmp_path, fmt, level):
    a = core.create([tree / "deep", tree / "big.bin"], tmp_path / f"a.{fmt}", level=level)
    core.extract(a, tmp_path / "o", scan=False)
    assert (tmp_path / "o" / "big.bin").read_bytes() == (tree / "big.bin").read_bytes()
    assert look(tmp_path / "o" / "deep") == look(tree / "deep")


@pytest.mark.parametrize("password", [None, "secret"])
@pytest.mark.parametrize("fmt", [f for f in FORMATS if f != "tar.zst"])
def test_old_version_opens_new_archives(tree, tmp_path, python, fmt, password):
    if password and fmt not in LOCKED:
        return
    a = core.create([tree], tmp_path / f"a.{fmt}", password=password)
    python()
    core.extract(a, tmp_path / "o", password, scan=False)
    got, want = look(tmp_path / "o", dates=False), look(tree.parent, dates=False)
    for k, v in want.items():
        if v[0] == "link" and fmt == "zip":
            continue                                       # 0.1.1 did not know links in a zip
        assert got[k][1] == v[1], k


@pytest.mark.parametrize("password", [None, "secret"])
@pytest.mark.parametrize("fmt", [f for f in FORMATS if f != "tar.zst"])
def test_new_version_opens_old_archives(tree, tmp_path, python, monkeypatch, fmt, password):
    if password and fmt not in LOCKED:
        return
    src = tmp_path / "s" / "My files"
    shutil.copytree(tree, src, symlinks=True)
    (src / "broken link").unlink()                         # 0.1.1 could not zip one
    python()
    a = core.create([src], tmp_path / f"a.{fmt}", password=password)
    names = {e.name.rstrip("/") for e in core.list_entries(a, password)}
    python(old=False)
    assert {e.name.rstrip("/") for e in core.list_entries(a, password)} == names
    core.extract(a, tmp_path / "o", password, scan=False)
    got = look(tmp_path / "o" / "My files", dates=False)
    for k, v in look(src, dates=False).items():
        if v[0] != "link":
            assert got[k][1] == v[1], k


@pytest.mark.parametrize("password", [None, "secret"])
@pytest.mark.parametrize("fmt", ["zip", "7z"])
def test_seven_zip_agrees(tree, tmp_path, fmt, password):
    seven = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
    if not seven:
        pytest.skip("7-Zip is not here")
    pw = [f"-p{password}"] if password else []
    ours = core.create([tree], tmp_path / f"a.{fmt}", password=password)
    r = subprocess.run([seven, "t", *pw, ours], capture_output=True, text=True)
    assert r.returncode == 0 and "Everything is Ok" in r.stdout, r.stdout + r.stderr
    theirs = tmp_path / f"b.{fmt}"
    subprocess.run([seven, "a", *pw, *(["-mem=AES256"] if password and fmt == "zip" else []), "-snl", theirs, tree.name], cwd=tree.parent, check=True, capture_output=True)
    core.extract(theirs, tmp_path / "o", password, scan=False)
    got = look(tmp_path / "o" / tree.name, dates=False)
    for k, v in look(tree, dates=False).items():
        if v[0] != "link":
            assert got[k][1] == v[1], k


def test_unzip_and_tar_agree(tree, tmp_path):
    for fmt, cmd in (("zip", ["unzip", "-q", "{a}", "-d", "{o}"]), ("tar.gz", ["tar", "xf", "{a}", "-C", "{o}"]),
                     ("tar.bz2", ["tar", "xf", "{a}", "-C", "{o}"]), ("tar.xz", ["tar", "xf", "{a}", "-C", "{o}"]),
                     ("tar.zst", ["tar", "xf", "{a}", "-C", "{o}"])):
        need = {"zip": "unzip", "tar.zst": "zstd", "tar.xz": "xz", "tar.bz2": "bzip2"}.get(fmt)
        if need and not shutil.which(need):
            continue
        a, o = core.create([tree], tmp_path / f"a.{fmt}"), tmp_path / fmt
        o.mkdir()
        subprocess.run([x.format(a=a, o=o) for x in cmd], check=True)
        assert {k: v[1] for k, v in look(o).items()} == {k: v[1] for k, v in look(tree.parent).items()}, fmt


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_every_way_python_packs_a_zip(tmp_path, method):
    data = b"some words, some more words " * 9000 + os.urandom(5000)
    with zipfile.ZipFile(tmp_path / "a.zip", "w", method) as z:
        z.writestr("a.bin", data)
        with z.open("b.bin", "w") as f:                    # sizes come after the data
            f.write(data)
        z.writestr("empty", b"")
    core.extract(tmp_path / "a.zip", tmp_path / "o", scan=False)
    assert (tmp_path / "o" / "a.bin").read_bytes() == (tmp_path / "o" / "b.bin").read_bytes() == data


def test_old_weak_zip_password(tmp_path):
    if not shutil.which("zip"):
        pytest.skip("zip is not here")
    (tmp_path / "a.txt").write_text("hello " * 1000)
    subprocess.run(["zip", "-q", "-P", "old", "a.zip", "a.txt"], cwd=tmp_path, check=True)
    for bad in (None, "new"):
        with pytest.raises(core.ArchiveError, match="password"):
            core.extract(tmp_path / "a.zip", tmp_path / "x", bad, scan=False)
        assert not (tmp_path / "x").exists()
    core.extract(tmp_path / "a.zip", tmp_path / "o", "old", scan=False)
    assert (tmp_path / "o" / "a.txt").read_text() == "hello " * 1000


def test_zip_from_an_old_windows_pc(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        i = zipfile.ZipInfo("~", (1999, 12, 31, 23, 58, 4))
        i.create_system = 0
        z.writestr(i, "hello")
    b = (tmp_path / "a.zip").read_bytes()
    (tmp_path / "a.zip").write_bytes(b"MZ a program in front" + b.replace(b"~", b"\x81"))
    core.extract(tmp_path / "a.zip", tmp_path / "o", scan=False)
    assert left(tmp_path / "o") == ["ü"]
    assert time.localtime((tmp_path / "o" / "ü").stat().st_mtime)[:6] == (1999, 12, 31, 23, 58, 4)
