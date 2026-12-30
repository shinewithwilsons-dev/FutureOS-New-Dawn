# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The frosted side bars must keep every text colour readable over any wallpaper."""
import itertools

import pytest

from future_welcome import theme


def lum(c):
    f = [x / 255 / 12.92 if x / 255 <= .04045 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("text", ["ink", "muted"])
def test_text_reads_over_any_wallpaper(mode, text):
    c = theme.PALETTES[mode]
    ink, sheet, worst = lum(rgb(c[text])), rgb(c["surface"]), 99
    for wall in itertools.product(range(0, 256, 51), repeat=3):
        back = theme._frost_colour(wall, mode == "dark")
        seen = tuple(s * theme.FROST_TINT + b * (1 - theme.FROST_TINT) for s, b in zip(sheet, back))
        a, b = sorted((lum(seen), ink), reverse=True)
        worst = min(worst, (a + .05) / (b + .05))
    assert worst >= 4.5, f"{mode} {text}: {worst:.2f}"
