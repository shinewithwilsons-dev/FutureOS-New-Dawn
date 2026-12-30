import os

import pytest


@pytest.fixture
def python(monkeypatch):
    """Switches between the engine and the old Python way."""
    def use(old=True):
        if old:
            monkeypatch.setenv("FUTURE_ARCHIVE_ENGINE", "off")
        else:
            monkeypatch.delenv("FUTURE_ARCHIVE_ENGINE")
    return use


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    r = tmp_path_factory.mktemp("src") / "My files"
    (r / "deep" / "er").mkdir(parents=True)
    (r / "empty folder").mkdir()
    (r / "empty.txt").write_bytes(b"")
    (r / "naïve – ünïcode 文件.txt").write_text("hello", encoding="utf-8")
    (r / ("long " * 45 + ".txt")).write_text("long name")
    for i in range(40):
        (r / "deep" / f"{i}.txt").write_bytes((f"line {i}\n" * (i * 90 + 1)).encode())
    (r / "deep" / "er" / "noise.bin").write_bytes(os.urandom(700_000))
    # bigger than a piece, on and off its edge, half of it can't be packed
    (r / "big.bin").write_bytes((b"future " * 300_000)[:1 << 20] + os.urandom(1 << 20) + b"tail" * 77)
    (r / "exact.bin").write_bytes(b"\0" * (2 << 20))
    (r / "run.sh").write_text("#!/bin/sh\n")
    (r / "run.sh").chmod(0o755)
    (r / "private.txt").write_text("secret")
    (r / "private.txt").chmod(0o600)
    (r / "deep").chmod(0o700)
    (r / "link").symlink_to("deep/3.txt")
    (r / "folder link").symlink_to("deep")
    (r / "broken link").symlink_to("not here")
    os.utime(r / "run.sh", (1_600_000_000, 1_600_000_000))
    os.utime(r / "deep", (1_500_000_000, 1_500_000_000))
    return r
