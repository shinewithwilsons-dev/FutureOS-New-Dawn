# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Turning Ultron's written answers into something that sounds right when read aloud."""
from __future__ import annotations

import re
from future_lang import tr

LONGEST = 200
_ABBR = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|Mr|Mrs|Ms|Dr|St|No|approx)|\b[A-Z])\.$", re.I)
_END = re.compile(r"[.!?…][\"')\]*_]*(?=\s)|\n+")


def clean(text: str) -> str:
    """Drop markdown, code, links and emoji, which sound like nonsense when spoken."""
    t = re.sub(r"https?://\S+", "the link on screen", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text))
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"^\s*(?:#{1,6}|[-*•+]|>)\s+", "", t, flags=re.M)
    t = re.sub(r"\*\*|__|\*|(?<!\w)_|_(?!\w)|~~", "", t)
    t = re.sub("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", "", t)
    return " ".join(t.split())


class Sentences:
    """Feed it text as it arrives; it gives back whole sentences ready to speak."""

    def __init__(self) -> None:
        self.buf = ""
        self.code = False

    def feed(self, text: str) -> list[str]:
        self.buf += text
        return self._take(False)

    def finish(self) -> list[str]:
        out = self._take(True)
        self.buf, self.code = "", False
        return out

    def _take(self, final: bool) -> list[str]:
        out: list[str] = []
        while True:
            fence = self.buf.find("```")
            if self.code:                               # inside a code block: skip to its end
                if fence < 0:
                    self.buf = "" if final else self.buf[-2:]
                    return out
                self.buf, self.code = self.buf[fence + 3:], False
                continue
            zone = self.buf if fence < 0 else self.buf[:fence]
            cut = self._cut(zone)
            if cut:
                self._add(out, zone[:cut])
                self.buf = self.buf[cut:]
            elif fence >= 0:
                self._add(out, zone)
                out.append(tr("I've put the details on screen."))
                self.buf, self.code = self.buf[fence + 3:], True
            else:
                if final:
                    self._add(out, zone)
                    self.buf = ""
                return out

    @staticmethod
    def _cut(zone: str) -> int:
        for m in _END.finditer(zone):
            head = zone[:m.end()]
            if zone[m.start()] == "\n":
                if head.strip():
                    return m.end()
                continue
            word = head.rstrip("\"')]*_")
            if _ABBR.search(word) or re.search(r"(?:^|\n)\s*\d+\.$", word):      # "e.g." or "1." in a list
                continue
            return m.end()
        return 0

    @staticmethod
    def _add(out: list[str], text: str) -> None:
        said = clean(text)
        if re.search(r"\w", said):
            while len(said) > LONGEST:                  # long ones start sooner, and use less memory, in parts
                cut = max(said.rfind(c, 40, LONGEST) for c in (", ", "; ", ": "))
                cut = cut + 1 if cut > 0 else said.rfind(" ", 40, LONGEST)
                if cut <= 0:
                    break
                out.append(said[:cut].strip())
                said = said[cut:].strip()
            out.append(said)
