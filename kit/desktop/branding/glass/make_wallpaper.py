# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Paints the Future Glass wallpaper, light and dark: folds of coloured silk with three glass drops that
really bend the picture behind them.  Run: python make_wallpaper.py .../usr/share/wallpapers/FutureGlass"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

W, H = 2560, 1440
SKY = {  # colour by height in the folds, low to high
    "light": ["#fff3ea", "#ffd3b8", "#ff9d73", "#f7b5c8", "#bcc8f5", "#8fc3f0", "#dff0fb"],
    "dark": ["#070b1c", "#141a45", "#3a1f63", "#8a2b57", "#e0562f", "#ffa552", "#152a5e"],
}


def ramp(t, colours):
    c = np.array([[int(h[i:i + 2], 16) for i in (5, 3, 1)] for h in colours], np.float32)
    x = np.clip(t, 0, 1) * (len(c) - 1)
    out = np.empty(t.shape + (3,), np.float32)
    for ch in range(3):
        out[..., ch] = np.interp(x, np.arange(len(c)), c[:, ch])
    return out


def silk(x, y, look):
    """Colour at any point (x, y); a drop asks for bent points."""
    u, v = x / W, y / H
    a = v + .16 * np.sin(2.1 * np.pi * u + .6) + .07 * np.sin(4.7 * np.pi * u + 5 * v)
    b = a + .10 * np.sin(3.1 * np.pi * (u * .8 + a * .9))
    fold = .5 + .5 * np.sin(5.2 * np.pi * b + 1.1 * np.sin(2 * np.pi * u))
    img = ramp(np.clip(.12 + .62 * b + .22 * (fold - .5), 0, 1), SKY[look])
    # light along the folds, as on cloth
    crest = np.clip(fold, 0, 1) ** 9
    img += (crest * (46 if look == "light" else 40))[..., None]
    img *= (1 - (.10 if look == "light" else .34) * (1 - fold) ** 3)[..., None]
    return img


def drop(img, look, cx, cy, r):
    x0, x1, y0, y1 = max(int(cx - r * 1.5), 0), min(int(cx + r * 1.5), W), max(int(cy - r * 1.5), 0), min(int(cy + r * 1.7), H)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    dx, dy = (xx - cx) / r, (yy - cy) / r
    d = np.sqrt(dx * dx + dy * dy)
    part = img[y0:y1, x0:x1]
    ds = np.sqrt(dx * dx + ((dy - .16) * 1.02) ** 2)          # its shadow, a little lower
    part *= (1 - (.20 if look == "light" else .45) * np.clip(1.38 - ds, 0, .38) / .38 * (d > .98))[..., None]
    z = np.sqrt(np.clip(1 - d * d, 0, 1))
    bend = 1 - .62 * (1 - z) ** 1.5                             # strongest at the edge
    seen = np.empty_like(part)
    for ch, k in enumerate((1.03, 1.0, .97)):                 # colours part slightly at the edge
        seen[..., ch] = silk(cx + (xx - cx) * bend * k * -1.9 + 40, cy + (yy - cy) * bend * k * -1.9, look)[..., ch]
    seen = seen * (.94 if look == "light" else .88) + (14 if look == "light" else 6)
    edge = np.clip((d - .80) / .20, 0, 1) ** 3
    lit = np.clip(-(dx * .55 + dy * .83), 0, 1)
    seen += (edge * (30 + 190 * lit ** 2 + 90 * np.clip(dx * .55 + dy * .83, 0, 1) ** 4))[..., None]
    spot = np.exp(-(((dx + .36) * .80 + (dy + .52) * -.6) ** 2 / .035 + ((dx + .36) * .6 + (dy + .52) * .80) ** 2 / .006))
    seen += (spot * 150)[..., None]
    m = np.clip((1 - d) * r / 1.6, 0, 1)[..., None]
    part[:] = part * (1 - m) + seen * m


def paint(look):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    img = silk(xx, yy, look)
    del xx, yy
    for d in ((1900, 560, 250), (1395, 905, 128), (2275, 1010, 78)):
        drop(img, look, *d)
    rng = np.random.default_rng(7)
    img += rng.normal(0, 1.1, (H, W, 1)).astype(np.float32)   # fine grain: no stripes in the smooth parts
    return np.clip(img, 0, 255).astype(np.uint8)


if __name__ == "__main__":
    out = Path(sys.argv[1])
    for look, folder in (("light", "images"), ("dark", "images_dark")):
        d = out / "contents" / folder
        d.mkdir(parents=True, exist_ok=True)
        img = paint(look)
        (d / f"{W}x{H}.jpg").write_bytes(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes())
        if look == "light":
            (out / "contents/screenshot.jpg").write_bytes(cv2.imencode(".jpg", cv2.resize(img, (500, 281), interpolation=cv2.INTER_AREA))[1].tobytes())
    (out / "metadata.json").write_text(json.dumps({"KPlugin": {"Authors": [{"Name": "Toparma Ltd"}], "Id": "FutureGlass",
                                                                "License": "MIT", "Name": "Future Glass"}}, indent=1) + "\n", newline="\n")
