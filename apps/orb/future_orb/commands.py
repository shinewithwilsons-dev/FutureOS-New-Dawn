# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Simple things Ultron does at once, without the AI: volume, opening apps, the time, locking the screen."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

_NAME = re.compile(r"^(?:(?:hey|hi|ok|okay)[,\s]+)?ultron\b[,.!\s]*", re.I)
_FILLER = re.compile(r"^(?:um+|uh+|er+|well|so|actually|right|okay|ok|and)[,\s]+", re.I)
_POLITE = re.compile(r"^(?:please|can you|could you|would you|will you)[,\s]+", re.I)
_THANKS = re.compile(r"[,\s]+(?:please|for me|thanks|thank you|now)$", re.I)
_BYE = re.compile(r"^(?:(?:ok|okay|no|alright)[,\s]+)*(?:goodbye|good bye|bye|bye bye|stop listening|stop talking|"
                  r"that's all|that is all|that'll be all|nothing else|go to sleep|"
                  r"no thanks|no thank you|never mind|nevermind)(?:[,\s]+(?:thanks|thank you|ultron|for now))*$", re.I)
_ONES = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                 "sixteen seventeen eighteen nineteen".split(), range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
_VOL = r"(?:the\s+)?(?:volume|sound)"
# What people call things -> the names of apps to look for, best first
ALIASES = {
    "browser": ["Future Browser"], "web browser": ["Future Browser"], "internet": ["Future Browser"],
    "files": ["Dolphin"], "file manager": ["Dolphin"], "my files": ["Dolphin"],
    "terminal": ["Konsole"], "settings": ["Control Centre", "System Settings"],
    "control center": ["Control Centre"], "calculator": ["Future Calculator", "KCalc"], "music": ["Future Music"],
    "word processor": ["Future Write"], "spreadsheet": ["Future Sheets"], "antivirus": ["Future Shield"],
    "email": ["Future Mail"], "photo editor": ["Future Photo"], "video editor": ["Future Cut"],
}


def tidy(text: str) -> str:
    """The request without "Ultron", "um", "please" and the full stop speech-to-text adds."""
    t = " ".join(text.replace("\u2019", "'").split()).strip(" .!?,")
    t = _NAME.sub("", _FILLER.sub("", t))
    t = _POLITE.sub("", _POLITE.sub("", t))
    return _THANKS.sub("", t).strip(" .!?,")


def goodbye(text: str) -> bool:
    return bool(_BYE.match(_NAME.sub("", " ".join(text.replace("\u2019", "'").split())).strip(" .!?,")))


def number(text: str) -> int | None:
    t = text.lower().replace("%", "").replace("percent", "").replace("per cent", "").replace("-", " ").strip()
    if t.isdigit():
        return int(t)
    if t in ("full", "max", "maximum", "a hundred", "one hundred", "hundred"):
        return 100
    if t in ("half", "halfway"):
        return 50
    w = t.split()
    if len(w) == 1:
        return _ONES.get(w[0], _TENS.get(w[0]))
    if len(w) == 2 and w[0] in _TENS and 0 < _ONES.get(w[1], 0) < 10:
        return _TENS[w[0]] + _ONES[w[1]]
    return None


def parse(text: str) -> tuple[str, object] | None:
    t = tidy(text).lower()
    m = re.match(rf"^(?:set|turn|put|change)\s+(?:(?:up|down)\s+)?{_VOL}\s*(?:up|down)?\s+(?:to|at)\s+(.+)$", t) or \
        re.match(r"^volume\s+(?:to\s+)?(.+)$", t)
    if m and (n := number(m.group(1))) is not None:
        return "volume", max(0, min(100, n))
    if re.match(rf"^(?:turn\s+(?:it|{_VOL})\s+up|turn\s+up\s+{_VOL}|(?:raise|increase)\s+{_VOL}|(?:volume\s+up|louder))"
                r"(?:\s+a\s+(?:bit|little))?$", t):
        return "step", 10
    if re.match(rf"^(?:turn\s+(?:it|{_VOL})\s+down|turn\s+down\s+{_VOL}|(?:lower|reduce|decrease)\s+{_VOL}|"
                r"(?:volume\s+down|quieter))(?:\s+a\s+(?:bit|little))?$", t):
        return "step", -10
    if re.match(rf"^(?:mute|silence)(?:\s+(?:it|{_VOL}))?$", t):
        return "mute", True
    if re.match(rf"^unmute(?:\s+(?:it|{_VOL}))?$", t):
        return "mute", False
    if re.match(r"^(?:what(?:'s| is)\s+the\s+time|what\s+time\s+is\s+it|tell\s+me\s+the\s+time)$", t):
        return "time", None
    if re.match(r"^(?:what(?:'s| is)\s+(?:the\s+date|today's\s+date|the\s+date\s+today)|what\s+(?:day|date)\s+is\s+it"
                r"(?:\s+today)?)$", t):
        return "date", None
    if re.match(r"^lock\s+(?:the\s+|my\s+)?(?:screen|pc|computer)$", t):
        return "lock", None
    m = re.match(r"^(?:open|launch|start|show me)(?:\s+up)?\s+(?:the\s+|my\s+|a\s+)?(.+?)(?:\s+(?:app|application|program))?$", t)
    if m and (app := find_app(m.group(1))):
        return "open", app
    return None


_SCREENS = [
    ("scan", r"(?:(?:run|start|do)\s+)?(?:a\s+)?(?:quick\s+)?(?:virus\s+)?scan(?:\s+(?:my|the|this)\s+(?:pc|computer|system))?"
             r"(?:\s+for\s+(?:viruses|malware))?|check\s+(?:my|the|this)\s+(?:pc|computer)\s+for\s+(?:viruses|malware)"),
    ("security", r"(?:the\s+)?(?:antivirus|anti-virus|security|virus|protection)(?:\s+(?:screen|status|information|info))?"),
    ("system", r"(?:the\s+|my\s+)?(?:computer\s+)?system(?:\s+(?:screen|status|information|info))?"),
    ("tasks", r"(?:the\s+|my\s+|your\s+)?(?:ai\s+)?tasks(?:\s+screen)?|what\s+are\s+you\s+(?:doing|working\s+on)"),
    ("home", r"(?:the\s+)?(?:command|main|home)\s+(?:screen|centre|center)"),
]
SCREEN_SAYS = {"scan": "Starting a quick virus scan.", "security": "Here is your antivirus.",
               "system": "Here is your system.", "tasks": "Here is what I'm working on.", "home": "Command screen open."}


def screen(text: str) -> str | None:
    """Which part of the command screen is being asked for ("show the antivirus", "scan my PC"), if any."""
    t = tidy(text).lower()
    asked = re.sub(r"^(?:show(?:\s+me)?|open|go\s+to|bring\s+up)\s+", "", t)
    for name, rx in _SCREENS:
        whole = name == "scan" or t.startswith("what")      # these make sense without "show me"
        if re.fullmatch(rx, t if whole else asked) and (whole or asked != t):
            return name
    return None


def _dirs() -> list[Path]:
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return [Path(d) / "applications" for d in
            [home] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]


def _entry(path: Path) -> dict[str, str]:
    """The [Desktop Entry] part of a .desktop file."""
    out: dict[str, str] = {}
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return out
    inside = False
    for line in lines:
        if line.startswith("["):
            inside = line.strip() == "[Desktop Entry]"
        elif inside and "=" in line:
            k, _, v = line.partition("=")
            out.setdefault(k.strip(), v.strip())
    return out


def apps() -> dict[str, dict[str, str]]:
    """Installed apps by lower-case name. The user's own entries win, as they do in the menu."""
    found: dict[str, dict[str, str]] = {}
    seen: set[str] = set()
    for d in _dirs():
        for f in sorted(d.glob("*.desktop")) if d.is_dir() else []:
            if f.name in seen:
                continue
            seen.add(f.name)
            e = _entry(f)
            if e.get("Type") == "Application" and e.get("Exec") and e.get("Name") and \
                    "true" not in (e.get("NoDisplay", "").lower(), e.get("Hidden", "").lower()):
                found.setdefault(e["Name"].lower(), e)
    return found


def find_app(spoken: str) -> dict[str, str] | None:
    """The app with exactly this name (with or without "Future"), or None: never a guess."""
    have, name = apps(), spoken.lower().strip()
    for want in [name, f"future {name}"] + [a.lower() for a in ALIASES.get(name, [])]:
        if want in have:
            return have[want]
    squashed = name.replace(" ", "")                        # "k calc", "libre office"
    return next((e for n, e in have.items() if n.replace(" ", "") == squashed), None)


def app_command(entry: dict[str, str]) -> list[str]:
    cmd = [a.replace("%%", "%") for a in shlex.split(entry["Exec"]) if not re.fullmatch(r"%[a-zA-Z]", a)]
    return (["konsole", "-e"] + cmd) if entry.get("Terminal", "").lower() == "true" else cmd


def _run(*cmd: str) -> bool:
    if not shutil.which(cmd[0]):
        return False
    try:
        return subprocess.run(cmd, capture_output=True, timeout=5, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _day(t: time.struct_time) -> str:
    n = t.tm_mday
    end = "th" if 10 < n < 14 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return time.strftime(f"%A the {n}{end} of %B %Y", t)


def handle(text: str) -> str | None:
    """Do it and say so, or None to let the AI answer."""
    got = parse(text)
    if got is None:
        return None
    what, arg = got
    sink = "@DEFAULT_AUDIO_SINK@"
    if what == "volume":
        ok = _run("wpctl", "set-volume", sink, f"{arg}%") and _run("wpctl", "set-mute", sink, "0")
        return f"Volume set to {arg} percent." if ok else "I couldn't change the volume."
    if what == "step":
        ok = _run("wpctl", "set-volume", "-l", "1.0", sink, f"{abs(arg)}%{'+' if arg > 0 else '-'}")
        return ("Turned up." if arg > 0 else "Turned down.") if ok else "I couldn't change the volume."
    if what == "mute":
        ok = _run("wpctl", "set-mute", sink, "1" if arg else "0")
        return ("Muted. You won't hear me until you unmute." if arg else "Sound is back on.") if ok \
            else "I couldn't change the sound."
    if what == "time":
        return time.strftime("It's %H:%M.")
    if what == "date":
        return f"It's {_day(time.localtime())}."
    if what == "lock":
        return "Locking the screen." if _run("loginctl", "lock-session") else "I couldn't lock the screen."
    try:
        subprocess.Popen(app_command(arg), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, cwd=Path.home())
    except (OSError, ValueError):
        return f"I couldn't open {arg['Name']}."
    return f"Opening {arg['Name']}."
