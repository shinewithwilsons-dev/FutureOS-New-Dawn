# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A code session: the folder, how freely Ultron may work in it, the plan, and the tools the model gets there.

Files are changed only through these tools or by a command in the closed box, so every change can be reviewed and
taken back. The same tools are used with the offline AI and through Goose.
"""
from __future__ import annotations

import ast
import json
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from typing import Callable

from . import builtin, index, repo, shell
from .builtin import Tool, ToolError, _obj
from future_lang import tr

MODES = {"plan": ("Plan first", "Ultron looks around and writes a plan. Nothing is changed until you approve it."),
         "ask": ("Ask before edits", "Ultron asks before each change and each command."),
         "edits": ("Edit freely", "Ultron changes files in this folder without asking. You review them afterwards, and can go back. Commands still ask.")}
READ_MOST = 400                                  # lines at once
TINY = 2500                                      # bytes: a whole project this small goes with the question

HOW = {
    "plan": "You are planning. Look at the code you need, then call make_plan once with short steps that can each be checked. Don't write the code yet. "
            "After make_plan, stop: the user will read the plan and may change it.",
    "ask": "",
    "edits": ""}


@dataclass
class Session:
    """What is kept with the chat."""
    folder: str
    main: str = ""                               # the folder this is a copy of, when it is one
    mode: str = "ask"
    net: bool = False                            # commands may use the internet
    base: str = ""                               # the checkpoint the review compares with
    points: dict[str, str] = field(default_factory=dict)          # message -> the checkpoint just before it
    plan: list[dict] = field(default_factory=list)                # {"text", "state": todo | doing | done | skipped}
    agreed: bool = False
    comments: list[dict] = field(default_factory=list)            # {"file", "line", "code", "text"}
    then: str = "ask"                            # the mode to go on in when a plan is approved
    clean: bool = True                           # nothing of Ultron's is waiting for review
    redo: str = ""                               # how it was just before the last rewind
    after: str = ""                              # a command to run after files were edited, such as a formatter

    def dump(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def load(cls, text: str) -> "Session | None":
        try:
            d = json.loads(text or "")
            return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        except (ValueError, TypeError):
            return None

    def words(self) -> str:
        """What the model is told about this session."""
        out = [f"You are helping with the code in {self.folder}. Paths are written from the top of that folder. Look before you change: read a file before you "
               "edit it, and keep to the style that is there. Change only what the task needs. After a change, run the tests if there are any, and read what they say. "
               "Finish with one or two sentences about what you changed and how you checked it; if you didn't check it, say so.", HOW[self.mode]]
        names = repo.files(self.folder) if os.path.isdir(self.folder) else []
        out.append(tr("The files here: ") + ", ".join(names) if len(names) <= 40 else tr("There are {names:,} files here. Use list_files or search_code.", names=len(names)))
        out.append(self._small(names))
        if self.plan and self.mode != "plan":
            out.append(tr("The plan the user agreed to. Work through it in order, and call plan_step when you begin and finish each step:\n") +
                       "\n".join(f"{n}. [{s['state']}] {s['text']}" for n, s in enumerate(self.plan, 1)))
        if self.mode != "plan":
            out.append(tr("Only a tool changes a file: call edit_file or write_file. Saying what should change does nothing."))
        return "\n\n".join(x for x in out if x)


    def _small(self, names: list[str]) -> str:
        """All of a tiny project at once. A small AI often doesn't think of opening the file that matters."""
        from .approve import touchy
        out, left = [], TINY
        if len(names) > 8:
            return ""
        for n in names:
            p = os.path.join(self.folder, n)
            if touchy(p) or n.rsplit("/", 1)[-1].startswith(".") or n.endswith((".pem", ".key")) or os.path.islink(p) or not os.path.isfile(p):
                continue
            if os.path.getsize(p) > left:
                return ""
            with open(p, "rb") as f:
                b = f.read(left + 1)
            if b"\0" in b:
                continue
            left -= len(b)
            out.append(f"--- {n}\n{b.decode('utf-8', 'replace').rstrip()}")
        return "What is in them now:\n" + "\n".join(out) if out else ""


def outside(folder: str) -> str | None:
    """Why this folder can't be opened as a code folder, if it can't."""
    p, home = os.path.realpath(folder), os.path.realpath(os.path.expanduser("~"))
    from .approve import touchy
    if not os.path.isdir(p):
        return "That folder isn't there any more."
    if p in ("/", home, os.path.dirname(home)) or touchy(p) or p.split("/")[1] in ("etc", "usr", "boot", "dev", "proc", "sys", "root", "var", "bin", "lib"):
        return "Choose the folder of one project, not your whole home folder or a system folder."
    if not os.access(p, os.W_OK):
        return "You can't write in that folder."
    return None


def swap(text: str, old: str, new: str, every: bool = False) -> str:
    """Put `new` where `old` is. Forgives what models get wrong most: line ends and the spaces at the edges of lines."""
    if not old:
        raise ToolError("Give the text to replace in old. To make a new file, use write_file.")
    if old == new:
        raise ToolError("old and new are the same.")
    crlf = "\r\n" in text
    t, old, new = text.replace("\r\n", "\n"), old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    n = t.count(old)
    if n > 1 and not every:
        raise ToolError(f"That text is there {n} times. Give more lines around it, so that it is clear which one.")
    if n:
        t = t.replace(old, new)
    else:
        rows, want = t.split("\n"), old.strip("\n").split("\n")
        for tidy in (str.rstrip, str.strip):
            w = [tidy(x) for x in want]
            at = [i for i in range(len(rows) - len(w) + 1) if [tidy(x) for x in rows[i:i + len(w)]] == w]
            if at:
                break
        if len(at) != 1:
            raise ToolError("That text isn't in the file. Read the file again and copy the lines exactly." if not at else
                            f"That text is there {len(at)} times. Give more lines around it, so that it is clear which one.")
        put, i = new.strip("\n").split("\n"), at[0]
        first = lambda ls: next((x[:len(x) - len(x.lstrip())] for x in ls if x.strip()), "")
        had, got = first(rows[i:i + len(want)]), first(want)
        if had != got:                                        # the model lost the indentation: give every line the difference
            put = [(had + x[len(got):] if x.startswith(got) else had + x.lstrip()) if x.strip() else x for x in put]
        if new.strip("\n") == "":
            put = []
        t = "\n".join(rows[:i] + put + rows[i + len(want):])
    return t.replace("\n", "\r\n") if crlf else t


def fault(name: str, text: str) -> str:
    """A syntax error, in the few kinds that can be checked here in no time."""
    try:
        if name.endswith(".py"):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                ast.parse(text)
        elif name.endswith(".json"):
            json.loads(text)
        elif name.endswith(".toml"):
            import tomllib
            tomllib.loads(text)
    except SyntaxError as e:
        return f"Line {e.lineno}: {e.msg}"
    except (ValueError, RecursionError) as e:
        return str(e)
    return ""


class Coder:
    """The tools of one code session. `s` is shared with the window, which draws and saves it when `changed` is called."""

    def __init__(self, s: Session, changed: Callable[[], None] = lambda: None, heard: Callable[[str, str], None] = lambda kind, v: None,
                 check=shell.shield, before_edit: Callable[[], None] = lambda: None) -> None:
        """heard(kind, value): "began" a command, "text" it says, "ended" a shell.Ran."""
        self.s, self.changed, self.heard, self.check = s, changed, heard, check
        self.top = os.path.realpath(s.folder)
        self.lock = threading.Lock()
        self.index_ = None

    def find(self, name: str, write: bool = False, new: bool = False) -> str:
        name = str(name or "").strip().removeprefix("./")
        if name.startswith(self.top + "/") or name == self.top:
            name = name[len(self.top) + 1:]
        if name.startswith(("/", "~")):
            raise ToolError("That is outside this code folder.")
        p = os.path.realpath(os.path.join(self.top, name or "."))
        rel = os.path.relpath(p, self.top)
        if rel.split("/")[0] == ".." or ".git" in rel.split("/"):
            raise ToolError("That is outside this code folder." if rel.startswith("..") else "Git's own files are left alone.")
        if not new and not os.path.exists(p):
            near = self.index().names(os.path.basename(name), 5)
            raise ToolError(f"There is no {name}." + (" Did you mean: " + ", ".join(near) if near else " Use list_files to see what is there."))
        if write and os.path.isdir(p):
            raise ToolError(f"{name} is a folder.")
        return p

    def index(self) -> index.Index:
        i = index.Index(self.top)                             # each thread its own; opening takes a millisecond
        i.sync()
        return i

    # ---- the tools
    def _list(self, a, _stop) -> str:
        top = os.path.relpath(self.find(a.get("folder") or "."), self.top)
        names = [n for n in repo.files(self.top) if top == "." or n.startswith(top + "/")]
        if a.get("containing"):
            names = [n for n in names if a["containing"].lower() in n.lower()]
        if not names:
            return "There are no files here."
        if len(names) <= 150:
            return "\n".join(names)
        tops: dict[str, int] = {}
        for n in names:
            rest = n if top == "." else n[len(top) + 1:]
            k = rest.split("/")[0] + ("/" if "/" in rest else "")
            tops[k] = tops.get(k, 0) + 1
        return f"{len(names)} files. Look in one folder at a time:\n" + "\n".join(f"{k} ({v} files)" if k.endswith("/") else k for k, v in list(tops.items())[:200])

    def _text(self, p: str) -> str:
        if os.path.isdir(p):
            raise ToolError("That is a folder. Use list_files.")
        if os.path.getsize(p) > 5_000_000:
            raise ToolError("This file is too big to read.")
        with open(p, "rb") as f:
            b = f.read()
        if b"\0" in b:
            raise ToolError("This file isn't text.")
        return b.decode("utf-8", "surrogateescape")

    def _read(self, a, _stop) -> str:
        rows = self._text(self.find(a["path"])).split("\n")
        first = max(a.get("from_line") or 1, 1)
        last = min(first + min(a.get("lines") or READ_MOST, READ_MOST) - 1, len(rows))
        if first > len(rows):
            raise ToolError(f"The file has {len(rows)} lines.")
        head = f"[lines {first} to {last} of {len(rows)}]\n" if first > 1 or last < len(rows) else ""
        return (head + "\n".join(rows[first - 1:last])).encode("utf-8", "replace").decode()

    def _search(self, a, _stop) -> str:
        i = self.index()
        sym = [f"{f.name}:{f.line}: {f.text}" for f in i.symbol(a["words"].strip().removesuffix("()"), 8)] if re.fullmatch(r"[\w.$]+(\(\))?", a["words"].strip()) else []
        hits = [f"{f.name}:{f.line}:\n{f.text}" for f in i.search(a["words"])]
        i.close()
        return ("Defined here:\n" + "\n".join(sym) + "\n\n" if sym else "") + ("\n\n".join(hits) if hits else "" if sym else "Nothing found. Try one word, or part of a name.")

    def _save(self, name: str, p: str, text: str) -> str:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        mode = os.stat(p).st_mode & 0o777 if os.path.exists(p) else None
        tmp = f"{p}.ultron-{os.getpid()}"
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, p)
        words = f"Saved {name}."
        if self.s.after:
            r = shell.run(self.top, self.s.after.replace("{file}", "'" + os.path.relpath(p, self.top).replace("'", "'\\''") + "'"), seconds=60)
            words += f" Then `{self.s.after}` ran" + ("." if r.ok else f" and failed:\n{r.words()[-1500:]}")
        bad = fault(name, self._text(p)) if os.path.exists(p) else ""
        self.changed()
        return words + (f"\nBut it has a mistake now. {bad}. Fix it." if bad else "")

    def _edit(self, a, _stop) -> str:
        p = self.find(a["path"], True)
        return self._save(a["path"], p, swap(self._text(p), a["old"], a["new"], bool(a.get("every"))))

    def _write(self, a, _stop) -> str:
        return self._save(a["path"], self.find(a["path"], True, True), a["text"])

    def _delete(self, a, _stop) -> str:
        p = self.find(a["path"], True)
        os.unlink(p)
        self.changed()
        return f"Deleted {a['path']}. The user can still get it back."

    def run(self, command: str, stop=None, by: str = "Ultron") -> shell.Ran:
        """Also used by the terminal panel, where the user types."""
        self.heard("began", (command, by))
        r = shell.run(self.top, command, stop, self.s.net, lambda t: self.heard("text", t), check=self.check if self.s.net else None)
        r.by = by
        self.heard("ended", r)
        self.changed()
        return r

    def _command(self, a, stop) -> str:
        r = self.run(a["command"], stop)
        if not r.ok:
            raise ToolError(r.words())
        return r.words()

    def _plan(self, a, _stop) -> str:
        steps = [" ".join(str(x.get("text") or x.get("step") or "") if isinstance(x, dict) else str(x) for x in [s]).strip() for s in a["steps"]]
        steps = [re.sub(r"^\s*(?:\d+[.)]|[-*])\s+", "", s)[:300] for s in steps if s][:20]
        if not steps:
            raise ToolError("Give at least one step.")
        self.s.plan, self.s.agreed = [{"text": s, "state": "todo"} for s in steps], self.s.mode != "plan"
        self.changed()
        return "The user sees the plan now. Stop here and wait for them." if self.s.mode == "plan" else "The plan is shown. Go on with step 1."

    def _step(self, a, _stop) -> str:
        n = a["number"]
        if not 1 <= n <= len(self.s.plan):
            raise ToolError(f"The plan has {len(self.s.plan)} steps.")
        self.s.plan[n - 1]["state"] = a["state"]
        self.changed()
        left = [i for i, s in enumerate(self.s.plan, 1) if s["state"] in ("todo", "doing")]
        return f"Noted. Next is step {left[0]}: {self.s.plan[left[0] - 1]['text']}" if left else "Every step is done. Tell the user what you did."

    def _shown_edit(self, a) -> str:
        """The change as the card shows it."""
        import difflib
        try:
            p = self.find(a["path"], True, "text" in a)
            was = self._text(p) if os.path.exists(p) else ""
            now = a["text"] if "text" in a else swap(was, a["old"], a["new"], bool(a.get("every")))
        except (ToolError, OSError) as e:
            return f"This won't work: {e}"
        rows = list(difflib.unified_diff(was.split("\n"), now.split("\n"), n=2, lineterm=""))[2:]
        return "\n".join(r.rstrip("\r") for r in rows).encode("utf-8", "replace").decode() or "Nothing would change."

    def tools(self, extra: list[Tool] = (), few: bool = False) -> list[Tool]:
        """few: for an AI with little room, which also chooses better from a short list."""
        free = lambda _a: self.s.mode != "edits"
        path = ("string", "the file, from the top of the folder")
        look = [
            Tool("list_files", "List the files in the code folder.", _obj([], folder=("string", "only in this folder"), containing=("string", "only names with this in them")),
                 self._list, "List files", title=lambda a: tr("Look in {x}", x=a.get('folder') or 'the folder')),
            Tool("read_file", f"Read a file, up to {READ_MOST} lines at a time.", _obj(["path"], path=path, from_line=("integer", "first line"), lines=("integer", "how many")),
                 self._read, "Read a file", title=lambda a: tr("Read {a}", a=a['path'])),
            Tool("search_code", "Find words, or where a function or class is defined.", _obj(["words"], words=("string", "a name or a few words")),
                 self._search, "Search the code", title=lambda a: tr("Search for “{a_words}”", a_words=a['words']))]
        plan = Tool("make_plan", "Show the user a plan: short numbered steps.", _obj(["steps"], steps=({"type": "array", "items": {"type": "string"}}, "the steps, in order")),
                    self._plan, "Write a plan", title=lambda a: tr("Write a plan with {a_steps} steps", a_steps=len(a['steps'])))
        if self.s.mode == "plan":
            return [*look, plan, *([] if few else extra)]
        change = [
            Tool("edit_file", "Replace a piece of a file. Copy old exactly from the file, with enough lines to be the only match.",
                 _obj(["path", "old", "new"], path=path, old=("string", "the lines that are there now"), new=("string", "what to put there"), every=("boolean", "replace every match")),
                 self._edit, "Edit a file", "change", free, True, lambda a: tr("Edit {a}", a=a['path']), self._shown_edit, changes=lambda a: self.find(a["path"], True)),
            Tool("write_file", "Write a whole file: a new one, or a small one again.", _obj(["path", "text"], path=path, text=("string", "everything in it")),
                 self._write, "Write a file", "change", free, True, lambda a: tr("Write {a}", a=a['path']), self._shown_edit, changes=lambda a: self.find(a["path"], True, True)),
            Tool("delete_file", "Delete a file.", _obj(["path"], path=path), self._delete, "Delete a file", "change", free, False, lambda a: tr("Delete {a}", a=a['path']),
                 changes=lambda a: self.find(a["path"], True)),
            Tool("run_command", "Run a shell command in the code folder: tests, builds, programs. It has no internet unless the user turned it on.",
                 _obj(["command"], command=("string", "the command")), self._command, "Run a command", "run", True, True,
                 lambda a: "Run a command" + (" with internet" if self.s.net else ""), lambda a: a["command"],
                 "It runs in a closed box: only this folder" + (", but WITH internet. What it downloads is checked by Future Shield when it ends." if self.s.net else ", no internet."))]
        step = [Tool("plan_step", "Mark a step of the plan.", _obj(["number", "state"], number=("integer", "its number"), state=({"type": "string", "enum": ["doing", "done", "skipped"]}, "how it is")),
                     self._step, "Tick off a step", title=lambda a: tr("Step {a_number}: {a_state}", a_number=a['number'], a_state=a['state']))]
        if few:
            return [t for t in (*look, *change, *step) if t.name != "delete_file" and (t.name != "plan_step" or self.s.plan)]
        return [*look, *change, plan, *step, *extra]


def extras(place: builtin.Place, off: set[str]) -> list[Tool]:
    """The built-in tools that are also useful while coding."""
    return [t for t in builtin.tools(place) if t.name in ("read_web_page", "read_clipboard", "write_clipboard", "system_info") and f"tool:{t.name}" not in off]


def review_words(comments: list[dict]) -> str:
    """The user's remarks on lines, as a message."""
    return "Please change these things in what you did:\n\n" + "\n\n".join(
        f"{c['file']}, line {c['line']}" + (f"\n```\n{c['code']}\n```" if c["code"].strip() else "") + f"\n{c['text']}" for c in comments)
