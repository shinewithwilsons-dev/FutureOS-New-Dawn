# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Draws the FutureOS New Dawn app icons: rounded glass tiles with a simple symbol inside. All shapes are our own.

  python make_icons.py OUT      writes OUT/scalable/NAME.svg, OUT/22/NAME.svg and OUT/16/NAME.svg

Only gradients and plain shapes are used: KDE draws SVG with Qt, which knows no blur filters. The small
sizes get a fuller tile, a stronger body and a bolder symbol, so they still read at 16 and 22 pixels.
Names are never drawn into a picture; the desktop writes them underneath."""
import sys
from pathlib import Path

NAVY = ("#46509c", "#1a1f4a")
ORANGE, SUN = "#f26b3a", "#ffd27a"


def st(d, w=8, c="#fff", o=1):
    return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" stroke-opacity="{o}"/>'


def fl(d, c="#fff", o=1):
    return f'<path d="{d}" fill="{c}" fill-opacity="{o}"/>'


def rr(x, y, w, h, r, c="#fff", o=1):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{c}" fill-opacity="{o}"/>'


def ci(x, y, r, c="#fff", o=1):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}" fill-opacity="{o}"/>'


def ring(x, y, r, w, c="#fff", o=1):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{c}" stroke-width="{w}" stroke-opacity="{o}"/>'


def sun(x, y, r, lines="#fff", w=6):
    """The FutureOS New Dawn sunrise."""
    return (fl(f"M{x - r},{y} A{r},{r} 0 0 1 {x + r},{y} Z", "url(#sun)")
            + st(f"M{x - r * 1.25},{y + w * 1.6} H{x + r * 1.25} M{x - r * .85},{y + w * 3.5} H{x + r * .85} M{x - r * .45},{y + w * 5.4} H{x + r * .45}", w, lines))


def gear(x, y, r, c="#fff", hole=None):
    import math
    pts = []
    for i in range(8):
        for da, rad in ((-13, r), (13, r), (19, r * .76), (26, r * .76)):
            a = math.radians(i * 45 + da)
            pts.append(f"{x + rad * math.cos(a):.1f},{y + rad * math.sin(a):.1f}")
    return fl("M" + " L".join(pts) + " Z", c) + (ci(x, y, r * .34, hole) if hole else "")


PAGE = "M38,26 H74 L92,44 V96 A6,6 0 0 1 86,102 H42 A6,6 0 0 1 36,96 V32 A6,6 0 0 1 42,26 Z"
SHIELD = "M64,24 L94,35 V60 C94,82 82,97 64,105 C46,97 34,82 34,60 V35 Z"
BUBBLE = "M40,30 H88 A13,13 0 0 1 101,43 V71 A13,13 0 0 1 88,84 H62 L44,100 V84 H40 A13,13 0 0 1 27,71 V43 A13,13 0 0 1 40,30 Z"
WINDOW = rr(26, 32, 76, 60, 9) + rr(26, 32, 76, 15, 7, "#000", .22)

# name: (light colour, deep colour, symbol, symbol for 16 and 22 pixels)
APPS = {
    # Studio
    "future-photo": ("#ffa64d", "#ee4f33", ci(84, 46, 10, SUN) + fl("M24,94 L52,54 L72,80 L83,67 L104,94 Z"), ci(86, 42, 13, SUN) + fl("M18,98 L50,46 L72,78 L84,62 L110,98 Z")),
    "future-vector": ("#ff86b0", "#d1175a", fl("M64,22 L89,60 L72,98 H56 L39,60 Z") + ci(64, 64, 7, "#d1175a") + st("M64,30 V56", 4, "#d1175a") + rr(52, 102, 24, 7, 3.5, "#fff", .8), fl("M64,14 L98,62 L76,108 H52 L30,62 Z") + ci(64, 66, 11, "#d1175a")),
    "future-cut": ("#ff7b7b", "#c02020", rr(24, 36, 80, 56, 9) + "".join(rr(30 + 17 * i, y, 9, 7, 2, "#c02020") for i in range(5) for y in (41, 80)) + fl("M56,53 L76,64 L56,75 Z", "#c02020"), rr(16, 28, 96, 72, 12) + fl("M50,44 L84,64 L50,84 Z", "#c02020")),
    "future-pdf": ("#ff9370", "#d03c10", fl(PAGE) + fl("M74,26 V38 A6,6 0 0 0 80,44 H92 Z", "#ffb9a3") + st("M48,60 H80 M48,73 H80 M48,86 H68", 6, "#d03c10"), fl("M32,14 H78 L100,36 V114 H32 Z") + st("M46,58 H86 M46,82 H74", 12, "#d03c10")),
    "future-layout": ("#f79abb", "#a81250", rr(34, 24, 60, 80, 7) + rr(42, 32, 44, 22, 3, "#a81250") + st("M44,64 H60 M44,75 H60 M44,86 H60 M69,64 H84 M69,75 H84 M69,86 H84", 5, "#a81250"), rr(26, 12, 76, 104, 9) + rr(38, 24, 52, 32, 3, "#a81250") + st("M44,74 H56 M44,94 H56 M74,74 H84 M74,94 H84", 11, "#a81250")),
    "future-sound": ("#3fe0c4", "#007f72", st("M28,58 V70 M40,48 V80 M52,34 V94 M64,44 V84 M76,28 V100 M88,46 V82 M100,57 V71", 7), st("M24,50 V78 M44,30 V98 M64,46 V82 M84,20 V108 M104,48 V80", 12)),
    "future-motion": ("#b394ff", "#5229ad", fl("M52,38 Q52,33 57,36 L97,60 Q102,64 97,68 L57,92 Q52,95 52,90 Z") + st("M24,50 H40 M18,64 H40 M24,78 H40", 6, "#fff", .8), fl("M46,24 L108,64 L46,104 Z") + st("M16,46 H30 M16,82 H30", 11, "#fff", .85)),
    "future-design": ("#9d9df6", "#3a3ab5", rr(38, 22, 46, 84, 9) + rr(45, 32, 32, 22, 3, "#5a5ad6") + st("M48,64 H74 M48,75 H62", 5, "#a9a9ee") + '<path d="M72,70 L104,84 L89,89 L84,104 Z" fill="#1b1b3a" stroke="#fff" stroke-width="4" stroke-linejoin="round"/>', rr(28, 12, 62, 104, 12) + rr(40, 26, 38, 30, 3, "#5a5ad6") + '<path d="M66,64 L114,86 L92,94 L84,116 Z" fill="#1b1b3a" stroke="#fff" stroke-width="6" stroke-linejoin="round"/>'),
    # Office
    "future-office": ("#ff9a5c", "#d9481c", rr(28, 28, 32, 32, 8) + rr(68, 28, 32, 32, 8, "#fff", .8) + rr(28, 68, 32, 32, 8, "#fff", .8) + rr(68, 68, 32, 32, 8, SUN), rr(18, 18, 42, 42, 9) + rr(68, 18, 42, 42, 9, "#fff", .8) + rr(18, 68, 42, 42, 9, "#fff", .8) + rr(68, 68, 42, 42, 9, SUN)),
    "future-write": ("#ff8e5e", "#d9481c", fl(PAGE) + st("M48,50 H64 M48,63 H78 M48,76 H70", 6, "#e8622f") + st("M98,64 L78,90", 12, "#7a2a10") + st("M98,64 L78,90", 7, SUN), fl("M24,14 H92 V114 H24 Z") + st("M40,40 H76 M40,64 H76 M40,88 H60", 12, "#d9481c")),
    "future-sheets": ("#6fc874", "#1f6a25", rr(26, 30, 76, 68, 8) + rr(26, 30, 76, 17, 7, "#2e7d32", .55) + st("M52,47 V98 M77,47 V98 M26,64 H102 M26,81 H102", 4, "#2e7d32"), rr(14, 18, 100, 92, 10) + st("M48,20 V108 M14,48 H112 M14,78 H112", 9, "#2e7d32")),
    "future-slides": ("#ffb14d", "#e0561f", rr(24, 30, 80, 52, 7) + st("M64,82 V92 M48,102 L64,90 L80,102", 6) + st("M38,68 L52,56 L64,63 L88,43", 6, "#e0561f"), rr(12, 18, 104, 66, 9) + st("M64,86 V98 M42,112 L64,98 L86,112", 10) + st("M30,64 L52,46 L68,56 L96,34", 11, "#e0561f")),
    "future-draw": ("#c072d6", "#631585", ring(50, 54, 21, 7) + rr(58, 58, 40, 40, 6, "#fff", .92) + fl("M88,24 L103,49 H73 Z", SUN), ring(44, 48, 26, 12) + rr(56, 58, 54, 54, 8)),
    "future-notes": ("#f27aa6", "#a3134b", fl("M38,28 H90 A6,6 0 0 1 96,34 V78 L74,100 H38 A6,6 0 0 1 32,94 V34 A6,6 0 0 1 38,28 Z") + fl("M96,78 H80 A6,6 0 0 0 74,84 V100 Z", "#f2a4c0") + st("M45,47 H83 M45,61 H83 M45,75 H62", 6, "#c2185b"), fl("M18,16 H110 V78 L78,112 H18 Z") + st("M38,44 H90 M38,72 H66", 12, "#c2185b")),
    "future-calendar": ("#64b2f7", "#1160b0", rr(28, 34, 72, 66, 9) + rr(28, 34, 72, 20, 8, "#ff7a59") + st("M46,26 V40 M82,26 V40", 7) + "".join(rr(x, y, 10, 9, 2.5, "#1976d2") for x in (39, 59, 79) for y in (62, 79)), rr(16, 24, 96, 88, 11) + rr(16, 24, 96, 28, 10, "#ff7a59") + st("M42,14 V32 M86,14 V32", 11) + rr(34, 64, 22, 30, 4, "#1976d2") + rr(72, 64, 22, 30, 4, "#1976d2")),
    "future-mail": ("#3fc0b0", "#006658", rr(24, 36, 80, 56, 9) + st("M30,44 L64,70 L98,44", 6, "#00796b"), rr(12, 26, 104, 76, 11) + st("M20,38 L64,74 L108,38", 11, "#00796b")),
    "future-data": ("#3fb9c4", "#0a565c", fl("M30,38 A34,13 0 0 1 98,38 V90 A34,13 0 0 1 30,90 Z") + st("M32,40 A32,11 0 0 0 96,40 M32,58 A32,11 0 0 0 96,58 M32,75 A32,11 0 0 0 96,75", 5, "#0f7a80") + ci(84, 88, 5, SUN), fl("M18,32 A46,17 0 0 1 110,32 V96 A46,17 0 0 1 18,96 Z") + st("M20,36 A44,15 0 0 0 108,36 M20,66 A44,15 0 0 0 108,66", 11, "#0f7a80")),
    "future-calculator": ("#8f97b3", "#343a52", rr(34, 24, 60, 80, 9) + rr(42, 32, 44, 17, 4, "#343a52") + "".join(rr(x, y, 11, 10, 3, "#e0561f" if x == 75 else "#6b7391") for x in (42, 58.5, 75) for y in (57, 72, 87)), rr(22, 12, 84, 104, 12) + rr(34, 24, 60, 26, 5, "#343a52") + "".join(rr(x, y, 24, 20, 5, "#e0561f" if x == 70 else "#6b7391") for x in (34, 70) for y in (60, 88))),
    # FutureOS New Dawn
    "future-control": ("#8293ad", "#27324a", st("M30,44 H98 M30,64 H98 M30,84 H98", 6, "#fff", .55) + ci(80, 44, 10, "#ff9a5c") + ci(48, 64, 10) + ci(72, 84, 10, SUN), st("M18,40 H110 M18,86 H110", 11, "#fff", .6) + ci(82, 40, 18, "#ff9a5c") + ci(46, 86, 18)),
    "future-welcome": ("#ffa56b", "#8a2f6b", sun(64, 66, 28), sun(64, 68, 36, w=9)),
    "future-backup": ("#74a7e8", "#234a90", rr(30, 74, 68, 26, 8) + ci(86, 87, 5, "#2f8f4e") + st("M42,87 H64", 5, "#234a90") + st("M64,64 V30 M49,44 L64,28 L79,44", 8, SUN), rr(18, 80, 92, 34, 9) + st("M64,70 V22 M42,44 L64,20 L86,44", 13, SUN)),
    "future-snapshots": ("#8aa0f0", "#36409a", ring(64, 66, 34, 7) + st("M64,46 V67 L78,76", 7, SUN) + fl("M24,40 L48,34 L41,58 Z"), ring(64, 66, 44, 13) + st("M64,42 V68 L82,78", 12, SUN)),
    "future-fans": ("#6fd0ea", "#125f86", "".join(f'<path d="M64,64 C52,46 58,26 74,28 C86,32 80,52 64,64 Z" fill="#fff" transform="rotate({a} 64 64)"/>' for a in (0, 90, 180, 270)) + ci(64, 64, 9, SUN) + ring(64, 64, 41, 4, "#fff", .6), "".join(f'<path d="M64,64 C44,40 54,10 80,14 C100,22 88,48 64,64 Z" fill="#fff" transform="rotate({a} 64 64)"/>' for a in (0, 120, 240)) + ci(64, 64, 14, SUN)),
    "future-browser": ("#58a5ff", "#17348c", ci(64, 64, 30, "#1d4fae") + ring(64, 64, 30, 5) + '<ellipse cx="64" cy="64" rx="12" ry="30" fill="none" stroke="#fff" stroke-width="4"/>' + st("M35,64 H93", 4) + st("M22,79 C32,94 88,70 106,45", 6, "url(#sun)") + ci(105, 45, 7, SUN), ring(64, 64, 42, 10) + '<ellipse cx="64" cy="64" rx="17" ry="42" fill="none" stroke="#fff" stroke-width="8"/>' + st("M22,64 H106", 8) + ci(104, 28, 14, SUN)),
    "future-shield": ("#62c267", "#125018", fl(SHIELD) + fl("M47,62 A17,17 0 0 1 81,62 Z", "url(#sun)") + st("M43,71 H85 M50,81 H78", 6, "#2e7d32"), fl("M64,10 L108,26 V60 C108,90 90,110 64,120 C38,110 20,90 20,60 V26 Z") + st("M42,62 L58,80 L88,44", 14, "#2e7d32")),
    "future-archive": ("#f7b45c", "#a3541a", rr(28, 34, 72, 20, 6) + fl("M33,59 H95 V92 A7,7 0 0 1 88,99 H40 A7,7 0 0 1 33,92 Z", "#fff", .9) + st("M64,38 V46 M64,60 V66", 7, "#a3541a") + rr(55, 70, 18, 16, 4, "#a3541a"), rr(14, 22, 100, 28, 7) + fl("M22,58 H106 V110 H22 Z", "#fff", .92) + rr(50, 66, 28, 20, 5, "#a3541a")),
    "future-copy": ("#6a78d8", "#1c2358", rr(28, 26, 42, 54, 8, "#aab4f5") + rr(50, 44, 48, 58, 8) + st("M62,74 H84 M75,63 L86,74 L75,85", 7, ORANGE), rr(14, 14, 56, 70, 10, "#aab4f5") + rr(44, 36, 70, 80, 11) + st("M60,76 H94 M80,58 L98,76 L80,94", 12, ORANGE)),
    "future-music": ("#ff9a5c", "#b3155c", ring(64, 64, 40, 4, "#fff", .3) + fl("M53,36 L90,28 V78 A11,10 0 1 1 82,69 V46 L61,51 V86 A11,10 0 1 1 53,77 Z"), fl("M44,28 L102,14 V84 A17,15 0 1 1 90,71 V40 L56,48 V98 A17,15 0 1 1 44,85 Z")),
    "future-link": ("#45c4b6", "#00594e", rr(22, 36, 58, 42, 7) + rr(16, 82, 66, 7, 3.5) + '<rect x="78" y="44" width="28" height="52" rx="7" fill="#e0f2f1" stroke="#00695c" stroke-width="4"/>' + st("M38,57 H62 M54,49 L62,57 L54,65", 5, "#00796b"), rr(10, 22, 74, 56, 9) + rr(10, 88, 62, 11, 5) + '<rect x="72" y="42" width="44" height="72" rx="10" fill="#fff" stroke="#00695c" stroke-width="8"/>'),
    # Ultron
    "future-os": ("#5b62c8", "#17193f", ring(64, 64, 38, 5, "url(#sun)") + sun(64, 63, 20, "url(#sun)", 5), sun(64, 66, 38, "url(#sun)", 9)),
    "future-start": ("#ffa56b", "#c8431c", "".join(rr(x, y, 20, 20, 6, "#fff" if (x, y) != (54, 54) else "#ffe3a3") for x in (27, 54, 81) for y in (27, 54, 81)), "".join(rr(x, y, 28, 28, 8, "#fff" if (x, y) != (50, 50) else "#ffe3a3") for x in (12, 50, 88) for y in (12, 50, 88))),
    "future-orb": ("#5b62c8", "#17193f", ring(64, 64, 38, 5, "url(#sun)") + sun(64, 63, 20, "url(#sun)", 5), sun(64, 66, 38, "url(#sun)", 9)),
    "future-chat": ("#6a73dc", "#1b2052", fl(BUBBLE, "#fff", .95) + fl("M48,58 A16,16 0 0 1 80,58 Z", "url(#sun)") + st("M44,66 H84 M52,75 H76", 5, "#3a429a"), fl("M26,16 H102 A14,14 0 0 1 116,30 V74 A14,14 0 0 1 102,88 H64 L38,112 V88 H26 A14,14 0 0 1 12,74 V30 A14,14 0 0 1 26,16 Z") + fl("M40,62 A24,24 0 0 1 88,62 Z", "url(#sun)")),
    "future-voice": ("#6a73dc", "#1b2052", rr(52, 26, 24, 46, 12, "url(#sun)") + st("M40,60 A24,24 0 0 0 88,60 M64,84 V98 M50,100 H78", 7), rr(44, 12, 40, 62, 20, "url(#sun)") + st("M28,60 A36,36 0 0 0 100,60 M64,98 V112", 12)),
    "future-command": ("#6a73dc", "#1b2052", rr(24, 32, 80, 54, 9, "#0f1230", .75) + '<rect x="24" y="32" width="80" height="54" rx="9" fill="none" stroke="#fff" stroke-width="6"/>' + fl("M50,66 A14,14 0 0 1 78,66 Z", "url(#sun)") + st("M46,74 H82", 5, "url(#sun)") + st("M48,100 H80", 7), rr(14, 20, 100, 70, 11) + fl("M42,68 A22,22 0 0 1 86,68 Z", ORANGE) + st("M44,108 H84", 12)),
    "future-pilot-stop": ("#ff7b7b", "#a01818", fl("M50,28 H78 L100,50 V78 L78,100 H50 L28,78 V50 Z") + rr(50, 50, 28, 28, 5, "#c62828"), fl("M42,14 H86 L114,42 V86 L86,114 H42 L14,86 V42 Z") + rr(44, 44, 40, 40, 6, "#c62828")),
    # Windows programs and games
    "future-winrun": ("#8fb4d0", "#2d4a63", WINDOW + fl("M55,57 L78,69 L55,82 Z", "#2d6a94"), rr(12, 20, 104, 88, 12) + fl("M48,40 L90,64 L48,88 Z", "#2d6a94")),
    "future-wine-settings": ("#a3b5bf", "#3a4d57", WINDOW + ci(86, 84, 23, "#3a4d57") + gear(86, 84, 19, SUN, "#3a4d57"), rr(10, 16, 88, 74, 11) + ci(82, 80, 37, "#3a4d57") + gear(82, 80, 31, SUN, "#3a4d57")),
    "future-wine-uninstall": ("#a3b5bf", "#3a4d57", WINDOW + ci(86, 84, 21, "#e53935") + st("M77,84 H95", 7), rr(10, 16, 88, 74, 11) + ci(82, 80, 33, "#e53935") + st("M66,80 H98", 12)),
    "future-gaming": ("#9a7cf0", "#3d2096", fl("M42,44 H86 C102,44 108,70 106,86 C104,100 92,98 84,84 H44 C36,98 24,100 22,86 C20,70 26,44 42,44 Z") + st("M46,56 V72 M38,64 H54", 6, "#5a35c0") + ci(78, 59, 5, "#5a35c0") + ci(88, 69, 5, ORANGE), fl("M36,32 H92 C114,32 122,72 118,92 C114,112 96,104 88,86 H40 C32,104 14,112 10,92 C6,72 14,32 36,32 Z") + st("M42,46 V74 M28,60 H56", 11, "#5a35c0") + ci(86, 60, 11, ORANGE)),
    "future-get-games": ("#6d9fd0", "#1c3558", st("M64,26 V66 M47,51 L64,68 L81,51", 9, SUN) + st("M30,74 V90 A8,8 0 0 0 38,98 H90 A8,8 0 0 0 98,90 V74", 8), st("M64,14 V68 M40,46 L64,70 L88,46", 14, SUN) + st("M18,78 V110 H110 V78", 13)),
}

DEFS = '''<linearGradient id="body" x1="0" y1="0" x2="0.35" y2="1"><stop offset="0" stop-color="{a}" stop-opacity="{o}"/><stop offset="1" stop-color="{b}" stop-opacity="{o2}"/></linearGradient>
<linearGradient id="rim" x1="0" y1="0" x2="0.3" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".95"/><stop offset=".45" stop-color="#fff" stop-opacity=".22"/><stop offset="1" stop-color="#fff" stop-opacity=".55"/></linearGradient>
<linearGradient id="sun" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd27a"/><stop offset="1" stop-color="#f7803f"/></linearGradient>'''
DEFS_BIG = '''
<linearGradient id="sheen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".62"/><stop offset="1" stop-color="#fff" stop-opacity=".04"/></linearGradient>
<radialGradient id="deep" cx=".5" cy="1.05" r=".75"><stop offset="0" stop-color="{a}" stop-opacity=".95"/><stop offset="1" stop-color="{a}" stop-opacity="0"/></radialGradient>
<radialGradient id="spot" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#fff" stop-opacity=".9"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>'''


def shade(symbol):
    """The symbol again in black, for a soft shadow under it."""
    import re
    s = re.sub(r'(fill|stroke)="(?!none)[^"]+"', r'\1="#000"', symbol)
    return "".join(f'<g transform="translate(0 {dy})" opacity="{o}">{s}</g>' for dy, o in ((4.5, .07), (3, .09), (1.5, .10)))


def tile_big(a, b, o=.90, o2=.96, glow=None):
    """Glow, body, light inside from below, gloss at the top, dark and light lines at the edge."""
    glow = glow or b
    halo = "".join(f'<rect x="{9 - g}" y="{11 - g}" width="{110 + 2 * g}" height="{110 + 2 * g}" rx="{30 + g}" fill="{glow}" fill-opacity="{q}"/>' for g, q in ((6, .06), (4.5, .08), (3, .10), (1.5, .13)))
    return (DEFS + DEFS_BIG).format(a=a, b=b, o=o, o2=o2), (halo
            + '<rect x="9" y="8" width="110" height="110" rx="30" fill="url(#body)"/>'
            + '<rect x="9" y="8" width="110" height="110" rx="30" fill="url(#deep)"/>'
            + "".join(f'<rect x="{9 + i}" y="{8 + i}" width="{110 - 2 * i}" height="{110 - 2 * i}" rx="{30 - i}" fill="none" stroke="#000" stroke-opacity="{q}" stroke-width="2"/>' for i, q in ((2, .10), (3.5, .06), (5, .03))))


GLOSS = ('<path d="M39,11 H89 A27,27 0 0 1 116,38 V46 C92,57 36,57 12,46 V38 A27,27 0 0 1 39,11 Z" fill="url(#sheen)"/>'
         '<rect x="10" y="9" width="108" height="108" rx="29" fill="none" stroke="url(#rim)" stroke-width="2.4"/>'
         '<ellipse cx="38" cy="20" rx="20" ry="6" fill="url(#spot)"/>')


def big(a, b, symbol):
    defs, tile = tile_big(a, b)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128"><defs>{defs}</defs>{tile}{GLOSS}{shade(symbol)}{symbol}</svg>\n'


def small(a, b, symbol, px):
    edge = 128 / px
    k = .74 if px > 16 else .78
    m = 64 * (1 - k)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="{px}" height="{px}"><defs>{DEFS.format(a=a, b=b, o=1, o2=1)}</defs>'
            f'<rect x="{edge / 2:.2f}" y="{edge / 2:.2f}" width="{128 - edge:.2f}" height="{128 - edge:.2f}" rx="30" fill="url(#body)"/>'
            f'<rect x="{edge:.2f}" y="{edge:.2f}" width="{128 - 2 * edge:.2f}" height="{128 - 2 * edge:.2f}" rx="26" fill="none" stroke="url(#rim)" stroke-opacity=".7" stroke-width="{edge:.2f}"/>'
            f'<g transform="translate({m:.2f} {m:.2f}) scale({k})">{symbol}</g></svg>\n')


def main(out):
    out = Path(out)
    for name, (a, b, sym, tiny) in APPS.items():
        for folder, text in (("scalable", big(a, b, sym)), ("22", small(a, b, tiny, 22)), ("16", small(a, b, tiny, 16))):
            (out / folder).mkdir(parents=True, exist_ok=True)
            (out / folder / f"{name}.svg").write_text(text, encoding="utf-8", newline="\n")
    # the clear tile that other makers' logos stand on; future-icon-tiles puts them together on the PC itself
    defs, tile = tile_big("#ffffff", "#cfd9ea", .80, .74, glow="#5b6b8c")
    (out / "tile.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128"><defs>{defs}</defs>{tile}{GLOSS}</svg>\n', encoding="utf-8", newline="\n")
    print("drawn:", len(APPS), "icons in 3 forms")


if __name__ == "__main__":
    main(sys.argv[1])
