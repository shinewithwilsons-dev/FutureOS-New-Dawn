# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Security checks. Each returns a Status with a plain-language message."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from future_lang import tr

GOOD, WARN, BAD, UNKNOWN = "good", "warning", "problem", "unknown"


@dataclass
class Status:
    name: str
    level: str
    message: str
    fix: str = ""            # what the user can do, in plain words
    fix_command: list[str] = field(default_factory=list)  # run with pkexec


Runner = Callable[[list[str]], tuple[int, str]]


def run(cmd: list[str], timeout: float | None = 20) -> tuple[int, str]:
    if not shutil.which(cmd[0]):
        return 127, ""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def _starting(run: Runner, unit: str) -> bool:
    """True while systemd is still starting the unit (or about to restart it)."""
    _rc, out = run(["systemctl", "is-active", unit])
    return out.strip() in ("activating", "reloading")


def antivirus(run: Runner = run, db_dir: Path = Path("/var/lib/clamav"), now=None) -> Status:
    dbs = [p for p in db_dir.glob("*.c[lv]d")] if db_dir.exists() else []
    rc, _ = run(["systemctl", "is-active", "clamav-daemon"])
    if rc == 127:
        return Status("Antivirus", UNKNOWN, tr("Could not check the antivirus service."))
    if not dbs:
        frc, _ = run(["systemctl", "is-active", "clamav-freshclam"])
        if frc == 0:
            return Status("Antivirus", WARN, tr("Downloading virus definitions for the first time. "
                          "The scanner starts when they arrive."))
        return Status("Antivirus", BAD, tr("Virus definitions are missing."),
                      tr("Update now"), ["systemctl", "restart", "clamav-freshclam"])
    if rc != 0 and _starting(run, "clamav-daemon"):
        return Status("Antivirus", WARN, tr("Starting up: loading virus definitions (about a minute)."))
    if rc != 0:
        return Status("Antivirus", BAD, tr("The antivirus scanner is not running."),
                      tr("Turn it on"), ["systemctl", "enable", "--now", "clamav-daemon"])
    age_h = ((now or time.time()) - max(p.stat().st_mtime for p in dbs)) / 3600
    if age_h > 72:
        return Status("Antivirus", WARN, tr("Virus definitions are {age_h_24:.0f} days old.", age_h_24=age_h / 24),
                      tr("Update now"), ["systemctl", "restart", "clamav-freshclam"])
    return Status("Antivirus", GOOD, tr("Running, virus definitions up to date."))


# Written by future-shield-watch: what clamonacc really watches. "The service is active" is not enough: clamonacc goes on
# running when it has given up on a folder.
WATCH_STATUS = Path("/run/future-shield/realtime.json")
REALTIME = "Real-time protection"
RESTART = ["systemctl", "restart", "clamonacc"]


def _place(path: str) -> str:
    if path == "/home":
        return "your home folder"
    if path == "/media":
        return "USB drives"
    return Path(path).name if path.startswith("/media/") else path


def realtime(run: Runner = run, db_dir: Path = Path("/var/lib/clamav"), status: Path | None = None) -> Status:
    rc, _ = run(["systemctl", "is-active", "clamonacc"])
    if rc != 0:
        if db_dir.exists() and not any(db_dir.glob("*.c[lv]d")):
            return Status(REALTIME, WARN, tr("Off for now. It starts by itself once virus definitions arrive."))
        if _starting(run, "clamonacc") or _starting(run, "clamav-daemon"):
            return Status(REALTIME, WARN, tr("Starting up: it turns on as soon as the scanner is ready."))
        return Status(REALTIME, BAD, tr("Off. Files are not scanned when you open or download them."),
                      tr("Turn it on"), ["systemctl", "enable", "--now", "clamonacc"])
    try:
        d = json.loads((status or WATCH_STATUS).read_text(encoding="utf-8"))
        watching = [str(p) for p in d["watching"]]
        missing = [(str(m["path"]), str(m["why"])) for m in d["not_watching"]]
        ready, alive = d["ready"] is True, Path(f"/proc/{int(d['pid'])}").exists()
    except (OSError, ValueError, KeyError, TypeError):
        return Status(REALTIME, WARN, tr("Can't tell whether files are being checked as you open them."), tr("Start it again"), RESTART)
    if not alive:
        return Status(REALTIME, BAD, tr("Off. The part that watches your files has stopped."), tr("Start it again"), RESTART)
    if missing:
        names = ", ".join(_place(p) for p, _ in missing[:3]) + (f" and {len(missing) - 3} more" if len(missing) > 3 else "")
        why = "; ".join(dict.fromkeys(w for _, w in missing[:3]))
        if "/home" in (p for p, _ in missing) or not watching:
            return Status(REALTIME, BAD, tr("Off for {names}: {why}.", names=names, why=why), tr("Start it again"), RESTART)
        return Status(REALTIME, WARN, tr("Partly on. Not watching {names}: {why}. Scan it before you use what is on it.", names=names, why=why))
    if not ready or not watching:
        return Status(REALTIME, WARN, tr("Starting up: it turns on as soon as the scanner is ready."))
    return Status(REALTIME, GOOD, tr("On. Files in your home folder and on USB drives are checked as you open them."))


def firewall(run: Runner = run, conf: Path = Path("/etc/ufw/ufw.conf")) -> Status:
    # "ufw status" needs root, so read the setting and the service state instead.
    try:
        enabled = "ENABLED=yes" in conf.read_text().replace(" ", "")
    except OSError:
        return Status("Firewall", UNKNOWN, tr("Could not check the firewall."))
    rc, _ = run(["systemctl", "is-active", "ufw"])
    if enabled and rc == 0:
        return Status("Firewall", GOOD, tr("On. Incoming connections are blocked."))
    return Status("Firewall", BAD, tr("The firewall is off."), tr("Turn it on"), ["ufw", "--force", "enable"])


def app_protection(enabled_file: Path = Path("/sys/module/apparmor/parameters/enabled")) -> Status:
    try:
        on = enabled_file.read_text().strip() == "Y"
    except OSError:
        return Status("App protection", UNKNOWN, tr("Could not check AppArmor."))
    if on:
        return Status("App protection", GOOD, tr("AppArmor is limiting what system services can do."))
    return Status("App protection", BAD, tr("AppArmor is turned off."),
                  tr("Turn it on"), ["systemctl", "enable", "--now", "apparmor"])


def disk_encryption(run: Runner = run) -> Status:
    rc, out = run(["lsblk", "-rno", "TYPE,MOUNTPOINT"])
    if rc != 0:
        return Status("Disk encryption", UNKNOWN, tr("Could not check disk encryption."))
    rows = [line.split(" ", 1) for line in out.splitlines()]
    if any(r[0] == "crypt" for r in rows):
        return Status("Disk encryption", GOOD, tr("Your disk is encrypted."))
    return Status("Disk encryption", WARN, tr("Your disk is not encrypted. A stolen laptop could be read."),
                  tr("Encryption is chosen when FutureOS New Dawn is installed"))


def updates(run: Runner = run) -> Status:
    rc, out = run(["apt", "list", "--upgradable"])
    if rc == 127 or rc != 0:
        return Status("Updates", UNKNOWN, tr("Could not check for updates."))
    n = sum(1 for line in out.splitlines() if "upgradable from" in line)
    sec = sum(1 for line in out.splitlines() if "-security" in line)
    if sec:
        return Status("Updates", BAD, tr("{sec} security update(s) waiting.", sec=sec),
                      tr("Install updates"), ["unattended-upgrade"])
    if n:
        return Status("Updates", WARN, tr("{n} update(s) available.", n=n), tr("Install updates"),
                      ["apt-get", "-y", "upgrade"])
    return Status("Updates", GOOD, tr("FutureOS New Dawn is up to date."))


def secure_boot(run: Runner = run) -> Status:
    rc, out = run(["mokutil", "--sb-state"])
    if rc == 127:
        return Status("Secure Boot", UNKNOWN, tr("Could not check Secure Boot."))
    if "SecureBoot enabled" in out:
        return Status("Secure Boot", GOOD, tr("On. Only trusted software can start your PC."))
    return Status("Secure Boot", WARN, tr("Secure Boot is off."), tr("Turn it on in your PC's firmware settings"))


ALL = [antivirus, realtime, firewall, app_protection, disk_encryption, updates, secure_boot]


def run_all() -> list[Status]:
    return [check() for check in ALL]


def overall(statuses: list[Status]) -> str:
    levels = {s.level for s in statuses}
    if BAD in levels:
        return BAD
    if WARN in levels or UNKNOWN in levels:
        return WARN
    return GOOD


def _run_scan(cmd: list[str]) -> tuple[int, str]:
    return run(cmd, timeout=None)         # a scan takes as long as it takes


def quick_scan(folder: Path, run: Runner = _run_scan) -> tuple[int, list[str]]:
    """Scan a folder. Returns (files with threats, lines describing them).

    Raises RuntimeError when nothing was found but some files could not be checked, so that a scan that
    failed is never taken for "no threats".
    """
    # --fdpass: the scanner runs as its own user and can't read private folders such as /home/you itself.
    if shutil.which("clamdscan"):
        cmd = ["clamdscan", "--fdpass", "--multiscan"]
    else:
        cmd = ["clamscan", "--recursive", "--alert-exceeds-max=yes"]
    rc, out = run(cmd + ["--infected", "--no-summary", str(folder)])
    if rc == 127:
        raise RuntimeError(tr("The virus scanner is not installed."))
    from .scanner import LIMIT_NAME, blocked_by_realtime, collect_files, parse_line
    too_big: list[str] = []
    partly: list[str] = []
    collect_files([folder], too_big=too_big, skip_dirs=(), partly=partly)
    lines = [line for line in out.splitlines() if line.endswith("FOUND")]
    found = [line for line in lines if LIMIT_NAME not in line]
    partly += [parse_line(line)[0] for line in lines if LIMIT_NAME in line]
    unread = [r[0] for r in map(parse_line, out.splitlines()) if r and r[1] == "ERROR"]
    blocked = [p for p in unread if blocked_by_realtime(p)]
    found += [tr("{x}: blocked by real-time protection", x=p) for p in blocked]
    if not found and (rc not in (0, 1) or (rc == 1 and not lines)):
        raise RuntimeError(tr("Couldn't check these files for viruses."))
    if not found and too_big:
        raise RuntimeError(tr("Too big to check for viruses: ") + ", ".join(sorted(set(too_big))))
    if not found and partly:
        raise RuntimeError(tr("Too big to fully check for viruses: ") + ", ".join(sorted(set(partly))))
    return len(found), found
