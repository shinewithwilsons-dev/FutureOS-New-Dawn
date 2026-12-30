# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The number on an app's button: what is sent, and that nothing is sent twice."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import future_bar  # noqa: E402

DBus = pytest.importorskip("PySide6.QtDBus")


class Bus:
    said = []

    @staticmethod
    def sessionBus(): return Bus()
    def isConnected(self): return True
    def send(self, m): self.said.append(m); return True


def test_badge(monkeypatch):
    monkeypatch.setattr(DBus, "QDBusConnection", Bus)
    monkeypatch.setattr(future_bar, "_last", {})
    assert future_bar.badge("future-mail", count=3) and not future_bar.badge("future-mail", count=3)
    m = Bus.said[-1]
    assert (m.interface(), m.member(), m.path()) == ("com.canonical.Unity.LauncherEntry", "Update", "/com/futureos/future_mail")
    assert m.arguments() == ["application://future-mail.desktop", {"count": 3, "count-visible": True}]
    assert future_bar.badge("future-mail", progress=0.256) and Bus.said[-1].arguments()[1] == {"count": 3, "count-visible": True, "progress": 0.26, "progress-visible": True}
    assert not future_bar.badge("future-mail", progress=0.2561)                       # not a message for every byte
    assert future_bar.badge("future-mail", count=0, progress=None) and Bus.said[-1].arguments()[1]["count-visible"] is False
    assert Bus.said[-1].arguments()[1]["progress-visible"] is False
