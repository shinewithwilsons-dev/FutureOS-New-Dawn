# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The code folder: its files, its git, the rules it keeps for AI helpers, and copies of it for sessions side by side.

Git runs here without the folder's own hooks, pager or helper programs: opening somebody else's folder must not start
anything of theirs.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

from .store import data_dir
from future_lang import tr

SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "target", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".gradle", ".idea"}
MOST = 20_000
RULES = ("ULTRON.md", "AGENTS.md", "CLAUDE.md")
RULES_MOST = 12_000                              # characters


class GitError(Exception):
    """What git said, for the user."""


def home_of(folder: str) -> Path:
    """Where this app keeps what it knows about a code folder. Outside the folder, so it never gets into anybody's git."""
    d = data_dir() / "code" / hashlib.sha256(os.path.realpath(folder).encode()).hexdigest()[:20]
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def git(folder: str, *args: str, give: bytes | None = None, seconds: float = 60, raw: bool = False, bad: bool = False):
    """Run git in the folder. bad: don't raise, return (code, words)."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "LC_ALL": "C.UTF-8", "GIT_EDITOR": "true"}
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(k, None)
    try:
        p = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.quotePath=false", "-c", "commit.gpgSign=false",
                            "-C", folder, *args], input=give, stdin=subprocess.DEVNULL if give is None else None, capture_output=True, env=env, timeout=seconds)
    except FileNotFoundError as e:
        raise GitError(tr("Git isn't installed.")) from e
    except subprocess.TimeoutExpired as e:
        raise GitError(tr("Git took too long.")) from e
    if bad:
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace").strip()
    if p.returncode:
        raise GitError(p.stderr.decode("utf-8", "replace").strip() or tr("Git stopped with code {returncode}.", returncode=p.returncode))
    return p.stdout if raw else p.stdout.decode("utf-8", "replace")


def is_repo(folder: str) -> bool:
    try:
        return os.path.realpath(git(folder, "rev-parse", "--show-toplevel").strip()) == os.path.realpath(folder)
    except GitError:
        return False


def files(folder: str) -> list[str]:
    """Every file that matters, by name from the top. What .gitignore leaves out is left out here too."""
    if is_repo(folder):
        names = [n for n in git(folder, "ls-files", "-z", "-co", "--exclude-standard", raw=True).decode("utf-8", "surrogateescape").split("\0") if n and not n.endswith("/")]
        names = [n for n in dict.fromkeys(names) if os.path.lexists(os.path.join(folder, n)) and not SKIP & set(n.split("/")[:-1])]
        return sorted(names)[:MOST]
    out = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not os.path.islink(os.path.join(base, d)))
        out += [os.path.relpath(os.path.join(base, n), folder) for n in names]
        if len(out) > MOST:
            break
    return sorted(out)[:MOST]


def rules(folder: str) -> list[tuple[str, str]]:
    """The folder's own instructions for AI helpers: Ultron's, and the two names other tools use."""
    out, seen, left = [], set(), RULES_MOST
    for name in RULES:
        p = os.path.join(folder, name)
        if not os.path.isfile(p) or not os.path.realpath(p).startswith(os.path.realpath(folder) + "/"):
            continue
        text = Path(p).read_text(encoding="utf-8", errors="replace").strip()
        if text and text not in seen and left > 0:            # often the same words under two names
            seen.add(text)
            out.append((name, text if len(text) <= left else text[:left] + tr("\n[the rest was left out]")))
            left -= len(text)
    return out


def tests(folder: str) -> list[str]:
    """Commands that test or build this folder, as far as its files say."""
    have = lambda n: os.path.exists(os.path.join(folder, n))
    read = lambda n: Path(folder, n).read_text(encoding="utf-8", errors="replace") if have(n) else ""
    out = []
    if have("Cargo.toml"):
        out += ["cargo test", "cargo build"]
    if have("go.mod"):
        out += ["go test ./...", "go build ./..."]
    if have("package.json"):
        import json
        try:
            names = json.loads(read("package.json")).get("scripts") or {}
        except (ValueError, AttributeError):
            names = {}
        out += [f"npm {'test' if n == 'test' else 'run ' + n}" for n in ("test", "build", "lint") if n in names]
    names = files(folder)
    if any(re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", n) for n in names):
        out.append(tr("python3 -m pytest -q") if have("pytest.ini") or have("conftest.py") or "pytest" in read("pyproject.toml") + read("setup.cfg") + read("requirements.txt")
                   or any("pytest" in Path(folder, n).read_text(errors="replace") for n in names if re.search(r"(^|/)test_[^/]*\.py$", n))
                   else tr("python3 -m unittest"))
    for f in ("Makefile", "makefile"):
        out += [f"make {t}" for t in ("test", "check") if re.search(rf"(?m)^{t}\s*:", read(f))]
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- everyday git
def branch(folder: str) -> str:
    try:
        return git(folder, "symbolic-ref", "--short", "-q", "HEAD").strip()
    except GitError:
        return ""


def branches(folder: str) -> list[str]:
    return git(folder, "for-each-ref", "--format=%(refname:short)", "--sort=-committerdate", "refs/heads").split()


def status(folder: str) -> list[dict]:
    """Changed files: name, whether it is staged, whether it is changed since, and a word for it."""
    parts, out = git(folder, "status", "--porcelain=v1", "-z", "--untracked-files=all", raw=True).decode("utf-8", "surrogateescape").split("\0"), []
    i = 0
    while i < len(parts):
        p = parts[i]
        i += 1
        if len(p) < 4:
            continue
        x, y, name = p[0], p[1], p[3:]
        if x in "RC":
            i += 1                                            # its old name follows
        kind = "conflict" if "U" in x + y or x + y in ("AA", "DD") else {"?": "new", "A": "new", "D": "deleted", "R": "renamed"}.get(x if x != " " else y, "changed")
        out.append({"name": name, "staged": x not in " ?", "more": y != " ", "kind": kind})
    return out


def stage(folder: str, names: list[str], on: bool = True) -> None:
    if not names:
        return
    if on:
        git(folder, "add", "-A", "--", *names)
    elif git(folder, "rev-parse", "-q", "--verify", "HEAD", bad=True)[0] == 0:
        git(folder, "restore", "--staged", "--", *names)
    else:
        git(folder, "rm", "-q", "--cached", "--", *names)


def commit(folder: str, words: str) -> str:
    if not words.strip():
        raise GitError(tr("Write what this change is first."))
    if not any(f["staged"] for f in status(folder)):
        raise GitError(tr("Tick the files that belong to this commit first."))
    if git(folder, "config", "user.email", bad=True)[0]:
        raise GitError(tr("Git doesn't know who you are yet. In a terminal, type:\ngit config --global user.name \"Your Name\"\ngit config --global user.email you@example.com"))
    git(folder, "commit", "-q", "-F", "-", give=words.strip().encode())
    return git(folder, "rev-parse", "--short", "HEAD").strip()


def new_branch(folder: str, name: str) -> None:
    git(folder, "check-ref-format", "--branch", name)
    git(folder, "switch", "-q", "-c", name)


def switch(folder: str, name: str) -> None:
    git(folder, "switch", "-q", name)


def remote(folder: str) -> tuple[str, str]:
    """The place a push would go: its name and its address, without any password in it."""
    names = git(folder, "remote").split()
    if not names:
        return "", ""
    code, name = git(folder, "config", f"branch.{branch(folder)}.remote", bad=True)
    name = name if code == 0 and name in names else "origin" if "origin" in names else names[0]
    url = git(folder, "remote", "get-url", "--push", name).strip()
    return name, re.sub(r"(://)[^/@]*@", r"\1", url)


def push(folder: str) -> str:
    """Only ever called after the user has said yes to this very branch and place. Never forces."""
    name, _url = remote(folder)
    now = branch(folder)
    if not name or not now:
        raise GitError(tr("This folder has no place to push to.") if not name else tr("You aren't on a branch."))
    code, words = git(folder, "push", "-u", name, f"refs/heads/{now}:refs/heads/{now}", bad=True, seconds=300)
    if code:
        raise GitError(words)
    return words


def request_page(folder: str) -> str:
    """The page where a pull request for this branch is written, on the sites that have one. The user sends it there themselves."""
    _n, url = remote(folder)
    m = re.match(r"(?:https?://|ssh://(?:[^@/]*@)?|git@)([^/:]+)(?::\d+)?[/:](.+?)(?:\.git)?/?$", url)
    if not m:
        return ""
    from urllib.parse import quote
    host, path, now = m[1], m[2], quote(branch(folder), safe="")
    if "gitlab" in host:
        return f"https://{host}/{path}/-/merge_requests/new?merge_request%5Bsource_branch%5D={now}"
    if host == "bitbucket.org":
        return f"https://{host}/{path}/pull-requests/new?source={now}"
    return f"https://{host}/{path}/compare/{now}?expand=1" if host == "github.com" else ""


# ---------------------------------------------------------------- sessions side by side
def split_off(folder: str, title: str) -> tuple[str, str]:
    """A copy of the folder on a branch of its own, so two sessions never write to the same files. Returns (path, branch)."""
    if not is_repo(folder):
        raise GitError(tr("Sessions side by side need a git folder."))
    if git(folder, "rev-parse", "-q", "--verify", "HEAD", bad=True)[0]:
        raise GitError(tr("Make a first commit in this folder, so that there is something to copy."))
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "session"
    have, n = set(branches(folder)), 1
    top = data_dir() / "sessions"
    top.mkdir(parents=True, exist_ok=True, mode=0o700)
    while True:
        name = f"ultron/{slug}" + (f"-{n}" if n > 1 else "")
        path = top / f"{Path(folder).name}-{slug}{f'-{n}' if n > 1 else ''}"
        if name not in have and not path.exists():
            break
        n += 1
    git(folder, "worktree", "add", "-q", "-b", name, str(path), "HEAD")
    return str(path), name


def main_folder(folder: str) -> str:
    """The folder a session's copy belongs to."""
    return git(folder, "worktree", "list", "--porcelain", "-z").split("\0")[0].removeprefix("worktree ")


def bring_back(copy: str, words: str) -> str:
    """Commit what the session did and merge it into the branch the main folder is on. A conflict leaves everything as it was."""
    top, name = main_folder(copy), branch(copy)
    if os.path.realpath(top) == os.path.realpath(copy) or not name.startswith("ultron/"):
        raise GitError(tr("This isn't a session's own copy."))
    if git(top, "rev-parse", "-q", "--verify", "MERGE_HEAD", bad=True)[0] == 0:
        raise GitError(tr("The main folder is in the middle of another merge. Finish that first."))
    if status(copy):
        git(copy, "add", "-A")
        commit(copy, words)
    ahead = int(git(top, "rev-list", "--count", f"HEAD..{name}").strip())
    if not ahead:
        return "There was nothing to bring back."
    code, said = git(top, "merge", "--no-ff", "--no-edit", "-m", f"Merge {name}", name, bad=True)
    if code:
        clash = [f["name"] for f in status(top) if f["kind"] == "conflict"]
        if git(top, "rev-parse", "-q", "--verify", "MERGE_HEAD", bad=True)[0] == 0:
            git(top, "merge", "--abort")
        raise GitError(tr("Both sides changed the same lines, so nothing was merged: ") + ", ".join(clash) if clash else said)
    return tr("Brought {ahead} commit{s_if} from {name} into {x2}.", ahead=ahead, s_if='s' if ahead != 1 else '', name=name, x2=branch(top) or tr("the main folder"))


def drop_copy(copy: str) -> None:
    """Remove a session's folder. Refuses while it holds work that isn't in the main folder; its branch is always kept."""
    top, name = main_folder(copy), branch(copy)
    if os.path.realpath(top) == os.path.realpath(copy) or not os.path.realpath(copy).startswith(os.path.realpath(data_dir() / "sessions") + "/"):
        raise GitError(tr("This isn't a session's own copy."))
    if status(copy):
        raise GitError(tr("This session has changes that aren't committed. Bring them back or commit them first."))
    git(top, "worktree", "remove", copy)
    if int(git(top, "rev-list", "--count", f"HEAD..{name}").strip()) == 0:
        git(top, "branch", "-q", "-d", name, bad=True)
