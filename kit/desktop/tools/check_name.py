# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Stops the old product name from coming back: looks for "Future OS" in everything a person can see.

    python tools/check_name.py [FOLDER...]     exit 1 and the places, when there are any (default: the whole kit)

The words may be split over two lines or stand in a translation. The one place where the old name stays is the folder in which the
office and studio apps keep each person's settings (~/.config/Future OS): moving it would lose them, and it is never shown."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD = re.compile(r"Future[\s\u00a0]+OS\b|Future\"?\s*\n[#/*\s\"']*OS\b|shinewithwilsons-dev/future-os\b")
STAYS = re.compile(r"(QSettings\(|setOrganizationName\()\"Future OS\"")
SKIP = {".git", "__pycache__", "node_modules", ".pytest_cache"}


def places(folders: list[Path]) -> list[str]:
    out = []
    for folder in folders:
        for p in ([folder] if folder.is_file() else sorted(folder.rglob("*"))):
            if not p.is_file() or p.is_symlink() or p.name in ("check_name.py", "translations.py") or SKIP & set(p.parts):
                continue
            data = p.read_bytes()
            if b"\0" in data[:8000]:                # a program or a picture: only its plain texts
                out += [f"{p}: in the program"] if re.search(rb"Future OS\b(?!\"?\x00)", data) and p.suffix.lower() not in (".png", ".jpg") else []
                continue
            text = STAYS.sub("", data.decode("utf-8", "replace"))
            out += [f"{p}:{text.count(chr(10), 0, m.start()) + 1}: {text[max(0, m.start() - 40):m.end() + 20]!r}" for m in OLD.finditer(text)]
    return out


if __name__ == "__main__":
    found = places([Path(x) for x in sys.argv[1:]] or [ROOT])
    print("\n".join(found) or "the old name is nowhere to be seen")
    sys.exit(1 if found else 0)
