# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Draws the Future Glass window frames (light and dark, see-through and solid) for KWin's Aurorae engine.
Run:  python make_windows.py .../usr/share/aurorae/themes"""
import sys
from pathlib import Path

from make_theme import CORNERS, L, Svg, pie, ring

R, PAD, SIDE, TITLE = 13, 28, 4, 38          # corner, room for the shadow, side border, title bar
LOOK = {"Light": dict(glass="#f4f6fa", ink="#16191d", soft="#4a525d", line="#0b1020", rim=(.95, .60, .35), shadow=.34, away=.22),
        "Dark": dict(glass="#161a22", ink="#f0f3f8", soft="#b6bfcb", line="#000000", rim=(.42, .20, .10), shadow=.58, away=.40)}


def fall(start, strength):
    out = [(round(start, 4), "#000000", round(min(1, strength * 1.2), 3))]
    return out + [(round(start + (1 - start) * i / 8, 4), "#000000", round(strength * .8 * (1 - i / 8) ** 2.6, 4)) for i in range(1, 9)]


def window(s, prefix, c, tint, strength):
    """Shadow, glass and light edge as nine slices; the slices hold the shadow too, as Aurorae wants."""
    C, r = PAD + R, R
    top, mid, low = c["rim"]
    body = f'fill="{c["glass"]}" fill-opacity="{tint}"'
    s.put(f"{prefix}-center", L, L, f'<rect width="{L}" height="{L}" {body}/>')
    for name, (cx, cy) in CORNERS.items():
        g = s.grad("radial", f'cx="{C * cx}" cy="{C * cy}" r="{C}"', [(0, "#000000", 0), (round((r - .4) / C, 4), "#000000", 0)] + fall(r / C, strength))
        hi, lo = (top, mid) if cy else (mid * .8, low)
        e = s.grad("linear", f'x1="0" y1="0" x2="0" y2="{r}"', [(0, "#ffffff", hi), (1, "#ffffff", lo)])
        s.put(f"{prefix}-{name}", C, C, f'<rect width="{C}" height="{C}" fill="{g}"/><g transform="translate({PAD * cx},{PAD * cy})">'
              f'<path d="{pie(r, cx, cy)}" {body}/><path d="{ring(r, 1, cx, cy)}" fill="{e}"/></g>')
    for name, (w, h, line, sh, gl, rim) in {
        "top": (L, C, f'x1="0" y1="{PAD}" x2="0" y2="0"', (0, 0, L, PAD), (0, PAD, L, r), (0, PAD, L, 1, top)),
        "bottom": (L, C, f'x1="0" y1="{r}" x2="0" y2="{C}"', (0, r, L, PAD), (0, 0, L, r), (0, r - 1, L, 1, low)),
        "left": (C, L, f'x1="{PAD}" y1="0" x2="0" y2="0"', (0, 0, PAD, L), (PAD, 0, r, L), (PAD, 0, 1, L, mid * .9)),
        "right": (C, L, f'x1="{r}" y1="0" x2="{C}" y2="0"', (r, 0, PAD, L), (0, 0, r, L), (r - 1, 0, 1, L, mid * .9))}.items():
        g = s.grad("linear", line, fall(0, strength))
        box = lambda b: f'x="{b[0]}" y="{b[1]}" width="{b[2]}" height="{b[3]}"'
        s.put(f"{prefix}-{name}", w, h, f'<rect {box(sh)} fill="{g}"/><rect {box(gl)} {body}/><rect {box(rim)} fill="#ffffff" fill-opacity="{round(rim[4], 3)}"/>')


def window_mask(s):
    C, r = PAD + R, R
    s.put("mask-center", L, L, f'<rect width="{L}" height="{L}" fill="#000000"/>')
    for name, (cx, cy) in CORNERS.items():
        s.put("mask-" + name, C, C, f'<path transform="translate({PAD * cx},{PAD * cy})" d="{pie(r, cx, cy)}" fill="#000000"/>')
    for name, (w, h, x, y, ww, hh) in {"top": (L, C, 0, PAD, L, r), "bottom": (L, C, 0, 0, L, r),
                                       "left": (C, L, PAD, 0, r, L), "right": (C, L, 0, 0, r, L)}.items():
        s.put("mask-" + name, w, h, f'<rect x="{x}" y="{y}" width="{ww}" height="{hh}" fill="#000000"/>')


# our own signs, drawn on a 24 x 24 button
SIGNS = {
    "close": "M8.2,8.2 L15.8,15.8 M15.8,8.2 L8.2,15.8", "minimize": "M7.8,14.6 L16.2,14.6",
    "maximize": "M8.6,10.2 A1.8,1.8 0 0 1 10.4,8.4 L13.6,8.4 A1.8,1.8 0 0 1 15.4,10.2 L15.4,13.8 A1.8,1.8 0 0 1 13.6,15.6 L10.4,15.6 A1.8,1.8 0 0 1 8.6,13.8 Z",
    "restore": "M7.8,11.4 L12.6,11.4 L12.6,16.2 L7.8,16.2 Z M10.4,8.6 L15.4,8.6 L15.4,13.6",
    "alldesktops": "M12,9.6 A2.4,2.4 0 1 1 11.99,9.6 Z", "keepabove": "M8,14 L12,10 L16,14", "keepbelow": "M8,10 L12,14 L16,10",
    "shade": "M8,9 L16,9 M9,14.5 L12,11.8 L15,14.5", "help": "M9.8,10 A2.2,2.2 0 1 1 12,12.3 L12,13.4 M12,15.6 L12,15.9",
    "appmenu": "M8,9 L16,9 M8,12 L16,12 M8,15 L16,15"}


def button(kind, c, out):
    s = Svg()
    for state, sign, bead, alpha in (("active", c["ink"], c["ink"], .07), ("inactive", c["soft"], c["ink"], .0), ("deactivated", c["soft"], c["ink"], 0),
                                     ("hover", "#ffffff" if kind == "close" else c["ink"], "#c42b1c" if kind == "close" else c["ink"], .95 if kind == "close" else .18),
                                     ("hover-inactive", "#ffffff" if kind == "close" else c["ink"], "#c42b1c" if kind == "close" else c["ink"], .95 if kind == "close" else .14),
                                     ("pressed", "#ffffff" if kind == "close" else c["ink"], "#8f1d12" if kind == "close" else c["ink"], .95 if kind == "close" else .30)):
        light = s.grad("linear", 'x1="0" y1="2" x2="0" y2="22"', [(0, "#ffffff", .55 if alpha else 0), (.45, "#ffffff", .10 if alpha else 0), (1, "#ffffff", .18 if alpha else 0)])
        s.put(f"{state}-center", 24, 24,
              f'<circle cx="12" cy="12" r="10" fill="{bead}" fill-opacity="{alpha}"/>'
              f'<circle cx="12" cy="12" r="9.5" fill="none" stroke="{light}" stroke-width="1"/>'
              f'<path d="{SIGNS[kind]}" fill="none" stroke="{sign}" stroke-opacity="{.5 if state == "deactivated" else 1}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>')
    s.save(out / f"{kind}.svgz")


def rgb(h):
    return ",".join(str(int(h[i:i + 2], 16)) for i in (1, 3, 5)) + ",255"


def make(root, mode, solid):
    c, name = LOOK[mode], f"FutureGlass{'Solid' if solid else ''}{mode}"
    out = root / name
    tint = 1.0 if solid else .80
    s = Svg()
    s.hint("hint-stretch-borders")
    window(s, "decoration", c, tint, c["shadow"])
    window(s, "decoration-inactive", c, 1.0 if solid else .76, c["away"])
    for p, t in (("decoration-maximized", tint), ("decoration-maximized-inactive", tint)):
        s.put(f"{p}-center", L, TITLE, f'<rect width="{L}" height="{TITLE}" fill="{c["glass"]}" fill-opacity="{t}"/>'
              f'<rect width="{L}" height="1" fill="#ffffff" fill-opacity="{c["rim"][1]}"/>')
    if not solid:
        window_mask(s)
    s.save(out / "decoration.svgz")
    for kind in SIGNS:
        button(kind, c, out)
    (out / f"{name}rc").write_text("\n".join([
        "[General]", f"ActiveTextColor={rgb(c['ink'])}", f"InactiveTextColor={rgb(c['soft'])}", "UseTextShadow=false",
        "TitleAlignment=Center", "TitleVerticalAlignment=Center", "Animation=120", "", "[Layout]",
        f"BorderLeft={SIDE}", f"BorderRight={SIDE}", f"BorderBottom={SIDE}", "TitleHeight=24", "TitleEdgeTop=7", "TitleEdgeBottom=7",
        "TitleEdgeLeft=9", "TitleEdgeRight=9", "TitleEdgeTopMaximized=7", "TitleEdgeBottomMaximized=7", "TitleEdgeLeftMaximized=9",
        "TitleEdgeRightMaximized=9", "TitleBorderLeft=8", "TitleBorderRight=8", "ButtonWidth=24", "ButtonHeight=24", "ButtonSpacing=5",
        "ButtonMarginTop=0", "ExplicitButtonSpacer=8", f"PaddingLeft={PAD}", f"PaddingRight={PAD}", f"PaddingTop={PAD}", f"PaddingBottom={PAD}", ""]), newline="\n")
    title = f"Future Glass {'Solid ' if solid else ''}{mode}"
    (out / "metadata.desktop").write_text(f"[Desktop Entry]\nName={title}\nComment=Window frames of FutureOS New Dawn\nX-KDE-PluginInfo-Author=FutureOS New Dawn\n"
                                          f"X-KDE-PluginInfo-Name={name}\nX-KDE-PluginInfo-Version=0.7.1\nX-KDE-PluginInfo-License=MIT\nType=Service\n", newline="\n")


if __name__ == "__main__":
    for mode in LOOK:
        for solid in (False, True):
            make(Path(sys.argv[1]), mode, solid)
