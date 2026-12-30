# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Translations of the Future apps: Qt files, config/includes.chroot/opt/future-lang/ts/future-os_<language>.ts.

    python tools/translations.py list LANGUAGE [PACKAGE...]    prints the texts without a translation, numbered
    python tools/translations.py add LANGUAGE LIST ANSWERS     LIST is what "list" printed; ANSWERS has lines "number|translation"
    python tools/translations.py draft LANG,LANG.. LIST ANSWERS...   the same with lines "number¦first language¦second.."; no line = stays as it is
    python tools/translations.py state                         how much each language has

Added texts are marked type="unfinished": drafted by a computer, waiting for a person who speaks the language to check them.
In Qt Linguist, marking a text as done removes that mark. The hook 1730 makes the .qm files, drafts included."""
import html
import json
import re
import sys
import xml.etree.ElementTree as E
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
TS = ROOT / "config/includes.chroot/opt/future-lang/ts"
PLACES = re.compile(r"\{[^{}]*\}|%[sd%]")


def texts() -> dict[str, list[str]]:
    import subprocess
    out = subprocess.run([sys.executable, str(ROOT / "tools/mark_text.py"), "--list", *map(str, sorted((ROOT / "config/includes.chroot/opt").glob("future-*")))],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    t = {x: f for x, f in json.loads(out).items() if not re.fullmatch(r"[A-Z][A-Z0-9_]*_[A-Z0-9_]+|LANG|Future OS", x)}        # not settings of the system
    # words that come out of lists and tables in the code; found by opening every app and noting what it asked tr() for
    for x, package in json.loads((ROOT / "tools/more-texts.json").read_text(encoding="utf-8")).items():
        t.setdefault(x, [package])
    return t


def load(lang: str) -> dict[str, tuple[str, bool]]:
    p = TS / f"future-os_{lang}.ts"
    if not p.exists():
        return {}
    return {m.findtext("source"): (m.findtext("translation") or "", m.find("translation").get("type") == "unfinished") for m in E.parse(p).iter("message")}


def save(lang: str, have: dict[str, tuple[str, bool]]) -> None:
    q = lambda s: html.escape(s, quote=False)
    s = f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n<!-- First draft made by a computer. Not yet checked by a person who speaks the language. -->\n<TS version="2.1" language="{lang}" sourcelanguage="en">\n<context>\n    <name>FutureOS</name>\n'
    for a in sorted(have):
        b, draft = have[a]
        s += f'    <message>\n        <source>{q(a)}</source>\n        <translation{" type=" + chr(34) + "unfinished" + chr(34) if draft else ""}>{q(b)}</translation>\n    </message>\n'
    TS.mkdir(parents=True, exist_ok=True)
    (TS / f"future-os_{lang}.ts").write_text(s + "</context>\n</TS>\n", encoding="utf-8", newline="\n")


def main(a: list[str]) -> int:
    if a[:1] == ["list"]:
        have = load(a[1])
        for t, files in sorted(texts().items()):          # always the same order: the numbers count
            if t not in have and (len(a) < 3 or any(f.startswith(tuple(a[2:])) for f in files)):
                print(json.dumps(t, ensure_ascii=False))
        return 0
    if a[:1] == ["add"]:
        src = [json.loads(s) for s in Path(a[2]).read_text(encoding="utf-8").splitlines() if s.strip()]
        have, bad, n = load(a[1]), 0, 0
        for line in Path(a[3]).read_text(encoding="utf-8").splitlines():
            m = re.match(r"(\d+)\|(.*)$", line)
            if not m:
                continue
            en, new = src[int(m[1]) - 1], m[2].replace("\\n", "\n")
            if sorted(PLACES.findall(en)) != sorted(PLACES.findall(new)) or sorted(re.findall(r"</?\w+", en)) != sorted(re.findall(r"</?\w+", new)):
                print("NOT ADDED, places or marks differ:", m[1], repr(en), "->", repr(new))
                bad += 1
                continue
            lead, tail = re.match(r"\s*", en).group(), re.search(r"\s*$", en).group()
            have[en] = (lead + new.strip() + tail if en.strip() else new, True)
            n += 1
        save(a[1], have)
        done = {int(m[1]) for m in re.finditer(r"(?m)^(\d+)\|", Path(a[3]).read_text(encoding="utf-8"))}
        print(a[1], n, "added,", bad, "refused, missing:", [i for i in range(1, len(src) + 1) if i not in done][:40])
        return 0
    if a[:1] == ["draft"]:
        langs = a[1].split(",")
        src = [json.loads(s) for s in Path(a[2]).read_text(encoding="utf-8").splitlines() if s.strip()]
        rows = {}
        for f in a[3:]:
            for line in Path(f).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    n, *t = line.split("\u00a6")
                    if len(t) != len(langs) or int(n) in rows:
                        print("NOT READ, wrong number of parts or twice:", f, line[:90])
                        continue
                    rows[int(n)] = t
        plural = re.compile(r"(?<=[a-z])\{(?:s|x\d?|s_if\w*)\}")       # an English "s" at the end of a word; other languages say it another way
        for i, lang in enumerate(langs):
            have, n = load(lang), 0
            for k, en in enumerate(src, 1):
                new = rows[k][i].replace("\\n", "\n") if k in rows else en
                want, got = sorted(PLACES.findall(en)), sorted(PLACES.findall(new))
                if (want != got and sorted(PLACES.findall(plural.sub("", en))) != got) or sorted(re.findall(r"</?\w+", en)) != sorted(re.findall(r"</?\w+", new)):
                    print("NOT ADDED, places or marks differ:", lang, k, repr(en), "->", repr(new))
                    continue
                lead, tail = re.match(r"\s*", en).group(), re.search(r"\s*$", en).group()
                have[en] = (lead + new.strip() + tail, True)
                n += 1
            save(lang, have)
            print(lang, n, "of", len(src))
        print("left in English:", [src[k - 1] for k in range(1, len(src) + 1) if k not in rows])
        return 0
    if a[:1] == ["state"]:
        t = texts()
        for p in sorted(TS.glob("*.ts")):
            lang = p.stem.partition("_")[2]
            have = load(lang)
            print(lang, sum(x in have for x in t), "of", len(t), "texts;", sum(d for _, d in have.values()), "not checked by a person;", sum(x not in t for x in have), "no longer used")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
