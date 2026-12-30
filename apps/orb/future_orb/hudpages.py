# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The command screen's inner screens: System, Antivirus and AI tasks."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from . import aiconfig, sysinfo, voiceconf
from .tasks import DONE, FAILED, RUNNING, STOPPED
from future_lang import tr

try:
    from future_shield import checks, privileged, scanner, tools
except ImportError:                      # Future Shield isn't installed: the page says so
    checks = privileged = scanner = tools = None


def unchecked(too_big: int, partly: int) -> str:
    """Shield's own words for files its scanner could not (fully) check, or "" if there were none."""
    if not (too_big or partly):
        return ""
    from future_shield.app import too_big_text
    return too_big_text(too_big, partly)


COOL_EVERY = 5               # seconds between looks at the fans: each one starts a program
RED, BLUE, PALE, GREEN, AMBER = "#ff3b30", "#55c8ff", "#d6f1ff", "#3ddbb4", "#ffb547"


class Background(QObject):
    """Runs fn off the main thread and hands back what it returned, or the exception."""
    done = Signal(object)
    step = Signal(object, str)

    def start(self, fn, then) -> "Background":
        self._then = then
        self.done.connect(self._deliver)                    # a method of ours, so it runs on the main thread

        def work() -> None:
            try:
                out = fn()
            except Exception as exc:
                out = exc
            try:
                self.done.emit(out)
            except RuntimeError:
                pass                     # the screen was closed meanwhile
        threading.Thread(target=work, daemon=True).start()
        return self

    def _deliver(self, out) -> None:
        self._then(out)


def text(words: str = "", name: str = "") -> QLabel:
    w = QLabel(tr(words))
    w.setObjectName(name)
    w.setWordWrap(True)
    w.setTextFormat(Qt.PlainText)
    return w


def button(words: str, fn, name: str = "") -> QPushButton:
    b = QPushButton(tr(words))
    b.setObjectName(name)
    b.clicked.connect(lambda: fn())
    return b


def box(title: str) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("box")
    v = QVBoxLayout(f)
    v.addWidget(text(title, "head"))
    return f, v


def table(*heads: str, stretch: int = 0) -> QTableWidget:
    t = QTableWidget(0, len(heads))
    t.setHorizontalHeaderLabels(tr(heads))
    t.verticalHeader().hide()
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    t.horizontalHeader().setHighlightSections(False)
    t.setShowGrid(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    return t


def fill(t: QTableWidget, rows: list[tuple], keys: list | None = None, colours: list | None = None) -> None:
    """Refill a table, keeping the selected row selected even if it has moved."""
    picked = selected(t)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            it = QTableWidgetItem(str(value))
            it.setToolTip(str(value))
            if colours and colours[r]:
                it.setForeground(QColor(colours[r]))
            if c == 0 and keys:
                it.setData(Qt.UserRole, keys[r])
            t.setItem(r, c, it)
    row = keys.index(picked) if keys and picked in keys else -1
    if row >= 0:
        t.selectRow(row)
    else:
        t.clearSelection()


def selected(t: QTableWidget):
    rows = t.selectionModel().selectedRows()
    return t.item(rows[0].row(), 0).data(Qt.UserRole) if rows else None


def ago(when: float) -> str:
    s = max(0, time.time() - when)
    if s < 90:
        return tr("just now")
    for unit, n in (("minute", 60), ("hour", 3600), ("day", 86400)):
        if s < n * (60 if unit == "minute" else 24 if unit == "hour" else 10 ** 6):
            k = int(s // n)
            return (tr("{k} minute{s_if} ago", k=k, s_if="s" if k != 1 else "") if unit == "minute" else
                    tr("{k} hour{s_if} ago", k=k, s_if="s" if k != 1 else "") if unit == "hour" else
                    tr("{k} day{s_if} ago", k=k, s_if="s" if k != 1 else ""))
    return ""


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


# =========================================================================================== System
class SystemPage(QWidget):
    title = "SYSTEM"

    def __init__(self, hud) -> None:
        super().__init__()
        self.hud = hud
        grid = QGridLayout(self)
        f, v = box("THIS COMPUTER")
        self.facts = QGridLayout()
        v.addLayout(self.facts)
        v.addStretch()
        grid.addWidget(f, 0, 0)
        f, v = box("RIGHT NOW")
        self.live = QGridLayout()
        self.bars: dict[str, tuple[QProgressBar, QLabel]] = {}
        for i, name in enumerate(("Processor", "Memory", "Swap")):
            bar, value = QProgressBar(), text()
            bar.setTextVisible(False)
            bar.setAccessibleName(tr(name))
            value.setWordWrap(False)
            self.live.addWidget(text(name, "dim"), i, 0)
            self.live.addWidget(bar, i, 1)
            self.live.addWidget(value, i, 2)
            self.bars[name] = (bar, value)
        self.more = text("", "dim")
        self.live.setColumnStretch(1, 1)
        v.addLayout(self.live)
        v.addWidget(self.more)
        v.addWidget(text("DRIVES", "head"))
        self.drives = table("Drive", "Used", "Free", "Size")
        v.addWidget(self.drives)
        grid.addWidget(f, 1, 0)
        f, v = box("FANS AND TEMPERATURES")
        self.hottest = text("Looking…", "big")
        v.addWidget(self.hottest)
        self.cool = table("Part", "Now")
        self.cool.setAccessibleName(tr("Fans and temperatures"))
        v.addWidget(self.cool)
        grid.addWidget(f, 0, 1)
        self._cooling, self._cool_next, self._cool_bg = False, 0.0, None
        f, v = box("BUSIEST PROGRAMS")
        self.procs = table("Program", "Processor", "Memory")
        v.addWidget(self.procs)
        row = QHBoxLayout()
        row.addWidget(button("End program", self.end))
        row.addStretch()
        for words, app in (("Hardware", ["future-control", "--page=hardware"]), ("Fans", ["future-control", "--page=fans"]),
                           ("Updates", ["future-control", "--page=updates"]),
                           ("Control Centre", ["future-control"])):
            row.addWidget(button(words, lambda a=app: hud.launch(a)))
        v.addLayout(row)
        grid.addWidget(f, 1, 1)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 6)
        self._about = Background(self).start(sysinfo.about, self._facts)

    def _facts(self, rows) -> None:
        for i, (k, val) in enumerate(rows if isinstance(rows, list) else []):
            self.facts.addWidget(text(k, "dim"), i, 0, Qt.AlignTop)
            self.facts.addWidget(text(val), i, 1)
        self.facts.setColumnStretch(1, 1)

    def _cooled(self, c) -> None:
        self._cooling = False
        if self._cool_bg is not None:
            self._cool_bg.deleteLater()                     # or they pile up while the page stays open
            self._cool_bg = None
        if isinstance(c, Exception):
            return
        name, now, state = c.heat[0] if c.heat else ("", 0, "")
        self.hottest.setText(tr("Hottest: {name}, {now} °C", name=name, now=now) + {"hot": "  Too hot", "warm": "  Warm"}.get(state, "") if c.heat
                             else tr("This PC doesn't share its temperatures."))
        self.hottest.setStyleSheet({"hot": f"color: {RED};", "warm": f"color: {AMBER};"}.get(state, ""))
        rows = list(c.fans) or [("Fans", "This PC doesn't let FutureOS New Dawn read them")]
        fill(self.cool, rows + [(n, f"{t} °C") for n, t, _ in c.heat], None,
             [None] * len(rows) + [{"hot": RED, "warm": AMBER}.get(s, GREEN if i == 0 else None)
                                   for i, (_, _, s) in enumerate(c.heat)])

    def tick(self) -> None:
        if not self._cooling and time.monotonic() >= self._cool_next:
            self._cooling, self._cool_next = True, time.monotonic() + COOL_EVERY
            self._cool_bg = Background(self).start(sysinfo.cooling, self._cooled)
        s = self.hud.sampler.now
        for name, pc, words in (
                ("Processor", s.cpu, f"{s.cpu:.0f} %"),
                ("Memory", s.ram, tr("{x} of {x2}", x=sysinfo.size(s.ram_total - s.ram_free), x2=sysinfo.size(s.ram_total))),
                ("Swap", s.swap, tr("{x} of {x2}", x=sysinfo.size(s.swap_total - s.swap_free), x2=sysinfo.size(s.swap_total))
                 if s.swap_total else "None")):
            self.bars[name][0].setValue(round(pc))
            self.bars[name][1].setText(words)
        t, b = sysinfo.temperature(), sysinfo.battery()
        self.more.setText("   ·   ".join(x for x in (tr("On for {sysinfo_uptime}", sysinfo_uptime=sysinfo.uptime()), f"{t} °C" if t else "",
                                                     tr("Battery {b}", b=b) if b else "") if x))
        fill(self.drives, [(f"{d.name} ({d.mount})", f"{d.percent} %", sysinfo.size(d.free), sysinfo.size(d.total))
                           for d in self.hud.drive_list])
        new = {(p.pid, p.start): p for p in self.hud.sampler.processes(16)}
        if self.pointing():       # don't move a row from under the pointer as it is clicked
            new = {k: new[k] for k in [*(k for k in self.shown if k in new), *(k for k in new if k not in self.shown)]}
        self.shown = new
        fill(self.procs, [(p.name, f"{p.cpu:.0f} %", sysinfo.size(p.memory)) for p in self.shown.values()],
             list(self.shown))

    def pointing(self) -> bool:
        return self.procs.viewport().underMouse()

    def end(self) -> None:
        p = self.shown.get(selected(self.procs))
        if p is None:
            return self.hud.tell(tr("Choose a program in the list first."))
        if not p.mine:
            return self.hud.tell(tr("{name} is part of the system, so it can't be ended here.", name=p.name))
        if self.hud.ask(tr("End {name}? Anything not saved in it will be lost.", name=p.name)):
            if not sysinfo.end_process(p):
                self.hud.tell(tr("{name} has already closed.", name=p.name))
            self.tick()


# =========================================================================================== Antivirus
class SecurityPage(QWidget):
    title = "ANTIVIRUS"

    def __init__(self, hud) -> None:
        super().__init__()
        self.hud, self.job, self.task, self.result = hud, None, None, None
        self._work: list[Background] = []
        v = QVBoxLayout(self)
        self.state = text("Checking your protection…", "big")
        v.addWidget(self.state)
        if checks is None:
            self.state.setText(tr("Future Shield isn't installed on this PC."))
            v.addStretch()
            return
        cols = QHBoxLayout()
        f, left = box("PROTECTION")
        self.grid = QGridLayout()
        left.addLayout(self.grid)
        left.addStretch()
        cols.addWidget(f, 6)
        f, right = box("VIRUS SCAN")
        self.last = text("", "dim")
        self.bar = QProgressBar()
        self.bar.setAccessibleName(tr("Scan progress"))
        self.file = text("", "dim")
        self.file.setWordWrap(False)
        row = QHBoxLayout()
        self.quick = button("Quick scan", lambda: self.scan("quick"), "primary")
        self.full = button("Full scan", lambda: self.scan("full"))
        self.stop_button = button("Stop", self.stop)
        for b in (self.quick, self.full, self.stop_button):
            row.addWidget(b)
        row.addStretch()
        right.addWidget(self.last)
        right.addLayout(row)
        right.addWidget(self.bar)
        right.addWidget(self.file)
        self.threats = table("Threat", "File", stretch=1)
        right.addWidget(self.threats)
        self.vault_button = button("Move all to the Vault", self.to_vault, "primary")
        right.addWidget(self.vault_button)
        right.addWidget(text("RECENT ACTIVITY", "head"))
        self.recent = table("What happened", "When")
        self.recent.horizontalHeader().hide()
        right.addWidget(self.recent)
        row = QHBoxLayout()
        self.vault = text("", "dim")
        row.addWidget(self.vault, 1)
        row.addWidget(button("Open Future Shield", lambda: hud.launch(["future-shield"])))
        right.addLayout(row)
        cols.addWidget(f, 7)
        v.addLayout(cols, 1)
        for w in (self.bar, self.file, self.stop_button, self.threats, self.vault_button):
            w.hide()
        self.refresh()

    def _later(self, fn, then) -> Background:
        b = Background(self)
        self._work = self._work[-8:] + [b]
        return b.start(fn, then)

    def refresh(self) -> None:
        if checks is None:
            return
        self._later(checks.run_all, self._checked)
        self._history()

    def _checked(self, found) -> None:
        if isinstance(found, Exception):
            self.state.setText(tr("The protection check didn't finish."))
            return
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        marks = {checks.GOOD: ("●", GREEN), checks.WARN: ("●", AMBER), checks.BAD: ("●", RED), checks.UNKNOWN: ("○", "#8fa3b8")}
        words = {checks.GOOD: "Good", checks.WARN: "Attention", checks.BAD: "Problem", checks.UNKNOWN: "Not known"}
        for i, s in enumerate(found):
            dot = text(marks[s.level][0])
            dot.setStyleSheet(f"color: {marks[s.level][1]}")
            dot.setAccessibleName(words[s.level])
            dot.setToolTip(words[s.level])
            self.grid.addWidget(dot, i, 0, Qt.AlignTop)
            self.grid.addWidget(text(f"{tr(s.name)}\n{s.message}"), i, 1)
            if s.fix_command:
                self.grid.addWidget(button(s.fix, lambda s=s: self.fix(s)), i, 2, Qt.AlignTop)
        self.grid.setColumnStretch(1, 1)
        self._summary(found)

    def _summary(self, found) -> None:
        bad = [tr(s.name) for s in found if s.level == checks.BAD]
        last = tools.last_scan()
        open_threats = (last or {}).get("unresolved", 0)
        if open_threats:
            words, colour = tr("{open_threats} threat{s_if} to deal with", open_threats=open_threats, s_if='s' if open_threats != 1 else ''), RED
        elif bad:
            words, colour = "Needs your attention: " + ", ".join(bad), RED
        elif any(s.level == checks.WARN for s in found):
            words, colour = "Protected, with something to look at", AMBER
        elif any(s.level == checks.UNKNOWN for s in found):
            words, colour = "Some protection couldn't be checked", AMBER
        else:
            words, colour = "Your PC is protected", GREEN
        self.found = found
        self.state.setText(words)
        self.state.setStyleSheet(f"color: {colour}")
        self.hud.security_state("Needs your attention" if bad and not open_threats else words, colour)

    def fix(self, status) -> None:
        def work():
            import subprocess
            return subprocess.run(["pkexec", *status.fix_command], capture_output=True).returncode
        self.state.setText(f"{tr(status.name)}: {status.fix.lower()}…")

        def after(code) -> None:
            if code == 0:
                tools.log_event("fix", tr("Fixed: {status_name}", status_name=tr(status.name)))
            self.refresh()
        self._later(work, after)

    def _history(self) -> None:
        last = tools.last_scan()
        self.last.setText(tr("Last scan {ago_last_time}: {last_get_files_0:,} files, {x} threats.", ago_last_time=ago(last['time']), last_get_files_0=last.get('files', 0), x=last.get('threats', 0)) if last else tr("No scan has been run yet."))
        big = unchecked(last.get("too_big", 0), last.get("partly", 0)) if last else ""
        if big:
            self.last.setText(f"{self.last.text()} {big}.")
        rows = tools.history(30)[:8]
        fill(self.recent, [(r.get("summary", ""), ago(r.get("time", 0))) for r in rows])
        n = len(privileged.vault_items())
        self.vault.setText(tr("{n} item{s_if_n_1_else} locked in the Vault", n=n, s_if_n_1_else='s' if n != 1 else '') if n else tr("The Vault is empty"))

    # ----- scanning -----
    def scan(self, kind: str) -> None:
        if checks is None or self.job is not None:
            return
        s = tools.load_settings()
        self.job = scanner.ScanJob(kind, scanner.QUICK_TARGETS if kind == "quick" else scanner.FULL_TARGETS,
                                   s["exclusions"], s["allowed_hashes"])
        self.task = self.hud.tasks.add("Virus scan", tr("{kind_title} scan of this PC", kind_title=kind.title()), stop=self.stop)
        self.result = None
        for w in (self.bar, self.file, self.stop_button):
            w.show()
        for w in (self.quick, self.full, self.threats, self.vault_button):
            w.hide()
        self.bar.setRange(0, 0)
        b = Background(self)
        self._work.append(b)
        job = self.job
        job.progress = lambda r, path: b.step.emit((r.files_scanned, r.files_total, len(r.threats)), path)
        b.step.connect(self._progress)                      # emitted by the scan's thread
        b.start(job.run, self._scanned)

    def stop(self) -> None:
        if self.job is not None:
            self.job.cancel()

    def _progress(self, counts, path: str) -> None:
        done, total, bad = counts
        if self.job is None or not total:
            self.file.setText(path)
            return
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        fm = self.file.fontMetrics()
        self.file.setText(fm.elidedText(path, Qt.ElideMiddle, max(100, self.bar.width() - 10)))
        self.hud.tasks.note(self.task, tr("{x} %, {bad_or_no} threats so far", x=100 * done // total, bad_or_no=bad))

    def _scanned(self, r) -> None:
        self.job, task, self.task = None, self.task, None
        for w in (self.bar, self.file, self.stop_button):
            w.hide()
        self.quick.show()
        self.full.show()
        if isinstance(r, Exception):
            self.hud.tasks.finish(task, FAILED, str(r))
            self.last.setText(tr("The scan couldn't run. {r}", r=r))
            return
        n = len(r.threats)
        words = (tr("{r_kind_title} scan stopped", r_kind_title=r.kind.title()) if r.cancelled else tr("{r_kind_title} scan finished", r_kind_title=r.kind.title())) + \
                ": " + tr("{n} threat{s_if}", n=n, s_if="s" if n != 1 else "")
        big = unchecked(len(r.too_big), len(r.partly))
        words += f", {big}" if big else ""
        self.hud.tasks.finish(task, STOPPED if r.cancelled else DONE,
                              tr("{r_files_scanned:,} files, {n_or_no} threats", r_files_scanned=r.files_scanned, n_or_no=n) + (f", {big}" if big else ""))
        tools.log_event("scan", words, scan=r.kind, threats=n, unresolved=n, files=r.files_scanned,
                        cancelled=r.cancelled, targets=r.targets[:10],
                        too_big=len(r.too_big), too_big_files=r.too_big[:50],
                        partly=len(r.partly), partly_files=r.partly[:50],
                        found=[{"path": t.path, "name": t.name} for t in r.threats[:50]])
        self.result = r
        if n:
            fill(self.threats, [(t.name, t.path) for t in r.threats])
            self.threats.show()
            self.vault_button.show()
            self.hud.tell(tr("The scan found {n} threat{s_if}. Open Antivirus to go on.", n=n, s_if='s' if n != 1 else ''))
        elif big:
            self.hud.tell(tr("The scan found no threats, but {big}.", big=big))
        self.refresh()

    def to_vault(self) -> None:
        r = self.result
        if r is None:
            return
        self.vault_button.setEnabled(False)

        def work() -> list[str]:
            """Uses Future Shield's own administrator helper. Returns what went wrong."""
            wrong = []
            for name in sorted({t.name for t in r.threats if not t.action}):
                todo = [t for t in r.threats if t.name == name and not t.action]
                res = privileged.call("vault-add", "--threat", name, *[t.path for t in todo])
                if res.get("cancelled"):
                    return wrong + ["Administrator permission was not given."]
                failed = {f["path"]: f["error"] for f in res.get("failed", [])}
                if not res.get("ok") and not failed:
                    wrong.append(str(res.get("error", "It didn't work.")))
                    continue
                for t in todo:
                    if t.path in failed:
                        wrong.append(f"{t.path}: {failed[t.path]}")
                    else:
                        t.action = "Moved to Vault"
            return wrong
        self._later(work, self._vaulted)

    def _vaulted(self, wrong) -> None:
        self.vault_button.setEnabled(True)
        r = self.result
        left = [t for t in r.threats if not t.action]
        moved = len(r.threats) - len(left)
        if moved:
            tools.log_event("vault", tr("Moved {moved} threat(s) to the Vault", moved=moved), files=[t.path for t in r.threats if t.action])
        if not left:
            tools.log_event("scan", "Threats from the last scan were dealt with", scan=r.kind, threats=len(r.threats),
                            unresolved=0, files=r.files_scanned, cancelled=False,
                            too_big=len(r.too_big), partly=len(r.partly))
            self.threats.hide()
            self.vault_button.hide()
        else:
            fill(self.threats, [(t.name, t.path) for t in left])
        problems = [str(wrong)] if isinstance(wrong, Exception) else wrong
        if problems:
            self.hud.tell("\n".join(problems)[:800])
        self.refresh()

    def tick(self) -> None:
        pass


# =========================================================================================== AI tasks
class TasksPage(QWidget):
    title = "AI TASKS"

    def __init__(self, hud) -> None:
        super().__init__()
        self.hud, self.tasks = hud, hud.tasks
        v = QVBoxLayout(self)
        f, b = box("ULTRON'S ENGINE")
        self.engine = text("Checking…")
        b.addWidget(self.engine)
        v.addWidget(f)
        f, b = box("GIVE ULTRON A TASK")
        row = QHBoxLayout()
        self.entry = QLineEdit(placeholderText=tr("For example: explain what a firewall does, then press Enter"))
        self.entry.setAccessibleName(tr("New task for Ultron"))
        self.entry.returnPressed.connect(self.new)
        row.addWidget(self.entry, 1)
        row.addWidget(button("Start", self.new, "primary"))
        b.addLayout(row)
        v.addWidget(f)
        f, b = box("RUNNING, WAITING AND FINISHED")
        self.list = table("Task", "Kind", "State", "Time")
        self.list.itemSelectionChanged.connect(self._detail)
        b.addWidget(self.list, 1)
        self.detail = text("Choose a task to see its result.", "dim")
        b.addWidget(self.detail)
        row = QHBoxLayout()
        row.addWidget(button("Stop task", self.stop))
        row.addWidget(button("Clear finished", self.tasks.clear_finished))
        row.addStretch()
        row.addWidget(button("Open chat", lambda: hud.go("chat")))
        b.addLayout(row)
        v.addWidget(f, 1)
        self.by_id: dict[int, object] = {}
        self._probe: Background | None = None
        self._count = 0
        self.tasks.changed.connect(self.show_list)
        self.show_list()

    def new(self) -> None:
        words = self.entry.text().strip()
        if words:
            self.entry.clear()
            self.hud.panel.run_task(words)

    def stop(self) -> None:
        t = self.by_id.get(selected(self.list)) or next(iter(self.tasks.running()), None)
        if t is None or not t.active:
            self.hud.tell(tr("Nothing is running."))
        elif t.stop is None:
            self.hud.tell(tr("This one can't be stopped. It ends by itself."))
        else:
            t.stop()

    def show_list(self) -> None:
        order = {RUNNING: 0, "Waiting": 1}
        items = sorted(self.tasks.items, key=lambda t: order.get(t.state, 2))
        self.by_id = {id(t): t for t in items}
        tint = {RUNNING: BLUE, DONE: "", FAILED: RED, STOPPED: "#8fa3b8", "Waiting": AMBER}
        fill(self.list, [(t.title, t.kind, t.state, clock(t.seconds) if t.started else "") for t in items],
             list(self.by_id), [tint.get(t.state) for t in items])
        self._detail()

    def _detail(self) -> None:
        t = self.by_id.get(selected(self.list))
        self.detail.setText((t.detail or t.state) if t else tr("Choose a task to see its result."))

    def tick(self) -> None:
        if self.tasks.running():
            self.show_list()
        self._count += 1
        if self._probe is None or self._count % 5 == 0:
            self._probe = Background(self).start(self._ask_engine, self._engine)

    def _ask_engine(self) -> list[dict]:
        return self.hud.panel.client._get("/api/ps").get("models") or []

    def _engine(self, loaded) -> None:
        want = aiconfig.current()
        lines = []
        if not aiconfig.managed_goose():
            lines.append("Using the AI you set up yourself in Goose.")
        elif want is None:
            lines.append("The offline AI is off on this PC. Turn it on in Control Centre, Overview, Assistant.")
        if isinstance(loaded, Exception):
            lines.append("The offline AI service isn't running.")
        elif loaded:
            for m in loaded:
                lines.append(tr("{x} is loaded and ready, using {x2} of memory.", x=m.get('name', 'Offline AI'), x2=sysinfo.size(m.get('size', 0))))
        elif want:
            lines.append(tr("{want} isn't in memory yet. It loads with your first question.", want=want))
        state = self.hud.panel.talk.now
        lines.append("Voice: " + ("in conversation" if state != "off" else "ready, microphone off" if voiceconf.available()
                                  else "turned off" if voiceconf.installed() else "not installed"))
        self.engine.setText("\n".join(lines))
