# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Writes the two Future Glass colour schemes.  Run: python make_colours.py .../usr/share/color-schemes"""
import sys
from pathlib import Path

LOOKS = {
    "FutureGlassLight": ("Future Glass Light", dict(window="#f4f6fa", window2="#e9ecf2", view="#ffffff", view2="#f5f7fa", button="#fcfdfe",
                         ink="#16191d", soft="#545d69", accent="#f26b3a", select="#bf4516", link="#1565c0", visited="#6d4bd8",
                         bad="#b3261e", warn="#8a5300", good="#1d6f42", tip="#ffffff", head="#eef1f6")),
    "FutureGlassDark": ("Future Glass Dark", dict(window="#161a22", window2="#1d222c", view="#1b2029", view2="#20262f", button="#262d38",
                        ink="#f0f3f8", soft="#aeb7c4", accent="#ff8a5c", select="#b8431a", link="#7cb8ff", visited="#b9a3ff",
                        bad="#ff8a80", warn="#ffc266", good="#7fd8a0", tip="#262d38", head="#1a1f28")),
}


def rgb(h):
    return ",".join(str(int(h[i:i + 2], 16)) for i in (1, 3, 5))


def scheme(name, title, c):
    out = []
    def group(g, bg, alt, ink=None, soft=None, active=None):
        out.append(f"[{g}]")
        for k, v in (("BackgroundAlternate", alt), ("BackgroundNormal", bg), ("DecorationFocus", c["accent"]), ("DecorationHover", c["accent"]),
                     ("ForegroundActive", active or c["accent"] if name.endswith("Dark") else active or c["select"]),
                     ("ForegroundInactive", soft or c["soft"]), ("ForegroundLink", ink and "#ffe0d2" or c["link"]),
                     ("ForegroundNegative", ink and "#ffd9d6" or c["bad"]), ("ForegroundNeutral", ink and "#ffe7c2" or c["warn"]),
                     ("ForegroundNormal", ink or c["ink"]), ("ForegroundPositive", ink and "#d5f5e1" or c["good"]),
                     ("ForegroundVisited", ink and "#e9e0ff" or c["visited"])):
            out.append(f"{k}={rgb(v)}")
        out.append("")
    for effect, contrast, amount in (("Disabled", ".65", "0"), ("Inactive", ".1", "0")):
        out += [f"[ColorEffects:{effect}]", "Color=112,120,132", f"ColorAmount={amount}", "ColorEffect=0", f"ContrastAmount={contrast}",
                f"ContrastEffect={1 if effect == 'Disabled' else 0}", "IntensityAmount=0", f"IntensityEffect={0}"] + (["ChangeSelectionColor=false", "Enable=false"] if effect == "Inactive" else []) + [""]
    group("Colors:Button", c["button"], c["window2"])
    group("Colors:Complementary", "#161a22", "#262d38", None if name.endswith("Dark") else "#f0f3f8", "#aeb7c4", "#ff8a5c")
    group("Colors:Header", c["head"], c["window"])
    group("Colors:Header][Inactive", c["window"], c["head"])
    group("Colors:Selection", c["select"], c["select"], "#ffffff", "#ffe6dc", "#ffffff")
    group("Colors:Tooltip", c["tip"], c["window"])
    group("Colors:View", c["view"], c["view2"])
    group("Colors:Window", c["window"], c["window2"])
    out += ["[General]", f"ColorScheme={name}", f"Name={title}", "shadeSortColumn=true", "", "[KDE]", "contrast=4", "", "[WM]",
            f"activeBackground={rgb(c['head'])}", f"activeBlend={rgb(c['ink'])}", f"activeForeground={rgb(c['ink'])}",
            f"inactiveBackground={rgb(c['window'])}", f"inactiveBlend={rgb(c['soft'])}", f"inactiveForeground={rgb(c['soft'])}", ""]
    return "\n".join(out)


if __name__ == "__main__":
    d = Path(sys.argv[1])
    d.mkdir(parents=True, exist_ok=True)
    for name, (title, c) in LOOKS.items():
        (d / f"{name}.colors").write_text(scheme(name, title, c), newline="\n")
