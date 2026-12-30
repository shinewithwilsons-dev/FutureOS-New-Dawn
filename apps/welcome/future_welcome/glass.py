# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Glass: how see-through the desktop is, and what this PC can manage.

  glass   see-through panels, menus and window frames with blur, and the liquid movement
  lite    "Frosted lite": nearly solid, no blur
  solid   no see-through at all

The user's choice (auto, glass, lite or solid) is kept in look.json with the rest of the look. "auto" takes
glass on a PC with a graphics card and 6 GB of memory or more, steps down to lite when one of the two is
missing and to solid when both are, or when a high-contrast colour scheme is on.
Only the standard library is used, because this also runs before the desktop starts."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

LEVELS = ("glass", "lite", "solid")
CHOICES = {"auto": "Automatic", "glass": "Glass", "lite": "Frosted lite", "solid": "Solid"}
STYLE = {"glass": "future-glass", "lite": "future-glass-lite", "solid": "future-glass-solid"}
ENOUGH_KB = 5_700_000             # a "6 GB" PC reports a little less than 6 GB
SOFTWARE = ("llvmpipe", "softpipe", "swrast", "software rasterizer")
NO_3D_DRIVERS = ("bochs", "bochs-drm", "cirrus", "qxl", "vboxvideo", "simple-framebuffer", "simpledrm", "ast", "mgag200", "hyperv_drm")


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------ what this PC can do
def memory_kb(meminfo: str | None = None) -> int:
    try:
        m = re.search(r"MemTotal:\s+(\d+)", meminfo if meminfo is not None else Path("/proc/meminfo").read_text())
        return int(m.group(1)) if m else 0
    except OSError:
        return 0


def renderer_from(kwin_info: str) -> str:
    """The graphics driver KWin really uses, from its own support text. '' when it can't be told."""
    m = re.search(r"OpenGL renderer string:\s*(.+)", kwin_info)
    if m:
        return m.group(1).strip()
    return "software rasterizer" if "Compositing Type: QPainter" in kwin_info else ""


def has_graphics(renderer: str = "", sys_drm: Path = Path("/sys/class/drm")) -> bool:
    """True when a graphics card draws the desktop. Before the first login only the driver is known."""
    if renderer:
        return not any(s in renderer.lower() for s in SOFTWARE)
    if not any(sys_drm.glob("renderD*")):
        return False
    for card in sys_drm.glob("card[0-9]"):
        try:
            if (card / "device/driver").resolve().name not in NO_3D_DRIVERS:
                return True
        except OSError:
            continue
    return False


def pick(choice: str, graphics: bool, mem_kb: int, high_contrast: bool = False) -> tuple[str, str]:
    """The level to use, and the reason in plain words."""
    if choice in LEVELS:
        return choice, "You chose this."
    small = 0 < mem_kb < ENOUGH_KB
    if high_contrast:
        return "solid", "High contrast is on, so nothing is see-through."
    if not graphics and small:
        return "solid", "This PC has no graphics card in use and less than 6 GB of memory."
    if not graphics:
        return "lite", "This PC has no graphics card in use."
    if small:
        return "lite", "This PC has less than 6 GB of memory."
    return "glass", "This PC has the graphics and memory for it."


# ------------------------------------------------------------------ settings files
def ini_get(text: str, group: str, key: str) -> str:
    here = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            here = s == f"[{group}]"
        elif here and s.split("=", 1)[0].strip() == key and "=" in s:
            return s.split("=", 1)[1].strip()
    return ""


def ini_set(text: str, group: str, key: str, value: str) -> str:
    """Set one key and leave every other line as it is."""
    lines, here, last = text.splitlines(), False, -1
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("["):
            if here:
                break
            here = s == f"[{group}]"
            if here:
                last = i
        elif here:
            if "=" in s and s.split("=", 1)[0].strip() == key:
                lines[i] = f"{key}={value}"
                return "\n".join(lines) + "\n"
            if s:
                last = i
    if last >= 0:
        lines.insert(last + 1, f"{key}={value}")
    else:
        lines += ([""] if lines and lines[-1].strip() else []) + [f"[{group}]", f"{key}={value}"]
    return "\n".join(lines) + "\n"


def _read(name: str, defaults: bool = False) -> str:
    for p in ([config_home() / "kdedefaults" / name] if defaults else [config_home() / name]):
        try:
            return p.read_text()
        except OSError:
            pass
    return ""


def current(name: str, group: str, key: str) -> str:
    """The value in force: the user's own, else the look's, else the system's."""
    try:
        system = (Path("/etc/xdg") / name).read_text()
    except OSError:
        system = ""
    return ini_get(_read(name), group, key) or ini_get(_read(name, True), group, key) or ini_get(system, group, key)


def _write(name: str, values: list[tuple[str, str, str]]) -> bool:
    p = config_home() / name
    old = _read(name)
    new = old
    for group, key, value in values:
        new = ini_set(new, group, key, value)
    if new == old:
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".future-new")
    tmp.write_text(new)
    if p.exists():
        tmp.chmod(p.stat().st_mode & 0o777)
    os.replace(tmp, p)
    return True


def frame_theme(level: str, dark: bool) -> str:
    return f"__aurorae__svg__FutureGlass{'' if level == 'glass' else 'Solid'}{'Dark' if dark else 'Light'}"


def settings_for(level: str, dark: bool) -> dict[str, list[tuple[str, str, str]]]:
    on = "true" if level == "glass" else "false"
    return {
        "plasmarc": [("Theme", "name", STYLE[level])],
        "kwinrc": [("Plugins", "blurEnabled", on), ("Plugins", "contrastEnabled", on),
                   ("org.kde.kdecoration2", "library", "org.kde.kwin.aurorae"),
                   ("org.kde.kdecoration2", "theme", frame_theme(level, dark))],
        "breezerc": [("Style", "MenuOpacity", "80" if level == "glass" else "100")],
    }


def is_ours(name: str, group: str, key: str) -> bool:
    """False when the user picked another panel style or window frame: that stays as it is."""
    v = current(name, group, key)
    return not v or v.startswith("future-glass") or "FutureGlass" in v


# ------------------------------------------------------------------ doing it
def _run(cmd: list[str], timeout: int = 15) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def state() -> dict:
    return _json(config_home() / "future-os/glass.json")


def level() -> str:
    """The level in use now; the Future apps draw their own frosted parts by it."""
    v = state().get("level")
    return v if v in LEVELS else "lite"


def choice() -> str:
    v = _json(config_home() / "future-os/look.json").get("glass")
    return v if v in CHOICES else "auto"


def apply(live: bool, force: bool = False, run=_run) -> tuple[str, str]:
    """Work out the level and set it. live: the desktop is running, so tell it at once.
    force: the user just asked, so replace a style from elsewhere too."""
    look, old = _json(config_home() / "future-os/look.json"), state()
    renderer = old.get("renderer", "")
    if live:
        renderer = renderer_from(run(["qdbus6", "org.kde.KWin", "/KWin", "org.kde.KWin.supportInformation"])) or renderer
    contrast = "contrast" in current("kdeglobals", "General", "ColorScheme").lower()
    new, why = pick(choice(), has_graphics(renderer), memory_kb(), contrast)
    plan = settings_for(new, look.get("mode") == "dark")
    if not force and not is_ours("plasmarc", "Theme", "name"):
        plan["plasmarc"] = []
    if not force and not is_ours("kwinrc", "org.kde.kdecoration2", "theme"):
        plan["kwinrc"] = plan["kwinrc"][:2]
    style_changes = bool(plan["plasmarc"]) and current("plasmarc", "Theme", "name") != STYLE[new]
    if live and style_changes:
        run(["plasma-apply-desktoptheme", STYLE[new]])
    changed = [_write(name, values) for name, values in plan.items() if values]
    p = config_home() / "future-os/glass.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"level": new, "why": why, "renderer": renderer}, indent=1))
    if live and (any(changed) or force):
        run(["qdbus6", "org.kde.KWin", "/KWin", "org.kde.KWin.reconfigure"])
        for name in ("blur", "contrast"):
            run(["qdbus6", "org.kde.KWin", "/Effects", f"org.kde.kwin.Effects.{'loadEffect' if new == 'glass' else 'unloadEffect'}", name])
    return new, why


# ------------------------------------------------------------------ names under the icons on the bar
def names_shown() -> bool:
    return _json(config_home() / "future-os/look.json").get("bar_names", True) is not False


def names_script(on: bool) -> str:
    """What Plasma is asked to do: our bar gets the choice; a bar from before 0.7.0 gets our app bar in the same
    place, with the same pinned apps. Says "swapped" when a bar was rebuilt."""
    return """var on = %s, swapped = false;
for (const p of panels()) {
  let ours = p.widgets("org.futureos.apps");
  if (!ours.length && on) for (const old of p.widgets("org.kde.plasma.icontasks")) {
    old.currentConfigGroup = ["General"];
    const pinned = old.readConfig("launchers", ""), id = old.id;
    p.currentConfigGroup = ["General"];
    const order = String(p.readConfig("AppletOrder", ""));
    const w = p.addWidget("org.futureos.apps");
    w.currentConfigGroup = ["General"];
    if (pinned) w.writeConfig("launchers", pinned);
    old.remove();
    p.currentConfigGroup = ["General"];
    p.writeConfig("AppletOrder", order.split(";").filter(x => x != w.id).map(x => x == id ? w.id : x).join(";"));
    for (const menu of p.widgets("org.kde.plasma.kickoff")) {
      menu.currentConfigGroup = ["General"];
      menu.writeConfig("applicationsDisplay", 0);
    }
    swapped = true;
  }
  ours = p.widgets("org.futureos.apps");
  for (const w of ours) {
    w.currentConfigGroup = ["General"];
    w.writeConfig("showNames", on);
    w.reloadConfig();
  }
  if (ours.length) p.height = 2 * Math.ceil(gridUnit * (on ? 3.3 : 2.9) / 2);
}
print(swapped ? "swapped" : "done");""" % ("true" if on else "false")


def set_names(on: bool, run=_run) -> bool:
    p = config_home() / "future-os/look.json"
    d = _json(p)
    d["bar_names"] = on
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=1))
    said = run(["qdbus6", "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell.evaluateScript", names_script(on)])
    if "swapped" in said:                    # the order of the bar is only read when Plasma starts
        run(["systemctl", "--user", "restart", "plasma-plasmashell.service"], 30)
    return "swapped" in said or "done" in said


def main(argv: list[str]) -> int:
    what = argv[0] if argv else "status"
    if what == "before":            # from the login scripts, before the desktop starts
        apply(False)
    elif what == "login":           # once the desktop runs and KWin can say what draws it
        apply(True)
    elif what == "set" and len(argv) > 1 and argv[1] in CHOICES:
        p = config_home() / "future-os/look.json"
        d = _json(p)
        d["glass"] = argv[1]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=1))
        new, why = apply(True, force=True)
        print(f"{CHOICES[new]}: {why}")
    elif what == "names" and len(argv) > 1 and argv[1] in ("on", "off"):
        return 0 if set_names(argv[1] == "on") else 1
    elif what == "status":
        s = state()
        print(f"Choice: {CHOICES[choice()]}\nIn use: {CHOICES[level()]}\nWhy: {s.get('why', 'not worked out yet')}\nDrawn by: {s.get('renderer') or 'not known yet'}")
    else:
        print("future-glass [status | set auto|glass|lite|solid | names on|off]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
