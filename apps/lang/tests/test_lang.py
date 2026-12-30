# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The translation files: they can be read, and nothing that is filled in has been lost or changed on the way."""
import re
import sys
import xml.etree.ElementTree as E
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import future_lang  # noqa: E402

FILES = sorted((HERE / "ts").glob("*.ts"))
PLACES = re.compile(r"\{[^{}]*\}")
PLURAL = re.compile(r"(?<=[a-z])\{(?:s|x\d?|s_if\w*)\}")


@pytest.mark.parametrize("f", FILES, ids=lambda f: f.stem)
def test_nothing_lost(f):
    bad, n = [], 0
    for m in E.parse(f).iter("message"):
        en, new = m.findtext("source"), m.findtext("translation") or ""
        n += 1
        want, got = sorted(PLACES.findall(en)), sorted(PLACES.findall(new))
        if not new.strip() and en.strip() or want != got and sorted(PLACES.findall(PLURAL.sub("", en))) != got:
            bad.append((en, new))
        if sorted(re.findall(r"</?\w+", en)) != sorted(re.findall(r"</?\w+", new)) or en[:1].isspace() != new[:1].isspace() or en[-1:].isspace() != new[-1:].isspace():
            bad.append((en, new))
    assert n > 5000 and not bad, bad[:5]


def test_same_texts_in_every_language():
    all_ = [{m.findtext("source") for m in E.parse(f).iter("message")} for f in FILES]
    assert len(FILES) >= 5 and all(x == all_[0] for x in all_)


def test_english_without_qt():
    assert future_lang.tr("{n} files copied", n=3) == "3 files copied"
    assert future_lang.tr(["a", "b"]) == ["a", "b"] and future_lang.tr("") == "" and future_lang.tr(None) is None
    assert future_lang.tr("{missing} here") == "{missing} here"
