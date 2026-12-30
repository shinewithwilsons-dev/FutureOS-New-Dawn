"""Puts the owner's line at the top of every file we wrote ourselves, and tells which ones lack it.

    python tools/copyright.py          adds the line where it is missing
    python tools/copyright.py --check  only lists them (exit 1 when there are any)

Files of other people are never touched: what live-build brought (config/binary, bootloaders ...), fonts and licences.
Pictures can't carry a line; /usr/share/doc/futureos/COPYRIGHT speaks for them."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE = "SPDX-FileCopyrightText: © 2026 Toparma Ltd"
HASH, SLASH = {".py", ".sh", ".chroot", ".binary", ".service", ".timer", ".script"}, {".qml", ".js", ".frag", ".vert"}
OURS = ("config/hooks/normal/", "config/includes.chroot/", "tools/", "branding/", "build.sh")


def comment(p: Path, data: bytes) -> str | None:
    if p.suffix in HASH or (not p.suffix and data.startswith(b"#!")):
        return f"# {LINE}\n"
    return f"// {LINE}\n" if p.suffix in SLASH else None


def main() -> int:
    missing = []
    links = {x.split("\t", 1)[1] for x in subprocess.run(["git", "ls-files", "-s"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
             .stdout.splitlines() if x.startswith("120000")}                  # live-build's own steps; on Windows they look like small text files
    for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout.splitlines():
        p = ROOT / f
        if f in links or not f.startswith(OURS) or p.is_symlink() or not p.is_file():
            continue
        data = p.read_bytes()
        line = comment(p, data)
        if not line or b"\0" in data or LINE.encode() in data or not data.strip() or b"opyright" in data[:2000]:
            continue
        missing.append(f)
        if "--check" not in sys.argv:
            at = data.find(b"\n") + 1 if data.startswith((b"#!", b"#version")) else 0
            p.write_bytes(data[:at] + line.encode() + data[at:])
    print("\n".join(missing) if "--check" in sys.argv else f"{len(missing)} files got the line")
    return 1 if missing and "--check" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
