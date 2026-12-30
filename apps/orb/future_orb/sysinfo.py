# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""What the command screen shows about this PC, read from /proc and /sys. No root, no network, no extra packages."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from future_lang import tr

# Only file systems on this PC's own disks: asking a network drive that has gone away would hang the screen
LOCAL_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "iso9660",
            "udf", "overlay"}
HISTORY = 60


def run(*cmd: str, timeout: float = 6) -> str:
    """A command's output, or "" if it isn't there or fails."""
    if not shutil.which(cmd[0]):
        return ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C.UTF-8"})
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read(path: str | Path) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if unit in ("B", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


@dataclass
class Drive:
    name: str
    mount: str
    total: int
    free: int
    removable: bool = False

    @property
    def used(self) -> int:
        return max(0, self.total - self.free)

    @property
    def percent(self) -> int:
        return round(100 * self.used / self.total) if self.total else 0


@dataclass
class Process:
    pid: int
    name: str
    cpu: float          # percent of the whole PC
    memory: int         # bytes
    mine: bool
    start: int          # with pid, makes sure "End" ends the one that was shown


@dataclass
class Stats:
    cpu: float = 0.0
    cores: list[float] = field(default_factory=list)
    ram_total: int = 0
    ram_free: int = 0
    swap_total: int = 0
    swap_free: int = 0
    down: float = 0.0   # bytes a second
    up: float = 0.0
    received: int = 0   # since the PC started
    sent: int = 0

    @property
    def ram(self) -> float:
        return 100 * (1 - self.ram_free / self.ram_total) if self.ram_total else 0.0

    @property
    def swap(self) -> float:
        return 100 * (1 - self.swap_free / self.swap_total) if self.swap_total else 0.0


class Sampler:
    """Turns the ever-growing counters in /proc into "right now" figures. Call sample() about once a second."""

    def __init__(self, proc: str = "/proc") -> None:
        self.proc = Path(proc)
        self._cpu: list[tuple[int, int]] = []
        self._net: tuple[float, int, int] | None = None
        self._procs: dict[tuple[int, int], int] = {}
        self._procs_at = 0
        self.now = Stats()
        self.cpu_history: deque[float] = deque([0.0] * HISTORY, HISTORY)
        self.down_history: deque[float] = deque([0.0] * HISTORY, HISTORY)
        self.up_history: deque[float] = deque([0.0] * HISTORY, HISTORY)

    def sample(self, clock: float | None = None) -> Stats:
        s = Stats()
        rows = []
        for line in read(self.proc / "stat").splitlines():
            if line.startswith("cpu"):
                n = [int(x) for x in line.split()[1:9]]
                rows.append((sum(n), n[3] + n[4]))
        use = [100 * max(0.0, 1 - (i - oi) / (t - ot)) if t > ot else 0.0
               for (t, i), (ot, oi) in zip(rows, self._cpu)] or [0.0] * len(rows)
        self._cpu = rows
        s.cpu, s.cores = (use[0], use[1:]) if use else (0.0, [])
        mem = {k: int(v.split()[0]) * 1024 for k, _, v in
               (ln.partition(":") for ln in read(self.proc / "meminfo").splitlines()) if v.split()}
        s.ram_total, s.ram_free = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
        s.swap_total, s.swap_free = mem.get("SwapTotal", 0), mem.get("SwapFree", 0)
        for line in read(self.proc / "net/dev").splitlines()[2:]:
            name, _, rest = line.partition(":")
            n = rest.split()
            if len(n) > 8 and not re.match(r"lo$|veth|docker|br-|virbr", name.strip()):
                s.received += int(n[0])
                s.sent += int(n[8])
        t = time.monotonic() if clock is None else clock
        if self._net and t > self._net[0]:
            s.down = max(0.0, (s.received - self._net[1]) / (t - self._net[0]))
            s.up = max(0.0, (s.sent - self._net[2]) / (t - self._net[0]))
        self._net = (t, s.received, s.sent)
        self.now = s
        self.cpu_history.append(s.cpu)
        self.down_history.append(s.down)
        self.up_history.append(s.up)
        return s

    def processes(self, top: int = 12) -> list[Process]:
        """The busiest processes since the last call, then the biggest in memory."""
        total = self._cpu[0][0] if self._cpu else 0
        span, self._procs_at = total - self._procs_at, total
        page, seen, out, uid = os.sysconf("SC_PAGE_SIZE"), {}, [], os.getuid()
        for d in self.proc.iterdir():
            if not d.name.isdigit():
                continue
            stat = read(d / "stat")
            if ")" not in stat:
                continue
            name = stat[stat.index("(") + 1:stat.rindex(")")]
            f = stat[stat.rindex(")") + 2:].split()
            used, start, rss = int(f[11]) + int(f[12]), int(f[19]), int(f[21]) * page
            if not rss:
                continue                                    # part of the kernel
            key = (int(d.name), start)
            seen[key] = used
            cpu = 100 * (used - self._procs[key]) / span if key in self._procs and span > 0 else 0.0
            try:
                mine = d.stat().st_uid == uid
            except OSError:
                continue
            out.append(Process(key[0], name, max(0.0, min(100.0, cpu)), rss, mine, start))
        self._procs = seen
        out.sort(key=lambda p: (round(p.cpu), p.memory), reverse=True)
        return out[:top]


def end_process(p: Process, proc: str = "/proc") -> bool:
    """Ask one of the user's own programs to close, if it is still the same one."""
    stat = read(Path(proc) / str(p.pid) / "stat")
    if not p.mine or ")" not in stat or int(stat[stat.rindex(")") + 2:].split()[19]) != p.start:
        return False
    try:
        os.kill(p.pid, 15)
        return True
    except OSError:
        return False


def _removable(device: str) -> bool:
    name = os.path.basename(os.path.realpath(device))
    try:
        node = Path("/sys/class/block", name).resolve()
    except OSError:
        return False
    return any(read(p / "removable").strip() == "1" for p in (node, node.parent)) or "/usb" in str(node)


def drives(mounts: str = "/proc/mounts") -> list[Drive]:
    """Drives in use, the system one first. One entry per disk partition, however often it is mounted."""
    found: dict[str, Drive] = {}
    rows = [ln.split() for ln in read(mounts).splitlines() if len(ln.split()) > 2]
    rows.sort(key=lambda r: (r[1] != "/", r[1].startswith("/boot"), len(r[1])))
    for dev, mount, fs in (r[:3] for r in rows):
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), mount)
        if fs not in LOCAL_FS or dev in found or mount.startswith(("/boot", "/snap", "/var/lib/docker", "/run/live")) \
                or dev.startswith("/dev/loop") or not (dev.startswith("/dev/") or mount == "/"):
            continue
        try:
            v = os.statvfs(mount)
        except OSError:
            continue
        if v.f_blocks:
            found[dev] = Drive("System" if mount == "/" else os.path.basename(mount) or mount, mount,
                               v.f_blocks * v.f_frsize, v.f_bavail * v.f_frsize, _removable(dev))
    return list(found.values())


@dataclass
class Network:
    connected: bool = False
    name: str = ""
    wifi: bool = False
    signal: int = 0
    address: str = ""


def network() -> Network:
    n = Network()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))         # a documentation address; UDP connect sends nothing
            n.address = s.getsockname()[0]
            n.connected = True
    except OSError:
        pass
    for line in run("nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device").splitlines():
        kind, state, name = (line.split(":", 2) + ["", ""])[:3]
        if state == "connected" and kind in ("wifi", "ethernet"):
            n.connected, n.name, n.wifi = True, name.replace("\\:", ":"), kind == "wifi"
            break
    if n.wifi:
        for line in run("nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list", "--rescan", "no").splitlines():
            if line.startswith("*") and line[2:].isdigit():
                n.signal = int(line[2:])
    return n


def volume() -> tuple[int, bool] | None:
    m = re.search(r"([\d.]+)(\s+\[MUTED\])?", run("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"))
    return (round(float(m.group(1)) * 100), bool(m.group(2))) if m else None


def trash_count(home: Path | None = None) -> int:
    base = Path(os.environ.get("XDG_DATA_HOME") or (home or Path.home()) / ".local/share")
    try:
        return sum(1 for _ in (base / "Trash/files").iterdir())
    except OSError:
        return 0


def temperature() -> int | None:
    """The hottest processor sensor, in °C."""
    best = None
    for hw in Path("/sys/class/hwmon").glob("hwmon*"):
        if read(hw / "name").strip() in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
            for t in hw.glob("temp*_input"):
                raw = read(t).strip()
                if raw.isdigit() and 0 < int(raw) < 130_000:
                    best = max(best or 0, int(raw) // 1000)
    return best


@dataclass
class Cooling:
    fans: list[tuple[str, str]] = field(default_factory=list)      # name, "1,200 RPM"
    heat: list[tuple[str, int, str]] = field(default_factory=list)  # name, °C, "" or "warm" or "hot"; hottest first


def cooling() -> Cooling:
    """Fans and temperatures from Future Fan. Starts a program, so call it off the main thread."""
    c = Cooling()
    try:
        d = json.loads(run("future-fan", "status", "--json", timeout=12) or "{}")
        for f in d.get("fans", []):
            speed = "Not turning" if f["rpm"] == 0 else f"{f['rpm']:,} RPM" if f["rpm"] else \
                f"{f['percent']} %" if f["percent"] is not None else "Unknown"
            c.fans.append((f["label"], speed))
        for t in sorted(d.get("temps", []), key=lambda t: -t["celsius"]):
            left = t["limit"] - t["celsius"] if t.get("limit") else 99     # some sensors don't give a limit
            c.heat.append((t["label"], round(t["celsius"]), "hot" if left <= 0 else "warm" if left <= 12 else ""))
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return c


def uptime() -> str:
    secs = float((read("/proc/uptime").split() or ["0"])[0])
    d, h, m = int(secs // 86400), int(secs % 86400 // 3600), int(secs % 3600 // 60)
    return (f"{d} d " if d else "") + (f"{h} h " if d or h else "") + tr("{m} min", m=m)


def battery(root: str = "/sys/class/power_supply") -> str:
    for b in sorted(Path(root).glob("BAT*")):
        level = read(b / "capacity").strip()
        if level:
            return f"{level} %, {read(b / 'status').strip().lower() or 'unknown'}"
    return ""


def about() -> list[tuple[str, str]]:
    """The facts that don't change while the PC is on. Slow parts, so call it off the main thread."""
    os_name = re.search(r'^PRETTY_NAME="?([^"\n]+)', read("/etc/os-release"), re.M)
    cpu = re.search(r"^model name\s*:\s*(.+)$", read("/proc/cpuinfo"), re.M)
    gpu = [re.sub(r"^.*?: ", "", ln, count=1) for ln in run("lspci").splitlines()
           if re.search(r"VGA|3D controller|Display controller", ln)]
    board = " ".join(x for x in (read("/sys/class/dmi/id/sys_vendor").strip(),
                                 read("/sys/class/dmi/id/product_name").strip()) if x)
    u = os.uname()
    rows = [("Name", u.nodename), ("System", os_name.group(1) if os_name else "Linux"), ("Computer", board),
            ("Processor", re.sub(r"\((?:R|TM)\)", "", cpu.group(1)) if cpu else u.machine),
            ("Cores", str(os.cpu_count() or 1)), ("Graphics", re.sub(r" \(rev \w+\)$", "", gpu[0]) if gpu else ""),
            ("Kernel", u.release)]
    return [(k, v) for k, v in rows if v]
