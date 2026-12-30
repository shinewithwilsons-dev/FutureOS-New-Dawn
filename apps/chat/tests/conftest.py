# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A slot that raises only prints its error, so without this a test would pass over it."""
import sys

import pytest


@pytest.fixture(autouse=True)
def no_hidden_errors(monkeypatch):
    seen = []
    was = sys.excepthook
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: (seen.append(f"{t.__name__}: {v}"), was(t, v, tb)))
    yield
    assert not seen, seen
