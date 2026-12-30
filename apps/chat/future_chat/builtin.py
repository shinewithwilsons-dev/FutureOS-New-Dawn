# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The tools that come with Ultron Chat. Each has its own switch, and anything that changes, sends or opens asks first.

None of them has a shell, runs as root, or reaches outside this chat's folder and its project's folder.
"""
from __future__ import annotations

import html
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import approve, create, readers
from future_lang import tr

LOOK_AT_MOST = 40_000                            # characters from one tool


class ToolError(Exception):
    """Told to the model, in words it can act on."""


@dataclass
class Tool:
    name: str
    about: str                                   # for the model
    schema: dict
    run: Callable[[dict, threading.Event], str]
    label: str = ""                              # for the user
    kind: str = "look"                           # look | change | run | other
    asks: bool | Callable[[dict], bool] = False
    may_always: bool = False                     # "always for this chat" is offered
    title: Callable[[dict], str] | None = None
    detail: Callable[[dict], str] | None = None
    warning: str = ""
    group: str = ""                              # what its switch is called in the settings
    source: str = "FutureOS New Dawn"
    changes: Callable[[dict], str] | None = None      # the file it would change, for Undo


@dataclass
class Place:
    """What the tools of one chat may touch."""
    folder: Callable[[], str]                    # this chat's own folder, made when first needed
    project: str | None = None
    project_id: int | None = None
    on_screen: Callable = lambda fn: fn()        # runs something in the window's thread, and waits
    launch: Callable[[list[str]], None] | None = None

    def find(self, name: str, new: bool = False) -> str:
        """A path in the chat's folder, or in the project when it starts with project/."""
        name = str(name or "").strip()
        top, rest = self.folder(), name
        if self.project and re.match(r"/?project(/|$)", name):
            top, rest = self.project, re.sub(r"^/?project/?", "", name)
        for full in (self.folder(), self.project):            # some models write the whole path
            if full and (name == full or name.startswith(full + "/")):
                top, rest = full, name[len(full) + 1:]
        p = os.path.realpath(os.path.join(os.path.realpath(top), rest.lstrip("/") or "."))
        if not approve.inside(p, os.path.realpath(top)) or approve.touchy(p):
            raise ToolError("That is outside the folders this chat may use. Use a name from list_files.")
        if not new and not os.path.exists(p):
            raise ToolError(f"There is no {name}. Use list_files to see what is there.")
        return p


def _obj(need: list[str], **props) -> dict:
    return {"type": "object", "properties": {k: {"type": t, "description": d} if isinstance(t, str) else {**t, "description": d}
                                             for k, (t, d) in props.items()}, "required": need}


# ---------------------------------------------------------------- the web
def _public(host: str, port: int) -> str:
    """An address of this name that is on the open internet, and not this PC or the home network."""
    try:
        found = {x[4][0] for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as e:
        raise ToolError(f"{host} can't be found. The PC may be offline.") from e
    for a in found:
        ip = ipaddress.ip_address(a.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise ToolError("That address is on this PC or your own network, which Ultron may not visit.")
    return sorted(found, key=lambda a: ":" in a)[0]


def fetch(url: str, stop: threading.Event, most: int = 3_000_000, public=_public) -> tuple[str, str, bytes]:
    """Read one public page. Returns where it ended up, what kind it is and the bytes."""
    for _hop in range(5):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            raise ToolError("Give a full web address, like https://example.org/page.")
        port = u.port or (443 if u.scheme == "https" else 80)
        ip = public(u.hostname, port)
        conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, port, timeout=20)
        try:                                                  # connect to the address that was checked, not to a second answer
            sock = socket.create_connection((ip, port), 15)
            conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname) if u.scheme == "https" else sock
            conn.request("GET", urllib.parse.quote(u.path or "/", safe="/%:@!$&'()*+,;=~-._") + ("?" + urllib.parse.quote(u.query, safe="/%:@!$&'()*+,;=~-._?") if u.query else ""),
                         headers={"User-Agent": "UltronChat/0.1", "Accept": "text/html,text/plain,application/json,application/pdf;q=0.8,*/*;q=0.1",
                                  "Accept-Language": "en", "Accept-Encoding": "identity"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urllib.parse.urljoin(url, r.getheader("Location"))
                continue
            if r.status != 200:
                raise ToolError(f"The site answered with error {r.status}.")
            data = b""
            while len(data) < most and (part := r.read(65536)):
                data += part
                if stop.is_set():
                    raise ToolError("Stopped.")
            return url, (r.getheader("Content-Type") or "").split(";")[0].strip().lower(), data
        except (OSError, http.client.HTTPException) as e:
            raise ToolError(f"The page couldn't be read: {e}") from e
        finally:
            conn.close()
    raise ToolError("The site kept sending Ultron to other pages.")


def page_text(kind: str, data: bytes) -> str:
    if kind == "application/pdf" or data[:5] == b"%PDF-":
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(data)
            f.flush()
            try:
                return readers.text_of(f.name)
            except readers.CantRead as e:
                raise ToolError(str(e)) from e
    if not (kind.startswith("text/") or "json" in kind or "xml" in kind or not kind):
        raise ToolError(f"This isn't a page with words ({kind}).")
    m = re.search(rb"charset=[\"']?([\w-]+)", data[:3000])
    try:
        text = data.decode(m[1].decode() if m else "utf-8", "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    if "html" in kind or re.match(r"\s*<(!doctype|html)", text, re.I):
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        text = re.sub(r"(?is)<(script|style|noscript|svg|head|nav|footer|template)\b.*?</\1\s*>", " ", text)
        text = re.sub(r"(?i)<(br|/p|/div|/li|/tr|/h\d|/table|/section|/article)\b[^>]*>", "\n", text)
        text = html.unescape(re.sub(r"(?s)<!--.*?-->|<[^>]+>", " ", text))
        text = "\n".join(x for x in (" ".join(line.split()) for line in text.split("\n")) if x)
        if title:
            text = html.unescape(" ".join(title[1].split())) + "\n\n" + text
    return text.strip()


def wikipedia(query: str, stop: threading.Event) -> str:
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query[:300], "srlimit": 6, "format": "json", "utf8": 1})
    _url, _kind, data = fetch("https://en.wikipedia.org/w/api.php?" + q, stop)
    try:
        found = json.loads(data)["query"]["search"]
    except (ValueError, KeyError, TypeError) as e:
        raise ToolError("Wikipedia's answer made no sense.") from e
    return "\n\n".join(f"{x['title']}\nhttps://en.wikipedia.org/wiki/{urllib.parse.quote(x['title'].replace(' ', '_'))}\n" +
                       html.unescape(re.sub(r"<[^>]+>", "", x.get("snippet", ""))) for x in found) or "Nothing was found."


# ---------------------------------------------------------------- apps and documents
APPS = {"future-write": ("Future Write", ".mydoc .docx .odt .rtf"), "future-sheets": ("Future Sheets", ".mysheet .xlsx .ods .csv"),
        "future-slides": ("Future Slides", ".myslides .pptx .odp"), "future-pdf": ("Future PDF", ".pdf"),
        "future-photo": ("Future Photo", ".png .jpg .jpeg .webp .bmp .tif .tiff"), "future-vector": ("Future Vector", ".svg"),
        "future-music": ("Future Music", ".mp3 .flac .ogg .opus .m4a .wav"), "future-cut": ("Future Cut", ".mp4 .mkv .webm .mov"),
        "future-archive-gui": ("Future Archive", ".zip .7z .tar .gz .xz .zst"), "future-notes": ("Future Notes", ".mynotes"),
        "kate": ("Kate", ".txt .md .py .json .css .js .html .xml .toml .yaml .yml .ini .log")}


def app_for(path: str) -> tuple[str, str]:
    end = Path(path).suffix.lower()
    for exe, (name, ends) in APPS.items():
        if end and end in ends.split():
            return exe, name
    raise ToolError(f"No Future app opens {end or 'this kind of'} files.")


OFFICE = r"""
import json, sys
d = json.load(sys.stdin)
if d["what"] == "doc":
    from future_office import mydoc
    mydoc.save(d["to"], mydoc.MyDoc(html=d["html"], meta={"title": d["title"], "words": d["words"]}))
else:
    from future_office import workbook
    b = workbook.Workbook()
    for r, row in enumerate(d["rows"]):
        for c, v in enumerate(row):
            if v is not None and v != "":
                b.set_raw(0, r, c, str(v))
    (b.save_xlsx if d["to"].endswith(".xlsx") else b.save)(__import__("pathlib").Path(d["to"]))
"""


def _office(d: dict) -> None:
    r = subprocess.run([create.PYTHON, "-I", "-c", OFFICE], input=json.dumps(d), capture_output=True, text=True, timeout=60,
                       env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/"), "QT_QPA_PLATFORM": "offscreen", "LANG": "C.UTF-8"})
    if r.returncode:
        raise ToolError("The file couldn't be made: " + (r.stderr.strip().splitlines() or ["Future Office isn't installed"])[-1])


def _name(args: dict, ends: tuple[str, ...]) -> str:
    n = str(args.get("name") or "").strip()
    if not n.lower().endswith(ends):
        n += ends[0]
    return n


def tools(place: Place) -> list[Tool]:
    short = approve.short

    def new(name: str) -> str:
        return place.find(name, new=True)

    def list_files(a, _stop):
        out = []
        for label, top in (("", place.folder()), ("project/", place.project)):
            if top and os.path.isdir(top):
                for n, (_t, size) in sorted(create.listing(top).items())[:300]:
                    out.append(tr("{label}{n} ({size:,} bytes)", label=label, n=n, size=size))
        return "\n".join(out) or "There are no files yet."

    def read_file(a, _stop):
        p = place.find(a["path"])
        if os.path.isdir(p):
            return "\n".join(sorted(os.listdir(p))[:300])
        try:
            text = readers.text_of(p)
        except readers.CantRead as e:
            raise ToolError(str(e)) from e
        start = max(int(a.get("from_line") or 1), 1)
        return "\n".join(text.split("\n")[start - 1:]) if start > 1 else text

    def write_file(a, _stop):
        p = new(a["path"])
        if Path(p).suffix.lower() not in create.ALLOWED:
            raise ToolError("Only text files can be written: " + " ".join(sorted(create.ALLOWED)))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        Path(p).write_text(a["text"], encoding="utf-8")
        return f"Saved {len(a['text']):,} characters in {os.path.basename(p)}."

    def run_python(a, stop):
        folder = place.folder()
        create.write(folder, [create.File("main.py", a["code"])])
        r = create.run(folder, "main.py", stop, read=place.project)
        if not r.ok:
            raise ToolError(r.words())
        return r.words()

    def search_documents(a, _stop):
        if place.project_id is None:
            raise ToolError("This chat isn't in a project, so there are no documents to search.")
        from .knowledge import Knowledge
        k = Knowledge()
        try:
            got = k.search(place.project_id, a["words"], 3000, most=6)
        finally:
            k.close()
        return "\n\n".join(f"[{x['file']}, {x['where']}]\n{x['text']}" for x in got) or "Nothing in the documents matches these words."

    def system_info(_a, _stop):
        from future_orb import sysinfo
        rows = [(k, v) for k, v in sysinfo.about() if k != "Name"]
        mem = dict(re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)", sysinfo.read("/proc/meminfo"), re.M))
        if len(mem) == 2:
            rows.append(("Memory", f"{int(mem['MemAvailable']) / 1048576:.1f} GB free of {int(mem['MemTotal']) / 1048576:.1f} GB"))
        rows += [("Disk " + d.name, f"{sysinfo.size(d.free)} free of {sysinfo.size(d.total)}") for d in sysinfo.drives()]
        c = sysinfo.cooling()
        rows += [("Fan " + n, v) for n, v in c.fans] + [("Temperature " + n, f"{t} °C" + (f" ({w})" if w else "")) for n, t, w in c.heat]
        rows += [("On for", sysinfo.uptime()), ("Battery", sysinfo.battery())]
        return "\n".join(f"{k}: {v}" for k, v in rows if v)

    def scan_file(a, _stop):
        from future_shield import filecheck
        p = place.find(a["path"])
        if os.path.isdir(p):
            raise ToolError("Give one file, not a folder.")
        r = filecheck.check(p)
        state = {filecheck.CLEAN: "Future Shield found no threats.", filecheck.THREAT: "THREAT FOUND. Tell the user not to open it, and to use Future Shield to remove it."}
        return f"{state.get(r.state) or 'NOT fully checked: say so. ' + (filecheck.sentence(r.state) or '')} ({r.detail})"

    def open_file(a, _stop):
        p = place.find(a["path"])
        exe, name = app_for(p)
        if not shutil.which(exe):
            raise ToolError(f"{name} isn't installed.")
        place.launch([exe, p])
        return f"Opened in {name}."

    def read_clipboard(_a, _stop):
        from PySide6.QtGui import QGuiApplication
        return place.on_screen(lambda: QGuiApplication.clipboard().text()) or "The clipboard has no text."

    def write_clipboard(a, _stop):
        from PySide6.QtGui import QGuiApplication
        place.on_screen(lambda: QGuiApplication.clipboard().setText(a["text"]))
        return "Copied."

    def make_document(a, _stop):
        n = _name(a, (".mydoc", ".pdf"))
        p = new(n)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        title = Path(n).stem
        if p.lower().endswith(".pdf"):
            from . import export
            place.on_screen(lambda: export.text_pdf(title, a["markdown"], p))
        else:
            from . import export
            _office({"what": "doc", "to": p, "title": title, "words": len(a["markdown"].split()),
                     "html": place.on_screen(lambda: export.plain_html(a["markdown"]))})
        return f"Made {os.path.basename(p)}."

    def make_sheet(a, _stop):
        p = new(_name(a, (".mysheet", ".xlsx")))
        rows = a["rows"]
        if not all(isinstance(r, list) for r in rows) or len(rows) > 20000 or any(len(r) > 500 for r in rows):
            raise ToolError("rows has to be a list of rows, each a list of values.")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        _office({"what": "sheet", "to": p, "rows": rows})
        return f"Made {os.path.basename(p)} with {len(rows)} rows."

    text = {"type": "string"}
    out = [
        Tool("list_files", "List the files in this chat's folder and in the project.", _obj([]), list_files, "Look at which files are there", group="Files"),
        Tool("read_file", "Read a file: text, code, PDF, Office and Future Office files. Give the name as list_files shows it.",
             _obj(["path"], path=("string", "file name"), from_line=("integer", "start at this line")), read_file, "Read files", group="Files",
             title=lambda a: tr("Read {a_get}", a_get=a.get('path', ''))),
        Tool("write_file", "Write a text file. The whole file is replaced.", _obj(["path", "text"], path=("string", "file name"), text=("string", "the whole file")),
             write_file, "Write files", "change", True, True, lambda a: tr("Write {short_new_a}", short_new_a=short(new(a['path']))), lambda a: a["text"], group="Files",
             changes=lambda a: new(a["path"])),
        Tool("run_python", "Run Python in a closed box: no internet, 60 seconds. numpy, scipy, Pillow, matplotlib, openpyxl and reportlab are there. "
             "The project's files are in /project. Use print() to see results.", _obj(["code"], code=("string", "the program")), run_python, "Run Python in a closed box",
             "run", True, True, lambda _a: "Run a Python program", lambda a: a["code"], "It runs in a closed box: no internet, and only this chat's folder.",
             "Closed box"),
        Tool("search_documents", "Search the project's documents for passages with these words.", _obj(["words"], words=("string", "words to look for")),
             search_documents, "Search the project's documents", title=lambda a: tr("Search the documents for “{a_get_words}”", a_get_words=a.get('words', '')), group="Documents"),
        Tool("system_info", "Facts about this PC: system, processor, memory, disks, fans and temperatures.", _obj([]), system_info,
             "Read facts about this PC, such as memory and temperatures", title=lambda _a: "Look at this PC's facts", group="This PC"),
        Tool("scan_file", "Have Future Shield check one file for viruses.", _obj(["path"], path=("string", "file name")), scan_file,
             "Have Future Shield check a file", title=lambda a: tr("Check {a_get} with Future Shield", a_get=a.get('path', '')), group="Future Shield"),
        Tool("open_file", "Open a file for the user in the Future app for its kind.", _obj(["path"], path=("string", "file name")), open_file,
             "Open a file in a Future app", "other", True, False, lambda a: tr("Open {a_get} in {x}", a_get=a.get('path', ''), x=app_for(place.find(a['path']))[1]), group="Future apps"),
        Tool("make_document", "Make a document from Markdown: a .mydoc for Future Write, or a .pdf.",
             _obj(["name", "markdown"], name=("string", "file name ending in .mydoc or .pdf"), markdown=("string", "the text, as Markdown")), make_document,
             "Make documents and PDFs", "change", True, True, lambda a: tr("Make {name_a_mydoc_pdf}", name_a_mydoc_pdf=_name(a, ('.mydoc', '.pdf'))), lambda a: a["markdown"], group="Future Office",
             changes=lambda a: new(_name(a, (".mydoc", ".pdf")))),
        Tool("make_sheet", "Make a spreadsheet: a .mysheet for Future Sheets, or .xlsx. A value that starts with = is a formula.",
             _obj(["name", "rows"], name=("string", "file name ending in .mysheet or .xlsx"),
                  rows=({"type": "array", "items": {"type": "array", "items": {"type": ["string", "number", "null"]}}}, "rows of values, the first with headings")),
             make_sheet, "Make spreadsheets", "change", True, True, lambda a: tr("Make {x}", x=_name(a, ('.mysheet', '.xlsx'))),
             lambda a: "\n".join(" | ".join("" if v is None else str(v) for v in r) for r in a["rows"][:200]), group="Future Office",
             changes=lambda a: new(_name(a, (".mysheet", ".xlsx")))),
        Tool("read_clipboard", "Read what the user last copied.", _obj([]), read_clipboard, "Read the clipboard", "other", True, False,
             lambda _a: "Read what you last copied", warning="It may hold something private, such as a password.", group="Clipboard"),
        Tool("write_clipboard", "Put text on the clipboard for the user to paste.", _obj(["text"], text=("string", "the text")), write_clipboard,
             "Copy text for you", "other", True, True, lambda _a: "Copy this for you to paste", lambda a: a["text"], "It replaces what is on the clipboard now.", "Clipboard"),
        Tool("read_web_page", "Read one public web page or PDF by its full address.", _obj(["url"], url=("string", "https://…")),
             lambda a, stop: (lambda r: f"{r[0]}\n\n{page_text(r[1], r[2])}")(fetch(a["url"], stop)), "Read a web page", "other", True, False,
             lambda a: tr("Read a page on {x}", x=urllib.parse.urlsplit(str(a.get('url', ''))).hostname or 'the web'), lambda a: str(a.get("url", "")),
             "The site will see this whole address and your internet address. Nothing else is sent.", "The web"),
        Tool("search_wikipedia", "Search Wikipedia. Returns titles, addresses and a line of each.", _obj(["words"], words=("string", "what to look for")),
             lambda a, stop: wikipedia(a["words"], stop), "Search Wikipedia", "other", True, True, lambda a: tr("Search Wikipedia for “{a_get_words}”", a_get_words=a.get('words', '')),
             warning="These words are sent to Wikipedia.", group="The web"),
    ]
    del text
    return out
