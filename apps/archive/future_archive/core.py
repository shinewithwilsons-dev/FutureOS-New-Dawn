# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Archive engine: list, extract and create zip, 7z and tar archives safely."""
from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from future_lang import tr

try:
    import pyzipper  # AES-256 zip encryption
except ImportError:  # pragma: no cover
    pyzipper = None
try:
    from future_shield import filecheck   # shared with Shield, Mail and the Windows app runner
except ImportError:
    filecheck = None
try:
    from future_shield import scanfiles   # Shield 0.2.3 and newer
except ImportError:
    scanfiles = None
try:
    import py7zr
except ImportError:  # pragma: no cover
    py7zr = None

from . import engine

log = logging.getLogger("future-archive")

TAR_MODES = {
    ".tar": "", ".tar.gz": "gz", ".tgz": "gz", ".tar.bz2": "bz2",
    ".tbz2": "bz2", ".tar.xz": "xz", ".txz": "xz", ".tar.zst": "zst", ".tzst": "zst",
}
FORMATS = ["zip", "7z", "tar", "tar.gz", "tar.bz2", "tar.xz", "tar.zst"]


def formats() -> list[str]:
    """What can be made here: tar.zst needs the engine."""
    return [f for f in FORMATS if f != "tar.zst" or engine.find()]


class ArchiveError(Exception):
    """A user-facing problem with an archive."""


class WrongPassword(ArchiveError):
    """The password is wrong, or none was given."""


class Cancelled(ArchiveError):
    """The user stopped it. Everything that was made is gone again."""


class Bomb(ArchiveError):
    """A tiny archive that unpacks to something huge. Nothing was unpacked; allow_bomb=True goes on anyway."""


class ThreatFound(ArchiveError):
    """The files were extracted and at least one of them is dangerous."""


class NotScanned(ArchiveError):
    """The files were extracted, but could not all be checked for viruses."""


class TooBig(NotScanned):
    """The files were extracted, but some are bigger than the virus scanner can check."""


@dataclass
class Entry:
    name: str
    size: int
    is_dir: bool
    encrypted: bool = False


def detect_format(path: str | os.PathLike, must_exist: bool = False) -> str:
    p = Path(path)
    if must_exist and not p.is_file():
        raise ArchiveError(tr("Not found: {x}", x=p))
    name = p.name.lower()
    for ext in sorted(TAR_MODES, key=len, reverse=True):
        if name.endswith(ext):
            return "tar"
    if name.endswith(".7z"):
        return "7z"
    if name.endswith(".zip"):
        return "zip"
    if p.exists():
        if zipfile.is_zipfile(p):
            return "zip"
        if py7zr and py7zr.is_7zfile(p):
            return "7z"
        if tarfile.is_tarfile(p):
            return "tar"
    raise ArchiveError(tr("Unsupported or unknown archive type: {name}", name=p.name))


def _safe_target(dest: Path, member: str) -> Path:
    """Refuse entries that would escape the destination (zip-slip)."""
    target = (dest / member).resolve()
    root = dest.resolve()
    if target != root and root not in target.parents:
        raise ArchiveError(tr("Blocked unsafe path in archive: {member}", member=member))
    return target


def _engine(args, password=None, progress=None, cancel=None) -> dict | None:
    """The engine's answer, or None when the work has to be done here (no engine, or it can't do this one)."""
    exe = engine.find()
    if not exe:
        return None
    try:
        return engine.run(exe, args, password, progress, cancel)
    except OSError as exc:
        log.warning(tr("The fast engine did not start, using the slower way: %s"), exc)
    except engine.Failed as exc:
        if exc.kind in ("unsupported", "crashed"):
            log.warning(tr("The fast engine can't do this one, using the slower way: %s"), exc)
            return None
        if exc.kind == "password":
            raise WrongPassword(tr("Wrong or missing password")) from exc
        raise {"bomb": Bomb, "cancelled": Cancelled}.get(exc.kind, ArchiveError)(str(exc)) from exc
    return None


def list_entries(path, password: str | None = None) -> list[Entry]:
    fmt = detect_format(path, must_exist=True)
    answer = _engine(["list", path], password)
    if answer:
        return [Entry(*e) for e in answer["entries"]]
    if fmt == "zip":
        with zipfile.ZipFile(path) as zf:
            return [Entry(i.filename, i.file_size, i.is_dir(), bool(i.flag_bits & 0x1))
                    for i in zf.infolist()]
    if fmt == "7z":
        _need_7z()
        try:
            with py7zr.SevenZipFile(path, password=password) as zf:
                return [Entry(i.filename, i.uncompressed or 0, i.is_directory, zf.needs_password())
                        for i in zf.list()]
        except py7zr.exceptions.PasswordRequired as exc:
            raise WrongPassword(tr("Wrong or missing password")) from exc
        except (TypeError, ValueError, KeyError, py7zr.exceptions.Bad7zFile) as exc:
            # py7zr reports a wrong password on encrypted headers as a parse error
            raise WrongPassword(tr("Wrong or missing password, or a damaged 7z file")) from exc
    with tarfile.open(path) as tf:
        return [Entry(m.name, m.size, m.isdir()) for m in tf.getmembers()]


def extract(path, dest, password: str | None = None, scan: bool = True, *, progress=None, cancel=None,
            allow_bomb: bool = False, notes: list | None = None) -> Path:
    """Unpack, then have Future Shield check what came out.

    `progress(done, total, name)` is called while unpacking, and progress(0, 0, "") when checking starts.
    `cancel` is a threading.Event. `notes` is filled with things to tell the user, such as links left out.
    """
    dest = Path(dest)
    fmt = detect_format(path)
    answer = _engine(["extract", *(["--allow-bomb"] if allow_bomb else []), path, dest], password, progress, cancel)
    if answer:
        if notes is not None:
            notes += answer["notes"]
        if scan:
            if progress:
                progress(0, 0, "")
            root = dest.resolve()
            scan_with_shield(root, [os.path.join(root, n) for n in answer["names"]])
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    names = [e.name for e in list_entries(path, password)]
    targets = [_safe_target(dest, n) for n in names]
    pw = password.encode() if password else None
    try:
        if fmt == "zip":
            opener = pyzipper.AESZipFile if pyzipper else zipfile.ZipFile
            with opener(path) as zf:
                if pw:
                    zf.setpassword(pw)
                zf.extractall(dest)
        elif fmt == "7z":
            with py7zr.SevenZipFile(path, password=password) as zf:
                zf.extractall(dest)
        else:
            with tarfile.open(path) as tf:
                tf.extractall(dest, filter="data")
    except ArchiveError:
        raise
    except RuntimeError as exc:  # zipfile raises RuntimeError for bad/missing passwords
        raise WrongPassword(tr("Wrong or missing password")) from exc
    except Exception as exc:
        if "password" in str(exc).lower() or type(exc).__name__ in {"Bad7zFile", "PasswordRequired"}:
            raise WrongPassword(tr("Wrong or missing password")) from exc
        raise
    if scan:
        scan_with_shield(dest.resolve(), targets)
    return dest


def create(sources, out, fmt: str | None = None, password: str | None = None,
           level: int = 6, *, progress=None, cancel=None, notes: list | None = None) -> Path:
    out = Path(out)
    fmt = fmt or detect_format(out)
    if fmt == "tar":
        name = out.name.lower()
        fmt = next((f for f in ("tar.gz", "tar.bz2", "tar.xz", "tar.zst") if name.endswith(f)), "tar")
        fmt = {".tgz": "tar.gz", ".tbz2": "tar.bz2", ".txz": "tar.xz", ".tzst": "tar.zst"}.get(out.suffix.lower(), fmt)
    if fmt not in FORMATS:
        raise ArchiveError(tr("Cannot create {fmt} archives", fmt=fmt))
    if password and fmt.startswith("tar"):
        raise ArchiveError(tr("Tar archives cannot be password protected; use zip or 7z"))
    answer = _engine(["create", "--level", str(level), "--format", fmt, "--", out, *sources], password, progress, cancel)
    if answer:
        if notes is not None:
            notes += answer["notes"]
        return out
    if fmt == "tar.zst":
        raise ArchiveError(tr("Making tar.zst archives needs Future Archive's engine, which is missing"))
    files = _walk(sources)
    if fmt == "zip":
        if password:
            if not pyzipper:
                raise ArchiveError(tr("AES encryption needs the pyzipper library"))
            zf = pyzipper.AESZipFile(out, "w", compression=zipfile.ZIP_DEFLATED,
                                     compresslevel=level, encryption=pyzipper.WZ_AES)
            zf.setpassword(password.encode())
        else:
            zf = zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=level)
        with zf:
            for src, arc in files:
                zf.write(src, arc)
    elif fmt == "7z":
        _need_7z()
        with py7zr.SevenZipFile(out, "w", password=password,
                                header_encryption=bool(password)) as zf:
            for src, arc in files:
                zf.write(src, arc)
    else:
        mode = "w:" + fmt.split(".")[1] if "." in fmt else "w"
        with tarfile.open(out, mode) as tf:
            for src, arc in files:
                tf.add(src, arc, recursive=False)
    return out


def _walk(sources):
    items = []
    for s in sources:
        s = Path(s)
        if not s.exists():
            raise ArchiveError(tr("Not found: {x}", x=s))
        if s.is_dir():
            items.append((s, s.name))
            for root, dirs, fs in os.walk(s):
                dirs.sort()
                for d in dirs:
                    p = Path(root) / d
                    items.append((p, str(Path(s.name) / p.relative_to(s))))
                for f in sorted(fs):
                    p = Path(root) / f
                    items.append((p, str(Path(s.name) / p.relative_to(s))))
        else:
            items.append((s, s.name))
    return items


def _need_7z():
    if not py7zr:
        raise ArchiveError("7z support needs the py7zr library")


def scan_with_shield(folder, extracted=None) -> None:
    """Scan freshly extracted files with Future Shield (ClamAV).

    Raises ThreatFound if something bad is in there, and NotScanned (or TooBig) if any extracted file could
    not be checked. Returning normally means every extracted file was read by the scanner and came back clean.
    `extracted` holds the paths that came out of the archive; the folder may have held other files before.
    """
    folder = Path(folder)
    if filecheck is None:
        raise _not_scanned(folder, "Future Shield is not installed or is too old")
    wanted = None if extracted is None else {os.path.normpath(p) for p in extracted}
    files, too_big = _to_scan(folder, wanted)
    if scanfiles is not None and scanfiles.helper():
        return _scan_with_helper(folder, files, too_big)
    tool = shutil.which("clamdscan")
    if tool:
        # --fdpass: the scanner runs as its own user and can't read a private home folder, so hand it
        # the opened files. --multiscan: use every processor core.
        cmd = [tool, "--fdpass", "--multiscan", "--infected", "--no-summary"]
    else:
        tool = shutil.which("clamscan")
        if not tool:
            raise _not_scanned(folder, "no virus scanner is installed")
        # A one-off scan with limits of its own, so here ClamAV can safely say what was too big.
        cmd = [tool, "--recursive", "--infected", "--no-summary", "--alert-exceeds-max=yes"]
    try:
        r = subprocess.run(cmd + _scan_targets(folder, wanted), capture_output=True, text=True, errors="replace")
    except OSError as exc:
        raise _not_scanned(folder, str(exc)) from exc
    lines = [x.strip() for x in (r.stdout + "\n" + r.stderr).splitlines() if x.strip()]
    # Only now: real-time protection checks each file as it is opened here, but ClamAV remembers clean ones.
    partly = [p for p in files if filecheck.too_big_inside(p)]
    threats, problems, others = [], [], 0
    for line in lines:
        if line.endswith(" FOUND"):
            path, _, name = line[:-len(" FOUND")].rpartition(": ")
            if not name.startswith(filecheck.LIMIT_NAME):
                threats.append(line)
            elif wanted is None or _concerns(path, wanted):
                partly.append(path)
            else:
                others += 1
            continue
        if not line.startswith("ERROR") and not line.endswith((" ERROR", *NO_OPEN)):
            continue
        path = _failed_path(line)
        if path is None:
            problems.append(line)             # about the scan itself, or not understood: don't call it clean
        elif wanted is not None and not _concerns(path, wanted):
            others += 1                       # a file that was in the folder already, not one of ours
        elif filecheck.blocked_by_realtime(path):
            threats.append(tr("{x}: blocked by real-time protection", x=path))
        else:
            problems.append(line)
    if threats or (r.returncode == 1 and not (partly or others)):
        raise ThreatFound("Future Shield found a threat in the extracted files:\n" + "\n".join(threats or lines))
    if problems or (r.returncode not in (0, 1) and not (r.returncode == 2 and others)):
        raise _not_scanned(folder, "; ".join(problems[:5]) or f"the scanner stopped with code {r.returncode}",
                           too_big + partly)
    _tell_too_big(folder, too_big, partly)


def _tell_too_big(folder: Path, too_big, partly) -> None:
    if too_big or partly:
        log.warning(tr("Too big to check for viruses in %s: %s"), folder, "; ".join(sorted({*too_big, *partly})))
        parts = [f"{what}:\n{_names(folder, paths)}" for what, paths in (
            ("Too big to check for viruses", too_big), ("Too big to fully check for viruses", partly)) if paths]
        raise TooBig("\n\n".join(parts) + tr("\n\nThe files were unpacked to {folder}. No threats were found in the others. Only open the big ones if you trust where they came from.", folder=folder))


def _scan_with_helper(folder: Path, files: list[str], too_big: list[str]) -> None:
    """The same check, with one answer for each file, and without real-time protection checking them all again."""
    def clamdscan(list_file):
        exe = shutil.which("clamdscan")
        if not exe:
            raise _not_scanned(folder, "no virus scanner is installed")
        return [exe, "--fdpass", "--no-summary", f"--file-list={list_file}"], "clamd"
    threats, problems, partly = [], [], []
    for a in scanfiles.Scan(files, clamdscan):
        if a.status == "FOUND" and not a.detail.startswith(filecheck.LIMIT_NAME):
            threats.append(f"{a.path}: {a.detail} FOUND")
        elif a.status == "FOUND":
            partly.append(a.path)
        elif a.status == "ERROR":
            if filecheck.blocked_by_realtime(a.path):
                threats.append(tr("{x}: blocked by real-time protection", x=a.path))
            else:
                problems.append(f"{a.path}: {a.detail}")
        elif a.archive is not False and filecheck.too_big_inside(a.path):
            partly.append(a.path)
    if threats:
        raise ThreatFound("Future Shield found a threat in the extracted files:\n" + "\n".join(sorted(threats)))
    if problems:
        raise _not_scanned(folder, "; ".join(problems[:5]), too_big + partly)
    _tell_too_big(folder, too_big, partly)


def _to_scan(folder: Path, wanted) -> tuple[list[str], list[str]]:
    """The extracted files the scanner can check, and those it would skip because of their size. Opens none of them."""
    limit = filecheck.size_limit()
    paths = wanted if wanted is not None else (os.path.join(d, f) for d, _, fs in os.walk(folder) for f in fs)
    files, too_big = [], []
    for p in paths:
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            continue
        except OSError:
            files.append(os.fspath(p))          # the scan will say that it could not be checked
            continue
        if stat.S_ISREG(st.st_mode):
            (too_big if st.st_size >= limit else files).append(os.fspath(p))
    return sorted(files), too_big


def _names(folder: Path, paths) -> str:
    names = sorted({os.path.relpath(p, folder) for p in paths})
    return "\n".join(names[:5]) + (f"\nand {len(names) - 5} more" if len(names) > 5 else "")


def _not_scanned(folder: Path, why: str, too_big=()) -> NotScanned:
    log.warning(tr("Couldn't check extracted files in %s for viruses: %s"), folder, why)
    return NotScanned(tr("Couldn't check these files for viruses.\n\nThey were unpacked to {folder}, but Future Shield could not read all of them. Scan the folder in Future Shield before you open them.", folder=folder)
                      + (tr("\n\nToo big to check for viruses:\n{x}", x=_names(folder, too_big)) if too_big else ""))


def _scan_targets(folder: Path, wanted) -> list[str]:
    """What to scan: the top level items that were extracted, or the whole folder if there are many."""
    if not wanted:
        return [str(folder)]
    root = os.path.normpath(folder)
    tops = sorted({os.path.join(root, os.path.relpath(p, root).split(os.sep)[0]) for p in wanted if p != root})
    return tops if 0 < len(tops) <= 64 else [root]


NO_OPEN = (": Failed to open file", ": Access denied")    # clamdscan --fdpass leaves out "ERROR" here


def _failed_path(line: str) -> str | None:
    """The file or folder a scanner line is about ("/a/b: some: reason ERROR"), or None if it can't be told."""
    parts = line.split(": ")
    for n in range(len(parts) - 1, 0, -1):            # names and reasons may both hold ": ", so see what exists
        path = ": ".join(parts[:n])
        if os.path.isabs(path) and os.path.lexists(path):
            return path
    return None


def _concerns(path: str, wanted: set) -> bool:
    """True for an extracted file, or a folder that holds one (then its files were not checked either)."""
    path = os.path.normpath(path)
    return path in wanted or any(p.startswith(path + os.sep) for p in wanted)
