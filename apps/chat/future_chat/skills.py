# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Skills: folders with a SKILL.md that tells Ultron how to do one kind of job.

Ultron is told only each skill's name and what it is for. It reads the rest when it needs it.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path

OURS = Path("/usr/share/future-chat/skills")
MOST_FILES, MOST_BYTES, LONGEST = 300, 50 * 1024 * 1024, 60_000
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*$")


class BadSkill(Exception):
    pass


@dataclass
class Skill:
    name: str
    about: str
    folder: str
    where: str                   # built in | yours | project
    text: str = ""

    @property
    def key(self) -> str:
        return f"{self.where}/{self.name}"

    def files(self) -> list[str]:
        out = []
        for base, dirs, names in os.walk(self.folder):
            dirs[:] = sorted(d for d in dirs if not d.startswith((".", "__")) and not os.path.islink(os.path.join(base, d)))
            out += [os.path.relpath(os.path.join(base, n), self.folder) for n in sorted(names)
                    if not n.startswith(".") and not os.path.islink(os.path.join(base, n))]
            if len(out) > MOST_FILES:
                break
        return [f for f in out if f != "SKILL.md"][:MOST_FILES]


def parse(text: str) -> tuple[dict[str, str], str]:
    """The front matter (the simple part of YAML that skills use) and the instructions."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    m = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if not m:
        raise BadSkill("SKILL.md has to begin with a part between two lines of ---, with a name and a description.")
    out: dict[str, str] = {}
    key, block = None, ""
    for line in m[1].split("\n"):
        k = re.match(r"([A-Za-z][\w-]*):(?:[ \t]+(.*)|)$", line)
        if k and not line[0].isspace():
            key, value = k[1].lower(), (k[2] or "").strip()
            block = value if value in (">", "|", ">-", "|-", ">+", "|+") else ""
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].replace('\\"', '"') if value[0] == '"' else value[1:-1].replace("''", "'")
            elif not block:
                value = re.sub(r"\s+#.*$", "", value)
            out[key] = "" if block else value
        elif key and (line[:1].isspace() or not line):
            out[key] += ("\n" if block.startswith("|") else " ") + line.strip()
    return {k: v.strip() for k, v in out.items()}, text[m.end():].strip()


def load(folder: str | Path, where: str) -> Skill:
    p = Path(folder) / "SKILL.md"
    try:
        if p.is_symlink() or p.stat().st_size > 1_000_000:
            raise BadSkill("SKILL.md is too big.")
        head, text = parse(p.read_text(encoding="utf-8", errors="replace"))
    except OSError as e:
        raise BadSkill("There is no SKILL.md in this folder.") from e
    name, about = head.get("name", ""), " ".join(head.get("description", "").split())
    if not NAME.match(name) or len(name) > 64:
        raise BadSkill("The name in SKILL.md can only have small letters, numbers and single dashes, like tidy-notes.")
    if not about:
        raise BadSkill("SKILL.md needs a description: Ultron uses it to know when the skill helps.")
    return Skill(name, about[:1024], str(folder), where, text)


def write(name: str, about: str, text: str) -> str:
    return f"---\nname: {name}\ndescription: \"" + " ".join(about.split()).replace("\\", "").replace('"', "'") + f"\"\n---\n\n{text.strip()}\n"


def mine() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "ultron" / "skills"


def find(project: str | None = None, ours: Path | None = None) -> tuple[list[Skill], list[str]]:
    """Every skill there is, and what is wrong with those that can't be used. The user's own beat ours, a project's beat both."""
    got: dict[str, Skill] = {}
    bad = []
    for where, top in (("built in", ours or OURS), ("yours", mine()), ("project", Path(project) / ".ultron" / "skills" if project else None)):
        if not top or not top.is_dir():
            continue
        for d in sorted(top.iterdir()):
            if d.is_dir() and not d.name.startswith(".") and (where == "built in" or not d.is_symlink()):
                try:
                    s = load(d, where)
                    got[s.name] = s
                except BadSkill as e:
                    bad.append(f"{d.name}: {e}")
    return sorted(got.values(), key=lambda s: s.name), bad


def offer(skills: list[Skill]) -> str:
    """What Ultron is told before it needs any of them."""
    return ("Skills are instructions for certain jobs. When one fits what the user asks, call use_skill with its name first, then follow it.\n" +
            "\n".join(f"- {s.name}: {s.about[:300]}" for s in skills)) if skills else ""


def full(s: Skill) -> str:
    files = s.files()
    return s.text[:LONGEST] + (("\n\nFiles in this skill (read with read_skill_file" +
                                ", run Python ones with run_skill_script" * any(f.endswith(".py") for f in files) + "): " + ", ".join(files[:60])) if files else "")


def inside(s: Skill, name: str) -> str:
    p = os.path.realpath(os.path.join(s.folder, name))
    if not p.startswith(os.path.realpath(s.folder) + os.sep) or not os.path.isfile(p):
        raise BadSkill(f"There is no file {name} in this skill.")
    return p


# ---------------------------------------------------------------- adding and sharing
def _place(name: str, replace: bool) -> Path:
    to = mine() / name
    if to.exists() and not replace:
        raise FileExistsError(name)
    mine().mkdir(parents=True, exist_ok=True, mode=0o700)
    return to


def _put(tmp: Path, name: str, replace: bool) -> Skill:
    to = _place(name, replace)
    if to.exists():
        old = to.with_name(f".old-{name}")
        shutil.rmtree(old, ignore_errors=True)
        to.rename(old)
    tmp.rename(to)
    return load(to, "yours")


def bring(source: str | Path, replace: bool = False) -> Skill:
    """Import a folder or a zip. Raises BadSkill, or FileExistsError when there is one with this name."""
    source = Path(source)
    mine().mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = mine() / f".new-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        if source.is_dir():
            s = load(source, "yours")
            count = size = 0
            for base, dirs, names in os.walk(source):
                dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules") and not os.path.islink(os.path.join(base, d))]
                for n in names:
                    p = Path(base, n)
                    if not stat.S_ISREG(p.lstat().st_mode):
                        continue                              # a link could bring in any file of the user's
                    count, size = count + 1, size + p.stat().st_size
                    if count > MOST_FILES or size > MOST_BYTES:
                        raise BadSkill("This folder is too big for a skill.")
                    to = tmp / p.relative_to(source)
                    to.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, to)
        else:
            try:
                z = zipfile.ZipFile(source)
            except (zipfile.BadZipFile, OSError) as e:
                raise BadSkill("This isn't a zip file.") from e
            with z:
                all_ = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
                tops = [i.filename for i in all_ if i.filename.rsplit("/", 1)[-1] == "SKILL.md"]
                if not tops:
                    raise BadSkill("There is no SKILL.md in this zip.")
                top = min(tops, key=len)[:-len("SKILL.md")]
                all_ = [i for i in all_ if i.filename.startswith(top)]
                if len(all_) > MOST_FILES or sum(i.file_size for i in all_) > MOST_BYTES:
                    raise BadSkill("This zip is too big for a skill.")
                left = MOST_BYTES
                for i in all_:
                    name = i.filename[len(top):]
                    if name.startswith("/") or "\\" in name or ".." in name.split("/") or stat.S_ISLNK(i.external_attr >> 16):
                        raise BadSkill("This zip tries to put files in other places, so it wasn't opened.")
                    to = tmp / name
                    to.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as a, open(to, "wb") as b:     # the sizes a zip claims can't be trusted
                        while chunk := a.read(65536):
                            left -= len(chunk)
                            if left < 0:
                                raise BadSkill("This zip is too big for a skill.")
                            b.write(chunk)
            s = load(tmp, "yours")
        return _put(tmp, s.name, replace)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def save(name: str, about: str, text: str, old: Skill | None = None) -> Skill:
    """Write one from the edit window. Changing a built-in one makes a copy that is the user's own."""
    words = write(name, about, text)
    parse(words)
    if not NAME.match(name):
        raise BadSkill("The name can only have small letters, numbers and single dashes, like tidy-notes.")
    if not about.strip():
        raise BadSkill("Say what the skill is for: Ultron uses it to know when it helps.")
    if old and old.where == "project":
        to = Path(old.folder)
    else:
        same = old and old.name == name
        if not same:
            _place(name, False)
        to = mine() / name
        if old and not to.exists():
            if old.where == "yours":
                Path(old.folder).rename(to)
            else:
                shutil.copytree(old.folder, to)
    to.mkdir(parents=True, exist_ok=True)
    (to / "SKILL.md").write_text(words, encoding="utf-8")
    return load(to, old.where if old and old.where == "project" else "yours")


def pack(s: Skill, file: str | Path) -> None:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for f in ["SKILL.md", *s.files()]:
            z.write(os.path.join(s.folder, f), f"{s.name}/{f}")
    Path(file).write_bytes(b.getvalue())


def remove(s: Skill) -> Path:
    """Out of the way, not gone: the folder moves to the removed ones beside the others."""
    if s.where != "yours":
        raise BadSkill("Only your own skills can be removed. Turn this one off instead.")
    bin_ = mine() / ".removed"
    bin_.mkdir(exist_ok=True)
    to, n = bin_ / s.name, 1
    while to.exists():
        n += 1
        to = bin_ / f"{s.name}-{n}"
    Path(s.folder).rename(to)
    return to
