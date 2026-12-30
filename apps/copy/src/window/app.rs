// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! What the window is doing: checking, copying, asking, finished. It draws nothing, so tests can press its buttons.
use super::logic::{self, base_name, count, shown, thousands, Clip, Job, Progress};
use crate::engine::undo::{self, Log, Undone};
use crate::engine::{Engine, Existing, Outcome};
use std::collections::{HashSet, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::mpsc::{channel, Receiver};
use std::sync::Arc;
use std::time::{Duration, Instant};

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Page { Work, Ask, End }

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Button { ReplaceAll, KeepAll, Replace, Keep, Undo, Stop }

/// Files that are already there: the new one and the old one.
type Pairs = VecDeque<(PathBuf, PathBuf)>;

const ASKED: usize = 20_000;            // so many can be answered one by one; the rest only all at once
const LISTED: usize = 1000;

/// One step of work on its own thread.
struct Work { check: bool, cancel: &'static AtomicBool, engine: Option<Arc<Engine>>, done: Receiver<Done> }

enum Done {
    Checked { existing: Pairs, total: u64 },
    Copied(Outcome),
    Undone(Undone, Outcome),
    Refused(String),
}

/// Tells the window that there is something new to look at.
pub type Wake = Arc<dyn Fn() + Send + Sync>;

pub struct App {
    pub page: Page,
    pub window_title: String,
    pub title: String,
    pub detail: String,
    /// How full the bar is; None while that is not known.
    pub bar: Option<f64>,
    /// Two lines each: the item, and what is wrong with it.
    pub list: Vec<(String, String)>,
    pub focus: Button,
    /// The line of the list that the keyboard is on, instead of a button.
    pub row: Option<usize>,
    /// How long a good result stays on the screen before the window closes.
    pub linger: Duration,
    pub stop_enabled: bool,
    pub closed: bool,
    /// Where the log for undoing is kept. None: nothing is noted.
    pub undo_file: Option<PathBuf>,
    /// Gives files that are not on this computer to the desktop's normal copy.
    pub hand_over: fn(&Clip, &Path) -> Result<(), String>,
    log: Option<Arc<Log>>,
    can_undo: bool,
    undoing: Option<(PathBuf, bool)>,       // the log in use, and whether it was a move
    heading: String,
    asking: Pairs,
    answered: u64,
    total: u64,
    keep: HashSet<PathBuf>,
    replace: HashSet<PathBuf>,
    moving: bool,
    jobs: VecDeque<Job>,
    choice: Existing,
    work: Option<Work>,
    progress: Progress,
    problems: Vec<(String, String)>,
    paste: Option<(Receiver<Result<Option<Clip>, String>>, PathBuf)>,
    /// Run once after everything went well.
    after: Option<Box<dyn FnOnce()>>,
    on_cut: Option<fn(&Clip, &Path)>,
    stopping: bool,
    closing: bool,
    close_at: Option<Instant>,
    wake: Wake,
}

impl App {
    pub fn new(moving: bool, wake: Wake) -> Self {
        App {
            page: Page::Work, window_title: "Future Copy".into(), title: String::new(), detail: String::new(), bar: None,
            list: Vec::new(), focus: Button::Stop, row: None, linger: Duration::from_millis(900), stop_enabled: true, closed: false, undo_file: None, hand_over: |_, _| Err(String::new()),
            log: None, can_undo: false, undoing: None, heading: String::new(), asking: Pairs::new(), answered: 0, total: 0, keep: HashSet::new(), replace: HashSet::new(),
            moving, jobs: VecDeque::new(), choice: Existing::Refuse, work: None, progress: Progress::default(),
            problems: Vec::new(), paste: None, after: None, on_cut: None, stopping: false, closing: false, close_at: None, wake,
        }
    }

    pub fn buttons(&self) -> &'static [Button] {
        match self.page {
            Page::Ask if self.total > 1 => &[Button::ReplaceAll, Button::KeepAll, Button::Replace, Button::Keep, Button::Stop],
            Page::Ask => &[Button::Replace, Button::Keep, Button::Stop],
            Page::End if self.can_undo => &[Button::Undo, Button::Stop],
            _ => &[Button::Stop],
        }
    }

    pub fn label(&self, b: Button) -> &'static str {
        match b {
            Button::Replace => "Replace",
            Button::Keep => "Keep",
            Button::ReplaceAll => "Replace all",
            Button::KeepAll => "Keep all",
            Button::Undo => "Undo",
            Button::Stop => if self.page == Page::End { "Close" } else { "Cancel" },
        }
    }

    // ---- running ----

    pub fn begin(&mut self, sources: &[PathBuf], folder: &Path) {
        self.jobs = logic::plan(sources, folder, self.moving);
        let what = if let [one] = sources { format!("“{}”", base_name(one)) } else { count(sources.len() as u64, "item") };
        self.heading = format!("{} {what} to “{}”", if self.moving { "Moving" } else { "Copying" }, base_name(folder));
        self.window_title = self.heading.clone();
        self.title = self.heading.clone();
        self.detail = "Getting ready…".into();
        if self.jobs.is_empty() { return self.finish("It is already in that folder, so there was nothing to move.".into(), ""); }
        self.log = self.undo_file.as_ref().and_then(|f| Log::create(f, self.moving).ok()).map(Arc::new);
        if let Some(l) = &self.log { use std::os::unix::ffi::OsStrExt; l.add(undo::Note::Target, &[std::path::absolute(folder).unwrap_or(folder.into()).as_os_str().as_bytes()]); }
        self.run(true);
    }

    /// Takes back the last copy or move.
    pub fn undo(&mut self) {
        (self.can_undo, self.close_at) = (false, None);
        let Some(last) = self.undo_file.clone() else { return };
        // Taken away first, so that a second window cannot undo the same thing at the same time.
        let mine = last.with_extension(format!("undoing-{}", std::process::id()));
        let log = std::fs::rename(&last, &mine).and_then(|()| std::fs::read(&mine)).unwrap_or_default();
        let Some(moved) = undo::was_move(&log) else {
            let _ = std::fs::remove_file(&mine);
            return self.finish("There is nothing to undo.".into(), "Only the last copy or move made with Future Copy can be undone.");
        };
        self.undoing = Some((mine, moved));
        self.list.clear();
        (self.stopping, self.stop_enabled) = (false, true);
        self.heading = format!("Undoing the last {}", if moved { "move" } else { "copy" });
        self.window_title = self.heading.clone();
        (self.title, self.detail) = (self.heading.clone(), "Getting ready…".into());
        (self.page, self.focus, self.row) = (Page::Work, Button::Stop, None);
        let cancel: &'static AtomicBool = Box::leak(Box::new(AtomicBool::new(false)));
        let engine = Arc::new(Engine::new(Existing::Refuse, true, cancel));
        let (tell, done) = channel();
        let (e, wake) = (engine.clone(), self.wake.clone());
        self.progress = Progress::default();
        self.bar = None;
        self.work = Some(Work { check: false, cancel, engine: Some(engine), done });
        std::thread::spawn(move || {
            let how = e.undo(&log, crate::threads());
            let _ = tell.send(Done::Undone(how, e.outcome()));
            wake();
        });
    }

    fn undone(&mut self, how: Undone, outcome: Outcome, engine: Option<Arc<Engine>>, now: Instant) {
        let Some((mine, moved)) = self.undoing.take() else { return };
        let last = self.undo_file.clone().unwrap_or_default();
        // Not finished: it is still the last one, unless something newer has been done since.
        if matches!(how, Undone::Gone(_)) || matches!(outcome, Outcome::Cancelled | Outcome::Full) {
            if last.symlink_metadata().is_ok() || std::fs::rename(&mine, &last).is_err() { let _ = std::fs::remove_file(&mine); }
        } else { let _ = std::fs::remove_file(&mine); }
        if self.closing { self.closed = true; }
        self.stopping = false;
        let messages = engine.map(|e| std::mem::take(&mut *e.messages.lock().unwrap())).unwrap_or_default();
        self.problems = messages.into_iter().map(|(p, kind, m)| (shown(&p), logic::reason(kind, &m))).collect();
        let replaced = match how {
            Undone::Done { replaced } => replaced as u64,
            Undone::Gone(p) => return self.finish(format!("“{}” is not there.", shown(&p)), "If it is on a USB stick or another disk, plug that in and undo again."),
            Undone::Unreadable => return self.finish("There is nothing to undo.".into(), ""),
        };
        let headline = self.progress.undo_headline(outcome, moved);
        if outcome == Outcome::Ok && replaced == 0 {
            (self.bar, self.detail) = (Some(1.0), headline);
            (self.close_at, self.page) = (Some(now + self.linger), Page::End);
            return;
        }
        let note = if replaced > 0 { format!("{} had been replaced. The older {} cannot be brought back.", count(replaced, "file"), if replaced == 1 { "one" } else { "ones" }) } else { String::new() };
        self.finish(headline, &note);
    }

    /// Copies or moves what `clip` will deliver. `on_cut` is called when something cut has been moved.
    pub fn paste(&mut self, clip: Receiver<Result<Option<Clip>, String>>, folder: PathBuf, on_cut: fn(&Clip, &Path)) {
        self.title = "Looking at the clipboard…".into();
        self.paste = Some((clip, folder));
        self.on_cut = Some(on_cut);
    }

    fn pasted(&mut self, clip: Result<Option<Clip>, String>, folder: PathBuf) {
        match clip {
            Err(why) => self.finish("The clipboard could not be read.".into(), &why),
            Ok(Some(c)) if c.elsewhere > 0 => match (self.hand_over)(&c, &folder) {
                Ok(()) => self.closed = true,
                Err(why) => self.finish("The normal copy could not be started for these files.".into(), &why),
            },
            Ok(Some(c)) if !c.files.is_empty() => {
                self.moving = c.cut;
                self.begin(&c.files, &folder);
                if let (true, Some(f)) = (c.cut, self.on_cut) { self.after = Some(Box::new(move || f(&c, &folder))); }
            }
            Ok(_) => self.finish("There are no files to paste.".into(), "Copy or cut some files first, then try again."),
        }
    }

    fn run(&mut self, check: bool) {
        let job = self.jobs[0].clone();
        let cancel: &'static AtomicBool = Box::leak(Box::new(AtomicBool::new(false)));      // one byte for each step
        let engine = (!check).then(|| {
            let mut e = Engine::new(self.choice, self.moving, cancel);
            e.except = std::mem::take(if self.choice == Existing::Overwrite { &mut self.keep } else { &mut self.replace });
            e.log = self.log.clone();
            Arc::new(e)
        });
        let (tell, done) = channel();
        let (e, wake) = (engine.clone(), self.wake.clone());
        self.progress = Progress::default();
        self.bar = None;
        self.work = Some(Work { check, cancel, engine, done });
        std::thread::spawn(move || {
            let result = match (crate::plan(&job.sources, &job.target), e) {
                (Err(why), _) => Done::Refused(why),
                (Ok(pairs), None) => {
                    let (mut existing, mut total) = (Vec::new(), 0);
                    // A folder where a file should go, or the reverse, cannot be replaced: that is told at the end.
                    Engine::conflicts(pairs, cancel, |a, b, can_replace| if can_replace { total += 1; if existing.len() < ASKED { existing.push((a.into(), b.into())); } });
                    existing.sort_by(|a: &(PathBuf, PathBuf), b| a.1.cmp(&b.1));
                    let existing = existing.into();
                    Done::Checked { existing, total }
                }
                (Ok(pairs), Some(e)) => { e.run(pairs, crate::threads(), |_| {}); Done::Copied(e.outcome()) }
            };
            let _ = tell.send(result);
            wake();
        });
    }

    /// Looks at how things are going. Returns when it wants to be called again, if at all.
    pub fn tick(&mut self, now: Instant) -> Option<Instant> {
        if let Some((clip, _)) = &self.paste {
            if let Ok(c) = clip.try_recv() {
                let folder = self.paste.take().unwrap().1;
                self.pasted(c, folder);
            }
        }
        while let Some(w) = &self.work {
            if let Some(e) = &w.engine { self.progress.read(&e.stats, now); }
            match w.done.try_recv() {
                Ok(d) => self.ended(d, now),
                Err(_) => {
                    if !w.check && !self.stopping {
                        self.bar = self.progress.fraction();
                        self.detail = self.progress.detail();
                    }
                    break;
                }
            }
        }
        if self.close_at.is_some_and(|t| now >= t) { self.closed = true; }
        if self.page == Page::Work { Some(now + Duration::from_millis(if self.bar.is_none() { 40 } else { 100 })) } else { self.close_at }
    }

    fn ended(&mut self, done: Done, now: Instant) {
        let w = self.work.take().unwrap();
        let mut outcome = match done {
            Done::Refused(why) => {
                if self.closing { self.closed = true; }
                return self.finish(if self.stopping { self.progress.headline(Outcome::Cancelled, self.moving) } else { logic::sentence(&why) }, "");
            }
            Done::Checked { .. } if self.stopping => Outcome::Cancelled,
            Done::Checked { total: 0, .. } => return self.run(false),
            Done::Checked { existing, total } => return self.ask(existing, total),
            Done::Copied(o) => o,
            Done::Undone(how, o) => { self.progress_last(&w, now); return self.undone(how, o, w.engine, now); }
        };
        if self.stopping && outcome == Outcome::Ok && self.jobs.len() > 1 { outcome = Outcome::Cancelled; }
        let messages = w.engine.map(|e| std::mem::take(&mut *e.messages.lock().unwrap())).unwrap_or_default();
        let listed = messages.len();
        self.problems.extend(messages.into_iter().map(|(p, kind, m)| (shown(&p), logic::reason(kind, &m))));
        if self.closing { self.closed = true; }
        if matches!(outcome, Outcome::Ok | Outcome::Errors | Outcome::Exists) {     // go on with the rest, and tell it all at the end
            self.jobs.pop_front();
            if !self.jobs.is_empty() {
                self.choice = Existing::Refuse;
                return self.run(true);
            }
        }
        self.settle();
        let headline = self.progress.headline(outcome, self.moving);
        let p = &self.progress;
        if outcome == Outcome::Ok {
            if let Some(f) = self.after.take() { f(); }
            if p.warnings == 0 && p.skipped == 0 && self.problems.is_empty() {
                (self.bar, self.detail) = (Some(1.0), headline);
                self.close_at = Some(now + self.linger);
                self.page = Page::End;
                return;
            }
        }
        let note = if p.errors > listed as u64 { format!("Only the first {} are listed.", thousands(listed as u64)) }
            else if p.warnings > 0 { "Everything is there, but this disk cannot store all permissions, times or tags. That is normal for USB sticks.".into() }
            else { String::new() };
        self.finish(headline, &note);
    }

    fn progress_last(&mut self, w: &Work, now: Instant) { if let Some(e) = &w.engine { self.progress.read(&e.stats, now); } }

    fn ask(&mut self, existing: Pairs, total: u64) {
        (self.asking, self.total, self.answered) = (existing, total, 0);
        (self.keep, self.replace) = Default::default();
        self.ask_next();
    }

    /// Asks about the first one that has no answer yet. The list shows it and all that follow.
    fn ask_next(&mut self) {
        let Some((new, old)) = self.asking.front() else { return };
        let more = if self.total > 1 { format!("File {} of {}. ", thousands(self.answered + 1), thousands(self.total)) } else { String::new() };
        self.title = format!("“{}” is already there. Replace it?", base_name(old));
        self.detail = format!("{more}{} A replaced file cannot be brought back.", logic::compare(new, old));
        self.list = self.asking.iter().take(LISTED).map(|p| (shown(&p.1), String::new())).collect();
        (self.page, self.focus, self.row) = (Page::Ask, Button::Keep, None);        // Enter must never replace anything
    }

    /// Nothing more will be copied: what was done until now can be undone.
    fn settle(&mut self) { if let Some(l) = self.log.take() { self.can_undo = l.keep(); } }

    fn finish(&mut self, headline: String, note: &str) {
        self.settle();
        (self.title, self.detail) = (headline, note.into());
        self.list = std::mem::take(&mut self.problems);
        (self.page, self.focus, self.row, self.stop_enabled) = (Page::End, Button::Stop, None, true);
    }

    /// Whether the bar belongs on the screen: while working, and for the short moment before a good end.
    pub fn shows_bar(&self) -> bool { self.page == Page::Work || self.close_at.is_some() }

    // ---- buttons ----

    pub fn press(&mut self, b: Button) {
        if !self.buttons().contains(&b) { return; }
        match b {
            Button::Stop => self.cancel(),
            Button::Undo => self.undo(),
            _ => {
                if matches!(b, Button::Replace | Button::Keep) {
                    let Some((_, old)) = self.asking.pop_front() else { return };
                    self.answered += 1;
                    if b == Button::Replace { self.replace.insert(old); } else { self.keep.insert(old); }
                    if !self.asking.is_empty() { return self.ask_next(); }
                }
                // What was answered one by one stays as answered; this is for all the others.
                self.choice = if b == Button::ReplaceAll { Existing::Overwrite } else { Existing::Skip };
                self.asking = Pairs::new();
                self.list.clear();
                (self.title, self.detail) = (self.heading.clone(), "Getting ready…".into());
                (self.page, self.focus, self.row) = (Page::Work, Button::Stop, None);
                self.run(false);
            }
        }
    }

    pub fn move_focus(&mut self, by: isize) {
        // The list, if there is one, comes before the buttons.
        let b = self.buttons();
        let list = !self.list.is_empty() as isize;
        let i = if self.row.is_some() { 0 } else { list + b.iter().position(|x| *x == self.focus).unwrap_or(0) as isize };
        let to = (i + by).rem_euclid(b.len() as isize + list) - list;
        if to < 0 { self.row = Some(0); } else { (self.row, self.focus) = (None, b[to as usize]); }
    }

    /// Up and down in the list.
    pub fn move_row(&mut self, by: isize) {
        if self.list.is_empty() { return; }
        self.row = Some(self.row.map_or(0, |r| r.saturating_add_signed(by).min(self.list.len() - 1)));
    }

    pub fn cancel(&mut self) {
        match &self.work {
            Some(w) => {
                w.cancel.store(true, Relaxed);
                (self.stopping, self.stop_enabled, self.detail) = (true, false, "Stopping…".into());
            }
            None => { self.settle(); self.closed = true; }
        }
    }

    /// The window's close button. A copy under way first removes its unfinished file.
    pub fn close(&mut self) {
        self.closing = true;
        self.cancel();
    }

    /// The window has already gone: stop, and wait until everything is tidy.
    pub fn abandon(&mut self) {
        if let Some(w) = self.work.take() {
            w.cancel.store(true, Relaxed);
            let _ = w.done.recv();
            self.settle();
        }
    }
}
