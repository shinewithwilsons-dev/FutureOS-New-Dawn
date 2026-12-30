# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Works out the weakest glass tint that keeps text readable (WCAG AA, 4.5 to 1) over any wallpaper.
The worst case is a plain black or plain white picture behind the glass: blur can't help there."""
import sys

LIGHT = {"bg": (244, 246, 250), "ink": (22, 25, 29)}
DARK = {"bg": (22, 26, 34), "ink": (240, 243, 248)}
SECOND = .75       # Plasma draws secondary text at 75 % strength


def lum(c):
    f = [x / 255 / 12.92 if x / 255 <= .04045 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]


def ratio(a, b):
    a, b = sorted((lum(a), lum(b)), reverse=True)
    return (a + .05) / (b + .05)


def over(top, under, amount):
    return tuple(t * amount + u * (1 - amount) for t, u in zip(top, under))


def worst(s, tint, strength=1.0):
    out = 99
    for v in range(0, 256, 5):
        glass = over(s["bg"], (v, v, v), tint)
        out = min(out, ratio(over(s["ink"], glass, strength), glass))
    return out


if __name__ == "__main__":
    tint = float(sys.argv[1]) if len(sys.argv) > 1 else .74
    for name, s in (("light", LIGHT), ("dark", DARK)):
        need = [next(t / 100 for t in range(0, 101) if worst(s, t / 100, k) >= 4.5) for k in (1, SECOND)]
        print(f"{name}: text {worst(s, tint):.1f}:1, second text {worst(s, tint, SECOND):.1f}:1 at tint {tint}; weakest allowed {need[0]} / {need[1]}")
    sys.exit(min(worst(LIGHT, tint, SECOND), worst(DARK, tint, SECOND)) < 4.5)
