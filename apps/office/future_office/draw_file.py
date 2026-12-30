# SPDX-FileCopyrightText: © 2026 Toparma Ltd
""".mydraw: a drawing. The same file as a presentation, with pages of any size."""
from __future__ import annotations

from . import deck as D

PAGE_SIZES = {                      # pixels at 96 dpi
    "A4": (794, 1123), "A3": (1123, 1587), "A5": (559, 794), "Letter": (816, 1056),
    "Poster (A2)": (1587, 2245), "Square social post": (1080, 1080), "Widescreen (16:9)": (1280, 720),
}


class Drawing(D.Deck):
    MIME = "application/x-future-mydraw"
    FORMAT = "mydraw"
    NAME = "Future Draw"

    @classmethod
    def blank(cls) -> "Drawing":
        d = cls(size=PAGE_SIZES["A4"])
        d.slides.append(D.new_slide("Blank", d.size, d.theme))
        return d
