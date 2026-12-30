import os
from pathlib import Path

FORMATS = ["zip", "7z", "tar", "tar.gz", "tar.bz2", "tar.xz", "tar.zst"]
LOCKED = ["zip", "7z"]


def look(root, dates=True, links=True):
    out = {}
    for d, ds, fs in os.walk(root):
        for n in ds + fs:
            p = Path(d, n)
            s = p.lstat()
            k = str(p.relative_to(root))
            if p.is_symlink():
                out[k] = ("link", os.readlink(p)) if links else "link"
            else:
                out[k] = (oct(s.st_mode & 0o777) if links else "", None if p.is_dir() else p.read_bytes(), int(s.st_mtime) if dates else 0)
    return out


def left(folder):
    return sorted(str(p.relative_to(folder)) for p in Path(folder).rglob("*"))
