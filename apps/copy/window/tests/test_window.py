"""The real window with the real copy tool (set FUTURE_COPY to its path)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtWidgets import QApplication

from future_copy_window import app as A


@pytest.fixture(scope="session")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def d(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "out").mkdir()
    for i in range(20):
        (tmp_path / "src" / f"f{i}").write_text(f"new{i}")
    return tmp_path


def wait(qt, until, secs=15):
    t = time.monotonic()
    while not until():
        assert time.monotonic() - t < secs, "took too long"
        qt.processEvents()
        time.sleep(0.005)


def start(d, move=False, names=("src",)):
    w = A.Window(move)
    w.show()
    w.begin([str(d / n) for n in names], str(d / "out"))
    return w


def test_copies_and_closes(qt, d):
    w = start(d)
    wait(qt, lambda: not w.isVisible())
    assert (d / "out/src/f7").read_text() == "new7" and (d / "src/f7").exists()


def test_moves(qt, d):
    w = start(d, True)
    wait(qt, lambda: not w.isVisible())
    assert (d / "out/src/f7").exists() and not (d / "src").exists()


@pytest.mark.parametrize("button, text", [("replace", "new1"), ("keep", "old")])
def test_asks_before_replacing(qt, d, button, text):
    (d / "out/src").mkdir()
    (d / "out/src/f1").write_text("old")
    w = start(d)
    wait(qt, lambda: w.at == "ask")
    assert w.list.count() == 1 and w.keep.isDefault() and "Replace it?" in w.title.text()
    assert not (d / "out/src/f2").exists()           # nothing happens before the answer
    getattr(w, button).click()
    wait(qt, lambda: w.at == "end")
    assert (d / "out/src/f1").read_text() == text and (d / "out/src/f2").exists()


def test_cancel_at_the_question_changes_nothing(qt, d):
    (d / "out/src").mkdir()
    (d / "out/src/f1").write_text("old")
    w = start(d)
    wait(qt, lambda: w.at == "ask")
    w.stop.click()
    assert not w.isVisible() and [p.name for p in (d / "out/src").iterdir()] == ["f1"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root may read everything")
def test_errors_are_listed_and_stay(qt, d):
    (d / "src/f3").chmod(0)
    w = start(d)
    wait(qt, lambda: w.at == "end")
    assert w.isVisible() and w.list.count() == 1 and "permission" in w.list.item(0).text() and "f3" in w.list.item(0).text()
    assert w.title.text() == "1 item could not be copied. The other 19 files were." and (d / "out/src/f4").exists()


def big(d):
    with open(d / "big", "wb") as f:
        for _ in range(400):
            f.write(os.urandom(1 << 20))


def test_cancel_and_close_while_copying(qt, d):
    big(d)
    w = start(d, names=("big",))
    wait(qt, lambda: not w.check and any((d / "out").iterdir()))
    w.stop.click()
    wait(qt, lambda: w.at == "end")
    assert w.title.text().startswith("Cancelled") and not any((d / "out").iterdir())
    w = start(d, names=("big",))
    wait(qt, lambda: not w.check and any((d / "out").iterdir()))
    w.close()
    assert w.isVisible()                             # waits until the unfinished file is gone
    wait(qt, lambda: not w.isVisible())
    assert not any((d / "out").iterdir())


def test_cancel_during_the_first_check(qt, d):
    for close in (False, True):
        w = start(d)
        assert w.check
        w.close() if close else w.stop.click()
        wait(qt, lambda: not w.isVisible() if close else w.at == "end")
        assert not any((d / "out").iterdir())
        assert close or w.title.text() == "Cancelled. Nothing was copied."


@pytest.mark.parametrize("cut", [False, True])
def test_paste(qt, d, cut):
    m = QMimeData()
    m.setUrls([QUrl.fromLocalFile(str(d / "src/f1")), QUrl.fromLocalFile(str(d / "src/f2"))])
    if cut:
        m.setData(A.CUT, b"1")
    QApplication.clipboard().setMimeData(m)
    w = A.Window()
    w.show()
    A.paste(w, str(d / "out"))
    wait(qt, lambda: not w.isVisible())
    assert (d / "out/f2").exists() and (d / "src/f2").exists() != cut
    left = QApplication.clipboard().mimeData()
    assert bool(left and left.hasUrls()) != cut


def test_paste_beside_itself_and_nothing(qt, d):
    w = A.Window()
    w.show()
    w.begin([str(d / "src/f1"), str(d / "src/f2")], str(d / "src"))
    wait(qt, lambda: not w.isVisible())
    assert (d / "src/f1 (copy)").read_text() == "new1" and (d / "src/f2 (copy)").exists()
    QApplication.clipboard().clear()
    w = A.Window()
    A.paste(w, str(d), 1)
    wait(qt, lambda: w.at == "end")
    assert "no files" in w.title.text()


def test_escape(qt, d):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    (d / "out/src").mkdir()
    (d / "out/src/f1").write_text("old")
    w = start(d)
    wait(qt, lambda: w.at == "ask")
    w.activateWindow()
    qt.processEvents()
    QTest.keyClick(w, Qt.Key.Key_Escape)
    wait(qt, lambda: not w.isVisible())
    assert (d / "out/src/f1").read_text() == "old"


def test_missing_tool(qt, d, monkeypatch):
    monkeypatch.setattr(A, "ENGINE", "/no/such/tool")
    w = start(d)
    wait(qt, lambda: w.at == "end")
    assert "missing" in w.title.text()


def test_chooser(qt, d, monkeypatch):
    tool = d / "kdialog"
    monkeypatch.setenv("PATH", str(d) + ":/usr/bin:/bin")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(d / "conf"))
    for script, want in ((f"echo '{d}/out '", f"{d}/out "), ("exit 1", "")):          # a name ending in a space; Cancel
        tool.write_text("#!/bin/sh\n" + script + "\n")
        tool.chmod(0o755)
        assert A.choose_folder(False, ["a"]) == want
