# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import json
import os
import time
import zipfile

import pytest

from future_chat import context, knowledge, readers
from future_chat.store import Message

W = "xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'"


def packed(path, **files):
    with zipfile.ZipFile(path, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return path


def office(d):
    packed(d / "a.docx", **{"word/document.xml": f"<w:document {W}><w:body><w:p><w:r><w:t>Hello </w:t></w:r><w:r><w:t>there</w:t></w:r></w:p>"
           "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>A1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B1</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
           "<w:p><w:del><w:r><w:t>gone</w:t></w:r></w:del><w:r><w:t>End</w:t></w:r></w:p></w:body></w:document>"})
    packed(d / "a.xlsx", **{"xl/workbook.xml": "<workbook><sheets><sheet name='Costs'/></sheets></workbook>",
           "xl/sharedStrings.xml": "<sst><si><t>Paint</t></si></sst>",
           "xl/worksheets/sheet1.xml": "<worksheet><sheetData><row><c r='A1' t='s'><v>0</v></c><c r='C1'><v>12.5</v></c></row></sheetData></worksheet>"})
    packed(d / "a.pptx", **{"ppt/slides/slide1.xml": "<s xmlns:a='x'><a:p><a:r><a:t>First </a:t></a:r><a:r><a:t>slide</a:t></a:r></a:p></s>",
                            "ppt/slides/slide10.xml": "<s><p><t>Last</t></p></s>", "ppt/slides/slide2.xml": "<s><p><t>Second</t></p></s>"})
    packed(d / "a.odt", **{"content.xml": "<o xmlns:t='x'><t:body><t:text><t:h>Title</t:h><t:p>one<t:s t:c='2'/>two</t:p></t:text></t:body></o>"})
    packed(d / "a.mydoc", mimetype="x", **{"content.html": "<html><head><style>p{}</style></head><body><p>Dear &amp; all</p><p>Bye</p></body></html>"})
    packed(d / "a.mysheet", **{"sheets.json": json.dumps({"sheets": [{"name": "S", "cells": {"A1": {"v": "x"}, "B2": {"v": "=A1"}}}]})})
    packed(d / "a.myslides", **{"slides.json": json.dumps({"slides": [{"notes": "say hi", "elements": [{"html": "<p>Big</p>"}, {"html": "hint", "hint": True}]}]})})
    packed(d / "a.mynotes", **{"notebook.json": json.dumps({"sections": [{"pages": [{"id": "p1", "title": "Trip"}]}]}), "pages/p1.html": "<p>Pack</p>"})
    (d / "a.html").write_text("<script>bad()</script><h1>Top</h1><p>x &lt; y</p>")


def test_office_files(tmp_path):
    office(tmp_path)
    want = {"docx": [("", "Hello there\nA1 | B1 | \nEnd")], "xlsx": [("sheet Costs", "Paint |  | 12.5")],
            "pptx": [("slide 1", "First slide"), ("slide 2", "Second"), ("slide 3", "Last")], "odt": [("", "Title\none  two")],
            "mydoc": [("", "Dear & all\n\nBye")], "mysheet": [("sheet S", "x\n | =A1")], "myslides": [("slide 1", "Big\nNotes: say hi")],
            "mynotes": [("page “Trip”", "Pack")], "html": [("", "Top\n\nx < y")]}
    for kind, parts in want.items():
        assert [(w, t.rstrip()) for w, t in readers.parts_of(tmp_path / f"a.{kind}")] == [(w, t.rstrip()) for w, t in parts], kind


def test_real_future_office_files(tmp_path):
    office_ = pytest.importorskip("future_office.mydoc")
    office_.save(tmp_path / "r.mydoc", office_.MyDoc("<p>Real one</p>"))
    assert readers.text_of(tmp_path / "r.mydoc") == "Real one"


def test_bad_files_are_refused_politely(tmp_path):
    (tmp_path / "x.docx").write_bytes(b"not a zip")
    packed(tmp_path / "y.docx", other="x")
    packed(tmp_path / "bomb.docx", **{"word/document.xml": "<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a;</x>"})
    packed(tmp_path / "z.mysheet", **{"sheets.json": "[1]"})
    with zipfile.ZipFile(tmp_path / "big.docx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * (61 * 1024 * 1024))
    for f in ("x.docx", "y.docx", "bomb.docx", "z.mysheet", "big.docx"):
        with pytest.raises(readers.CantRead):
            readers.parts_of(tmp_path / f)


def test_cutting():
    text = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(20)) + "\n" + "x" * 5000 + "\n" + "One. " * 900
    got = knowledge.cut([("", text)])
    assert all(len(t) <= knowledge.SIZE + 10 for _, t in got) and got[0][0].startswith("lines 1 to")
    for i in range(20):
        assert sum(f"Paragraph {i} " in t for _, t in got) == 1
    assert "".join(t for _, t in got).count("x") == 5000
    rows = "Item | Price\n" + "\n".join(f"thing {i} | {i}" for i in range(300))
    assert all("Item | Price" in t for _, t in knowledge.cut([("sheet A", rows)], True))
    assert knowledge.cut([("page 2", "one")]) == [("page 2", "one")]


@pytest.fixture
def docs(tmp_path):
    d = tmp_path / "docs"
    (d / "sub").mkdir(parents=True)
    (d / ".hidden").mkdir()
    (d / "boiler.md").write_text("# Boiler\nThe boiler was serviced in March by Hughes Heating. The pressure should be 1.5 bar.\n")
    (d / "sub" / "car.txt").write_text("The car needs a new tyre. MOT due in June.\n")
    (d / ".hidden" / "secret.txt").write_text("boiler secret")
    (d / "pic.png").write_bytes(b"\x89PNG")
    (d / "broken.pdf").write_bytes(b"nope")
    os.symlink("/etc/passwd", d / "link.txt")
    k = knowledge.Knowledge(tmp_path / "k.db")
    k.add(1, str(d))
    k.sync(1)
    return d, k


def test_search(docs):
    d, k = docs
    s, = k.sources(1)
    assert s["read"] == 2 and len(s["problems"]) == 1 and "broken.pdf" in s["problems"][0]
    p, = k.search(1, "What pressure should the boilers be at?", 1000)
    assert p["file"] == "boiler.md" and p["where"] == "lines 1 to 2" and "1.5 bar" in p["text"]
    assert not k.search(2, "boiler", 1000) and not k.search(1, "what is the", 1000) and not k.search(1, "boiler", 10)
    assert not k.search(1, "boiler", 1000, leave={p["id"]})
    for odd in ('"', "a OR b*", "NEAR(", "boiler\" OR \"car", "日本", "^:-"):
        k.search(1, odd, 1000)


def test_changes_are_noticed(docs):
    d, k = docs
    assert k.sync(1) == 0
    (d / "boiler.md").write_text("The boiler was replaced by a heat pump.")
    (d / "sub" / "car.txt").unlink()
    assert k.sync(1) == 1
    assert "heat pump" in k.search(1, "boiler", 1000)[0]["text"] and not k.search(1, "tyre", 1000)
    d.rename(d.parent / "away")
    k.sync(1)
    assert k.search(1, "boiler", 1000) and not k.sources(1)[0]["here"]
    k.forget(1)
    assert not k.search(1, "boiler", 1000) and not k.db.execute("select count(*) from passages").fetchone()[0]
    assert not k.db.execute("select * from words where words match 'boiler'").fetchall()


def test_a_big_folder_is_quick(tmp_path):
    for i in range(600):
        (tmp_path / f"n{i}.txt").write_text(f"Note {i} about topic{i % 50}. " + "filler words here " * 150)
    k = knowledge.Knowledge(tmp_path / "k.db")
    k.add(1, str(tmp_path))
    t = time.time()
    assert k.sync(1) == 600
    read = time.time() - t
    t = time.time()
    got = k.search(1, "tell me about topic7", 4000)
    print(f"600 files read in {read:.1f} s, searched in {(time.time() - t) * 1000:.0f} ms")
    assert got and all("topic7." in p["text"] for p in got) and time.time() - t < 0.5 and read < 30


def test_long_attachment():
    text = "\n".join(f"Line {i} of nothing much." for i in range(3000)) + "\nThe password hint is marmalade.\n"
    a = {"name": "long.txt", "text": text, "path": "/x/long.txt"}
    k = knowledge.Loose()
    assert "marmalade" in k.pick([a], "what is the password hint?", 1000)[0]["text"]
    assert k.pick([a], "what is this about?", 1000)[0]["text"].startswith("Line 0")
    assert len(k.known) == 1


def test_context_leaves_out_what_was_unticked():
    q = [Message(1, 1, None, "user", "hi")]
    kw = {"instructions": [("Your instructions", "Be kind"), ("Project instructions", "Rhyme")], "memory": "Tom is a cat"}
    c = context.build(q, 8192, **kw)
    assert all(x in c.system for x in ("Be kind", "Rhyme", "Tom is a cat"))
    c = context.build(q, 8192, off={"memory", "Project instructions"}, **kw)
    assert "Be kind" in c.system and "Rhyme" not in c.system and "Tom" not in c.system
    assert [i.used for i in c.items if i.key] == [True, False, False]
