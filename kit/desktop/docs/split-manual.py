#!/usr/bin/env python3
"""Cuts docs/user-manual.md into the files that the "future-os-help" skill reads. Run it after changing the manual."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TO = HERE.parent / "config/includes.chroot/usr/share/future-chat/skills/future-os-help/manual"
MOST = 7000                                      # characters: what a small AI can take in at once


def parts() -> dict[str, str]:
    text = (HERE / "user-manual.md").read_text(encoding="utf-8")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)\n?", "", text)
    out, contents = {}, []
    for n, sec in enumerate(re.split(r"(?m)^(?=## )", text)[1:], 1):
        title = sec.split("\n", 1)[0].lstrip("# ").strip()
        if title == "Contents":
            continue
        chunks, now = [], ""
        for sub in re.split(r"(?m)^(?=### )", sec):
            if now and len(now) + len(sub) > MOST:
                chunks.append(now)
                now = f"## {title}, continued\n\n"
            now += sub
        chunks.append(now)
        slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\d+\.?\s*", "", title).lower()).strip("-")[:40]
        for i, c in enumerate(chunks):
            name = f"{n:02}-{slug}" + (f"-{i + 1}" if len(chunks) > 1 else "") + ".md"
            out[name] = c.strip() + "\n"
            heads = [h for h in re.findall(r"(?m)^### (.+)$", c)]
            contents.append(f"- {name}: {title}" + (f" ({'; '.join(heads)})" if heads else ""))
    out["00-contents.md"] = "# The user manual\n\n" + "\n".join(contents) + "\n"
    return out


if __name__ == "__main__":
    new = parts()
    if "--check" in sys.argv:
        old = {p.name: p.read_text(encoding="utf-8") for p in TO.glob("*.md")}
        sys.exit(0 if old == new else "The help skill's copy of the manual is out of date: run docs/split-manual.py")
    TO.mkdir(parents=True, exist_ok=True)
    for p in TO.glob("*.md"):
        p.unlink()
    for name, text in new.items():
        (TO / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(new)} files, the longest {max(map(len, new.values())):,} characters")
