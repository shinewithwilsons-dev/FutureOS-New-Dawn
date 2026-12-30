# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Draws Future Glass, the FutureOS New Dawn desktop look: three Plasma styles made from one drawing.

  future-glass        see-through, for PCs whose graphics can blur what is behind a panel
  future-glass-lite   "Frosted lite": nearly solid, no blur needed
  future-glass-solid  no see-through at all

Everything here is drawn by this script. Files it doesn't draw (sliders, calendar and so on)
come from Plasma's own default style, which Plasma falls back to by itself.
Run:  python make_theme.py OUTPUT_DIR     (OUTPUT_DIR = .../usr/share/plasma/desktoptheme)
"""
import gzip
import json
import sys
from pathlib import Path

# How strong the tint is. The numbers come from check_contrast.py: any weaker and text could
# drop below WCAG AA (4.5 to 1) over the worst wallpaper.
TINT = {"glass": .74, "lite": .94, "solid": 1.0}
BLURLESS = .95            # the same style on a PC where blur is off

CSS = """.ColorScheme-Text{color:#16191d;stop-color:#16191d}
.ColorScheme-Background{color:#f4f6fa;stop-color:#f4f6fa}
.ColorScheme-Highlight{color:#f26b3a;stop-color:#f26b3a}
.ColorScheme-NegativeText{color:#da4453;stop-color:#da4453}"""


class Svg:
    def __init__(self):
        self.defs, self.body, self.n, self.at = [], [], 0, 0

    def grad(self, kind, attrs, stops):
        self.n += 1
        s = "".join(f'<stop offset="{o}" stop-color="{c}" stop-opacity="{a}"/>' for o, c, a in stops)
        self.defs.append(f'<{kind}Gradient id="q{self.n}" gradientUnits="userSpaceOnUse" {attrs}>{s}</{kind}Gradient>')
        return f"url(#q{self.n})"

    def put(self, name, w, h, inner):
        """One slice, each in its own place so that no two overlap."""
        x, y = (self.at % 12) * 80, (self.at // 12) * 80
        self.at += 1
        self.body.append(f'<g id="{name}" transform="translate({x},{y})">'
                         f'<rect width="{w}" height="{h}" fill="#000000" fill-opacity="0"/>{inner}</g>')

    def hint(self, name, w=1, h=1):
        x, y = (self.at % 12) * 80, (self.at // 12) * 80
        self.at += 1
        self.body.append(f'<rect id="{name}" x="{x}" y="{y}" width="{w}" height="{h}" fill="#ff00ff"/>')

    def save(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        h = (self.at // 12 + 1) * 80
        text = (f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{h}" viewBox="0 0 960 {h}"><defs>'
                f'<style type="text/css" id="current-color-scheme">{CSS}</style>{"".join(self.defs)}</defs>'
                f'{"".join(self.body)}</svg>')
        with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, filename="") as z:
            z.write(text.encode())


L = 32                                       # length of the stretched edges
CORNERS = {"topleft": (1, 1), "topright": (0, 1), "bottomleft": (1, 0), "bottomright": (0, 0)}


def pie(r, cx, cy):
    """A quarter disc filling an r by r corner; its round side points away from (cx, cy)."""
    x, y = r * cx, r * cy
    ax, ay = r * (1 - cx), r * (1 - cy)
    sweep = 1 if cx == cy else 0
    return f"M{x},{y} L{ax},{y} A{r},{r} 0 0 {sweep} {x},{ay} Z"


def ring(r, w, cx, cy):
    """The outer w pixels of that quarter disc."""
    x, y, i = r * cx, r * cy, r - w
    ax, ay = r * (1 - cx), r * (1 - cy)
    bx, by = x + (ax > x or -1) * i, y + (ay > y or -1) * i
    s = 1 if cx == cy else 0
    return f"M{ax},{y} A{r},{r} 0 0 {s} {x},{ay} L{x},{by} A{i},{i} 0 0 {1 - s} {bx},{y} Z"


def frame(s, prefix, r, tint, cls="Background", rim=(.75, .34, .16), glow=.16, depth=9, shade=.10, margin=None,
          sides="tblr"):
    """Nine slices of glass. rim: brightness of the light edge at the top, the middle and the bottom.
    glow: light that gathers just inside the edge. shade: the thin inner shadow under the light edge."""
    p = prefix + "-" if prefix else ""
    col = f'class="ColorScheme-{cls}" fill="currentColor" fill-opacity="{tint}"'
    depth = min(depth, r)
    a, b = (r - depth) / r, (r - 1) / r
    inside = [(0, "#ffffff", 0), (round(a, 3), "#ffffff", 0), (round((a + b) / 2, 3), "#ffffff", round(glow * .3, 3)),
              (round(max(b - 1.2 / r, 0), 3), "#ffffff", glow), (round(b, 3), "#000000", shade), (1, "#000000", shade)]
    top, mid, low = rim

    s.put(p + "center", L, L, f'<rect width="{L}" height="{L}" {col}/>')
    for name, (cx, cy) in CORNERS.items():
        g = s.grad("radial", f'cx="{r * cx}" cy="{r * cy}" r="{r}"', inside)
        hi, lo = (top, mid) if cy else (mid * .8, low)
        e = s.grad("linear", f'x1="0" y1="0" x2="0" y2="{r}"', [(0, "#ffffff", hi), (1, "#ffffff", lo)])
        s.put(p + name, r, r, f'<path d="{pie(r, cx, cy)}" {col}/><path d="{pie(r, cx, cy)}" fill="{g}"/>'
                              f'<path d="{ring(r, 1, cx, cy)}" fill="{e}"/>')
    for name, (w, h, line, rect) in {
        "top": (L, r, f'x1="0" y1="{r}" x2="0" y2="0"', f'<rect width="{L}" height="1" fill="#ffffff" fill-opacity="{top}"/>'),
        "bottom": (L, r, f'x1="0" y1="0" x2="0" y2="{r}"', f'<rect y="{r - 1}" width="{L}" height="1" fill="#ffffff" fill-opacity="{low}"/>'),
        "left": (r, L, f'x1="{r}" y1="0" x2="0" y2="0"', 'x="0"'),
        "right": (r, L, f'x1="0" y1="0" x2="{r}" y2="0"', f'x="{r - 1}"'),
    }.items():
        g = s.grad("linear", line, inside)
        if name in ("left", "right"):
            e = s.grad("linear", f'x1="0" y1="0" x2="0" y2="{L}"', [(0, "#ffffff", mid), (1, "#ffffff", round(mid * .8, 3))])
            rect = f'<rect {rect} width="1" height="{L}" fill="{e}"/>'
        s.put(p + name, w, h, f'<rect width="{w}" height="{h}" {col}/><rect width="{w}" height="{h}" fill="{g}"/>{rect}')
    if margin is not None:
        margins(s, p, margin)


def margins(s, p, m):
    m = (m,) * 4 if isinstance(m, (int, float)) else m
    for side, v in zip(("top", "right", "bottom", "left"), m):
        s.hint(f"{p}hint-{side}-margin", v if side in ("left", "right") else 1, v if side in ("top", "bottom") else 1)


def mask(s, r):
    s.put("mask-center", L, L, f'<rect width="{L}" height="{L}" fill="#000000"/>')
    for name, (cx, cy) in CORNERS.items():
        s.put("mask-" + name, r, r, f'<path d="{pie(r, cx, cy)}" fill="#000000"/>')
    for name, (w, h) in {"top": (L, r), "bottom": (L, r), "left": (r, L), "right": (r, L)}.items():
        s.put("mask-" + name, w, h, f'<rect width="{w}" height="{h}" fill="#000000"/>')


def shadow(s, r, size, strength=.30):
    """A soft shadow outside a frame whose corner radius is r. A fine dark line at the very edge keeps
    the glass visible on a white background."""
    full = r + size
    def fall(start):
        out = [(round(start, 4), "#000000", round(min(strength * 1.25, 1), 3))]
        for i in range(1, 9):
            t = i / 8
            out.append((round(start + (1 - start) * t, 4), "#000000", round(strength * (1 - t) ** 2.4, 4)))
        return out
    s.put("shadow-center", L, L, "")
    for name, (cx, cy) in CORNERS.items():
        g = s.grad("radial", f'cx="{full * cx}" cy="{full * cy}" r="{full}"', [(0, "#000000", 0), (round((r - .5) / full, 4), "#000000", 0)] + fall(r / full))
        s.put("shadow-" + name, full, full, f'<rect width="{full}" height="{full}" fill="{g}"/>')
    for name, (w, h, line) in {
        "top": (L, size, f'x1="0" y1="{size}" x2="0" y2="0"'), "bottom": (L, size, f'x1="0" y1="0" x2="0" y2="{size}"'),
        "left": (size, L, f'x1="{size}" y1="0" x2="0" y2="0"'), "right": (size, L, f'x1="0" y1="0" x2="{size}" y2="0"')}.items():
        s.put("shadow-" + name, w, h, f'<rect width="{w}" height="{h}" fill="{s.grad("linear", line, fall(0))}"/>')
    margins(s, "shadow-", size)


def surface(tint, r, margin, size, strength=.30, thick=None, **kw):
    """A whole floating piece of glass: panel, popup, tooltip."""
    s = Svg()
    s.hint("hint-stretch-borders")
    frame(s, "", r, tint, margin=margin, **kw)
    mask(s, r)
    shadow(s, r, size, strength)
    if thick:
        s.put("thick-center", L, L, "")
        margins(s, "thick-", thick)
    return s


def controls(level, out):
    strong = {"glass": 0, "lite": .04, "solid": .08}[level]
    # taskbar buttons
    s = Svg()
    s.hint("hint-stretch-borders")
    frame(s, "normal", 9, .07 + strong, "Text", (.16, .07, .03), 0, shade=0, margin=4)
    frame(s, "minimized", 9, .02, "Text", (.05, .02, .0), 0, shade=0, margin=4)
    frame(s, "hover", 9, .16 + strong, "Text", (.42, .18, .08), .10, shade=0, margin=4)
    frame(s, "focus", 9, .34 + strong, "Highlight", (.60, .28, .16), .16, shade=.05, margin=4)
    frame(s, "attention", 9, .55, "NegativeText", (.55, .25, .12), .12, shade=.05, margin=4)
    frame(s, "progress", 9, .45, "Highlight", (.35, .15, .05), 0, shade=0, margin=4)
    for name, d in {"bottom": "M1,1 L7,1 L4,5 Z", "top": "M1,5 L7,5 L4,1 Z", "left": "M5,1 L5,7 L1,4 Z", "right": "M1,1 L1,7 L5,4 Z"}.items():
        s.put(f"group-expander-{name}", 8, 8, f'<path d="{d}" class="ColorScheme-Text" fill="currentColor" fill-opacity=".8"/>')
    s.save(out / "widgets/tasks.svgz")
    # highlighted rows in the launcher, the tray and lists
    s = Svg()
    s.hint("hint-stretch-borders")
    frame(s, "normal", 8, 0, "Text", (0, 0, 0), 0, shade=0, margin=4)
    frame(s, "hover", 8, .12 + strong, "Text", (.36, .15, .07), .08, shade=0, margin=4)
    frame(s, "selected", 8, .30 + strong, "Highlight", (.50, .24, .12), .12, shade=.04, margin=4)
    frame(s, "selected+hover", 8, .38 + strong, "Highlight", (.60, .30, .16), .14, shade=.04, margin=4)
    s.save(out / "widgets/viewitem.svgz")
    # the heading strip of a popup: a slightly brighter sheet with a hairline below it
    s = Svg()
    s.hint("hint-stretch-borders")
    for kind, edge in (("header", "bottom"), ("footer", "top")):
        for name in ("center", "top", "bottom", "left", "right", *CORNERS):
            w, h = (L if name in ("center", "top", "bottom") else 6), (L if name in ("center", "left", "right") else 6)
            line = ""
            if edge in name:
                y = h - 1 if edge == "bottom" else 0
                line = f'<rect y="{y}" width="{w}" height="1" class="ColorScheme-Text" fill="currentColor" fill-opacity=".14"/>'
            s.put(f"{kind}-{name}", w, h, line)
    margins(s, "", 6)
    s.save(out / "widgets/plasmoidheading.svgz")


def make(root, level, name, title, about):
    out = root / name
    for sub, tint in (("translucent", TINT[level]), ("", max(TINT[level], BLURLESS)), ("opaque", 1.0), ("solid", 1.0)):
        d = out / sub
        # Plasma draws the bar with its "solid" picture while a window touches it: keep that a little see-through
        bar = .88 if sub == "solid" and level == "glass" else tint
        surface(bar, 18, (4, 8, 4, 8), 18, .26, thick=6).save(d / "widgets/panel-background.svgz")
        surface(tint, 18, 8, 26, .34).save(d / "dialogs/background.svgz")
        surface(tint, 18, 10, 18, .24).save(d / "widgets/background.svgz")
        surface(min(tint + .06, 1), 10, 6, 12, .28, depth=6).save(d / "widgets/tooltip.svgz")
    controls(level, out)
    blur = level == "glass"
    (out / "metadata.json").write_text(json.dumps({"KPlugin": {
        "Authors": [{"Name": "Toparma Ltd"}], "Category": "", "Description": about, "EnabledByDefault": True, "Id": name,
        "License": "MIT", "Name": title, "Version": "0.7.1"}, "X-Plasma-API": "5.0"}, indent=1) + "\n", newline="\n")
    (out / "plasmarc").write_text(
        "[Wallpaper]\ndefaultWallpaperTheme=FutureGlass\ndefaultFileSuffix=.jpg\ndefaultWidth=2560\ndefaultHeight=1440\n\n"
        f"[ContrastEffect]\nenabled={'true' if blur else 'false'}\ncontrast=0.9\nintensity=1.0\nsaturation=1.7\n\n"
        f"[AdaptiveTransparency]\nenabled=true\n\n[BlurBehindEffect]\nenabled={'true' if blur else 'false'}\n", newline="\n")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    make(root, "glass", "future-glass", "Future Glass", "See-through glass panels with light edges")
    make(root, "lite", "future-glass-lite", "Future Glass (frosted lite)", "Frosted panels that need no blur")
    make(root, "solid", "future-glass-solid", "Future Glass (solid)", "The same shapes with no see-through")
    print("drawn:", sum(1 for _ in root.rglob("future-glass*/**/*.svgz")), "files")
