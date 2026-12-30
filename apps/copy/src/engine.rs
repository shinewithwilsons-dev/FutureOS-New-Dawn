// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! One thread walks the folders; the others copy. Paths wait in a short queue, so memory use stays
//! small however many files there are.
use crate::sys;
pub mod undo;
use undo::{Log, Note};
use std::collections::{HashSet, VecDeque};
use std::ffi::OsString;
use std::fs::{self, DirBuilder, File, Metadata, OpenOptions, Permissions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{fchown, symlink, DirBuilderExt, DirEntryExt, FileTypeExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

const QUEUE: usize = 2048;              // files waiting to be copied
const BATCH: usize = 8192;              // names sorted at a time within one folder
const BIG: u64 = 16 << 20;              // from here on files are copied one after the other
const STEP: u64 = 8 << 20;              // copied between two looks at Cancel
const PIECE: u64 = 4 << 20;             // one read or write that goes straight to the disk
const PIECES: usize = 2;                // such pieces under way at once
const PAGE: usize = 4096;
const UNWRITTEN: u64 = 64 << 20;        // small files that may wait in memory on their way to a stick
const MAX_ERRORS: usize = 1000;         // messages kept; all are counted

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Existing { Refuse, Skip, Overwrite }

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Outcome { Ok, Errors, Cancelled, Full, Exists }

#[derive(Default)]
pub struct Stats {
    pub files: AtomicU64, pub bytes: AtomicU64,
    pub total_files: AtomicU64, pub total_bytes: AtomicU64,
    pub scanned: AtomicBool,
    pub skipped: AtomicU64, pub errors: AtomicU64, pub conflicts: AtomicU64, pub warnings: AtomicU64,
    pub full: AtomicBool, pub tidying: AtomicBool,
    pub settling: AtomicBool,               // all copied, the last of it is on its way to the stick
    pub renamed: AtomicU64,                 // moved in one step, without copying
}

struct Job { from: Arc<PathBuf>, to: Arc<PathBuf>, name: Option<OsString>, meta: Metadata }
impl Job {
    fn paths(&self) -> (PathBuf, PathBuf) {
        match &self.name {
            Some(n) => (self.from.join(n), self.to.join(n)),
            None => (self.from.to_path_buf(), self.to.to_path_buf()),
        }
    }
}

#[derive(Default)]
struct Queue { small: VecDeque<Job>, big: VecDeque<Job>, big_busy: bool, closed: bool, running: usize }

pub struct Engine {
    pub stats: Stats,
    pub messages: Mutex<Vec<(PathBuf, &'static str, String)>>,       // item, kind, words
    cancel: &'static AtomicBool,
    existing: Existing,
    /// Targets for which the opposite of `existing` counts: replaced although the rest is kept, or the other way round.
    pub except: HashSet<PathBuf>,
    /// Notes what is done, so that it can be undone.
    pub log: Option<Arc<Log>>,
    moving: bool,
    stick: AtomicBool,                      // the target can be pulled out: "Copied" has to mean it is all there
    unwritten: AtomicU64,
    complete: AtomicBool,                   // nothing is left to cancel
    copied: AtomicBool,                     // moving: something really was copied, not just renamed
    seen: Mutex<Vec<(PathBuf, PathBuf, Metadata)>>,   // moving: every folder walked
    kept: Mutex<HashSet<PathBuf>>,          // moving: originals that must stay
    queue: Mutex<Queue>, more: Condvar, room: Condvar, finished: Condvar,
    dirs: Mutex<Vec<(PathBuf, PathBuf)>>,
    no_reflink: AtomicBool,
    part: AtomicU64,
}

/// What went wrong with one item.
enum Fail { Io(io::Error), Text(&'static str), Conflict(&'static str), Stopped }
impl From<io::Error> for Fail { fn from(e: io::Error) -> Self { Fail::Io(e) } }

fn retry<T>(mut f: impl FnMut() -> io::Result<T>) -> io::Result<T> {
    loop {
        match f() { Err(e) if e.kind() == io::ErrorKind::Interrupted => {} r => return r }
    }
}

impl Engine {
    pub fn new(existing: Existing, moving: bool, cancel: &'static AtomicBool) -> Self {
        Engine {
            cancel, stats: Stats::default(), messages: Mutex::default(), existing, except: HashSet::new(), log: None, moving,
            stick: AtomicBool::new(false), unwritten: AtomicU64::new(0), complete: AtomicBool::new(false),
            copied: AtomicBool::new(false), seen: Mutex::default(), kept: Mutex::default(),
            queue: Mutex::default(), more: Condvar::new(), room: Condvar::new(), finished: Condvar::new(),
            dirs: Mutex::default(), no_reflink: AtomicBool::new(false), part: AtomicU64::new(0),
        }
    }

    fn stopped(&self) -> bool { self.cancel.load(Relaxed) || self.stats.full.load(Relaxed) }

    fn report(&self, path: &Path, f: Fail) {
        if self.moving { self.kept.lock().unwrap().insert(path.into()); }
        let (kind, text) = match f {
            Fail::Stopped => return,
            Fail::Io(e) => {
                if matches!(e.raw_os_error(), Some(libc::ENOSPC | libc::EDQUOT)) {
                    if self.stats.full.swap(true, Relaxed) { return; }      // said once is enough
                    self.more.notify_all(); self.room.notify_all();
                }
                let kind = match e.raw_os_error() {
                    Some(libc::ENOSPC | libc::EDQUOT) => "full",
                    Some(libc::EACCES) => "permission",
                    Some(libc::EPERM) => "blocked",
                    Some(libc::ENOENT) => "missing",
                    Some(libc::EROFS) => "read-only",
                    Some(libc::EFBIG) => "too-big",
                    Some(libc::EIO) => "disk-fault",
                    Some(libc::ENAMETOOLONG | libc::EINVAL) => "name",
                    _ => "other",
                };
                (kind, e.to_string())
            }
            Fail::Text(t) => ("other", t.into()),
            Fail::Conflict(t) => { self.stats.conflicts.fetch_add(1, Relaxed); ("exists", t.into()) }
        };
        self.stats.errors.fetch_add(1, Relaxed);
        let mut m = self.messages.lock().unwrap();
        if m.len() < MAX_ERRORS { m.push((path.into(), kind, text)); }
    }

    fn note(&self, n: Note, from: &Path, to: &Path) { if let Some(l) = &self.log { l.paths(n, from, to); } }

    /// How it ended. Only meaningful once `run` has returned.
    pub fn outcome(&self) -> Outcome {
        let (errors, conflicts) = (self.stats.errors.load(Relaxed), self.stats.conflicts.load(Relaxed));
        if self.stats.full.load(Relaxed) { Outcome::Full }
        else if self.cancel.load(Relaxed) && !self.complete.load(Relaxed) { Outcome::Cancelled }
        else if errors > conflicts { Outcome::Errors }
        else if conflicts > 0 { Outcome::Exists }
        else { Outcome::Ok }
    }

    /// Copies every (source, target) pair. `tick` is called a few times a second.
    pub fn run(&self, pairs: Vec<(PathBuf, PathBuf)>, threads: usize, mut tick: impl FnMut(&Stats)) {
        let tops = if self.moving { pairs.clone() } else { Vec::new() };
        let mut places: Vec<PathBuf> = pairs.iter().map(|(_, to)| to.clone()).collect();
        places.sort(); places.dedup_by(|a, b| a.parent() == b.parent());
        places.retain(|p| sys::pulls_out(match p.parent() { Some(d) if !d.as_os_str().is_empty() => d, _ => Path::new(".") }));
        self.stick.store(!places.is_empty(), Relaxed);
        self.queue.lock().unwrap().running = threads + 1;
        std::thread::scope(|s| {
            // One thread is given the pairs and walks them; the others get None and copy.
            for pairs in std::iter::once(Some(pairs)).chain((0..threads).map(|_| None)) {
                std::thread::Builder::new().stack_size(256 << 10).spawn_scoped(s, move || {
                    match pairs { Some(p) => self.walk(p), None => self.work() }
                    self.queue.lock().unwrap().running -= 1;
                    self.finished.notify_all();
                }).expect("cannot start a thread");
            }
            let mut q = self.queue.lock().unwrap();
            while q.running > 0 {
                q = self.finished.wait_timeout(q, Duration::from_millis(100)).unwrap().0;
                if self.stopped() { self.more.notify_all(); self.room.notify_all(); }
                drop(q);
                tick(&self.stats);
                q = self.queue.lock().unwrap();
            }
        });
        // Folders last and deepest first: filling a folder would change its time, and it may be read-only.
        for (from, to) in self.dirs.lock().unwrap().drain(..).rev() {
            if let Err(e) = self.finish_dir(&from, &to) { self.report(&to, e.into()); }
        }
        if self.moving && !self.stopped() { return self.remove_originals(&tops, &mut tick); }
        if places.is_empty() { return; }
        self.complete.store(!self.stopped(), Relaxed);
        self.stats.settling.store(true, Relaxed);
        tick(&self.stats);
        for p in &places { if let Err(e) = sys::flush_disk(p) { self.report(p, e.into()); } }
    }

    // ---- moving ----

    /// After everything has been copied: makes sure the copies are on the disk, compares each one with
    /// its original, and only then deletes the original. Until here nothing has been taken away.
    fn remove_originals(&self, tops: &[(PathBuf, PathBuf)], tick: &mut impl FnMut(&Stats)) {
        self.stats.tidying.store(true, Relaxed);
        tick(&self.stats);
        if self.copied.load(Relaxed) {
            for (_, to) in tops {
                if let Err(e) = sys::flush_disk(to) { return self.report(to, e.into()); }
            }
        }
        for (from, to) in tops {
            if fs::symlink_metadata(from).is_ok_and(|m| !m.is_dir()) { self.remove_original(from, to); }
        }
        for (from, to, before) in self.seen.lock().unwrap().drain(..).rev() {
            let list = match fs::read_dir(&from) { Ok(l) => l, Err(e) => { self.report(&from, e.into()); continue } };
            for e in list.flatten() {
                if self.cancel.load(Relaxed) { return; }
                if !e.file_type().is_ok_and(|t| t.is_dir()) { self.remove_original(&e.path(), &to.join(e.file_name())); }
            }
            tick(&self.stats);
            match fs::remove_dir(&from) {
                Err(e) if e.raw_os_error() != Some(libc::ENOTEMPTY) => self.report(&from, e.into()),
                Ok(()) => if let Some(l) = &self.log {
                    use std::os::unix::ffi::OsStrExt;
                    l.add(Note::Emptied, &[from.as_os_str().as_bytes(), to.as_os_str().as_bytes(), undo::looks(&before).as_bytes()]);
                },
                _ => {}                                 // not empty: something in it was kept, and that was said
            }
        }
    }

    fn remove_original(&self, from: &Path, to: &Path) {
        if self.kept.lock().unwrap().contains(from) { return; }
        let same = match (fs::symlink_metadata(from), fs::symlink_metadata(to)) {
            (Ok(a), Ok(b)) if (a.dev(), a.ino()) == (b.dev(), b.ino()) => false,
            // Two seconds of difference, because FAT stores times no finer than that.
            (Ok(a), Ok(b)) if a.is_file() && b.is_file() => a.len() == b.len() && (a.mtime() - b.mtime()).abs() <= 2,
            (Ok(a), Ok(b)) if a.is_symlink() && b.is_symlink() => fs::read_link(from).ok() == fs::read_link(to).ok(),
            (Ok(a), Ok(b)) => a.file_type() == b.file_type(),
            _ => false,
        };
        if !same { return self.report(from, Fail::Text("changed during the move, so the original was kept")); }
        match fs::remove_file(from) { Ok(()) => self.note(Note::Removed, from, to), Err(e) => self.report(from, e.into()) }
    }

    /// On the same disk a move is only a new name. False if this item has to be copied.
    fn try_rename(&self, from: &Path, to: &Path, replace: bool) -> io::Result<bool> {
        match if replace { fs::rename(from, to) } else { sys::rename_new(from, to) } {
            Ok(()) => Ok(true),
            Err(e) if e.raw_os_error() == Some(libc::EXDEV) => Ok(false),
            Err(e) => Err(e),
        }
    }

    /// Files that would be replaced, looking only into folders that exist on both sides.
    pub fn conflicts(pairs: Vec<(PathBuf, PathBuf)>, cancel: &AtomicBool, mut found: impl FnMut(&Path, &Path, bool)) {
        let mut todo = pairs;
        while let Some((from, to)) = todo.pop() {
            if cancel.load(Relaxed) { return; }
            let (Ok(a), Ok(b)) = (fs::symlink_metadata(&from), fs::symlink_metadata(&to)) else { continue };
            if a.is_dir() && b.is_dir() {
                if let Ok(l) = fs::read_dir(&from) { todo.extend(l.flatten().map(|e| (e.path(), to.join(e.file_name())))); }
            } else { found(&from, &to, !a.is_dir() && !b.is_dir()); }
        }
    }

    // ---- walking ----

    fn walk(&self, pairs: Vec<(PathBuf, PathBuf)>) {
        for (a, b) in pairs { if !self.stopped() { self.scan_top(a, b); } }
        self.stats.scanned.store(true, Relaxed);
        self.queue.lock().unwrap().closed = true;
        self.more.notify_all();
    }

    fn scan_top(&self, from: PathBuf, to: PathBuf) {
        let meta = match fs::symlink_metadata(&from) { Ok(m) => m, Err(e) => return self.report(&from, e.into()) };
        if !meta.is_dir() { return self.push(Job { from: from.into(), to: to.into(), name: None, meta }); }
        if self.moving && self.try_rename(&from, &to, false).unwrap_or(false) { return self.renamed(&from, &to); }
        let mut top = None;                             // our own new folder: never copy it into itself
        let mut todo = vec![(from, to)];
        while let Some((from, to)) = todo.pop() {
            if self.stopped() { return; }
            if let Err(e) = self.scan_dir(from.clone(), to, &mut top, &mut todo) { self.report(&from, e); }
        }
    }

    fn renamed(&self, from: &Path, to: &Path) {
        self.note(Note::Renamed, from, to);
        self.stats.total_files.fetch_add(1, Relaxed);
        self.stats.files.fetch_add(1, Relaxed);
        self.stats.renamed.fetch_add(1, Relaxed);
    }

    fn scan_dir(&self, from: PathBuf, to: PathBuf, top: &mut Option<(u64, u64)>, todo: &mut Vec<(PathBuf, PathBuf)>) -> Result<(), Fail> {
        let before = fs::symlink_metadata(&from)?;      // emptying it will change its time
        let list = fs::read_dir(&from)?;                // unreadable folder: say so and make nothing
        match DirBuilder::new().mode(0o700).create(&to) {
            Ok(()) => { self.note(Note::Folder, &from, &to); self.dirs.lock().unwrap().push((from.clone(), to.clone())) }
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                // An existing folder is filled, and keeps its own permissions and time.
                if !fs::symlink_metadata(&to)?.is_dir() {
                    return Err(Fail::Conflict("something that is not a folder already has this name"));
                }
            }
            Err(e) => return Err(e.into()),
        }
        if self.moving { self.seen.lock().unwrap().push((from.clone(), to.clone(), before)); }
        if top.is_none() { let m = fs::metadata(&to)?; *top = Some((m.dev(), m.ino())); }
        let (from, to) = (Arc::new(from), Arc::new(to));
        let mut names: Vec<(u64, OsString)> = Vec::new();
        let mut list = list.fuse();
        loop {
            names.clear();
            for e in list.by_ref().take(BATCH) { let e = e?; names.push((e.ino(), e.file_name())); }
            if names.is_empty() { return Ok(()); }
            names.sort_unstable_by_key(|n| n.0);        // disk order: far fewer jumps on a hard disk
            for (_, name) in names.drain(..) {
                if self.stopped() { return Ok(()); }
                let path = from.join(&name);
                match fs::symlink_metadata(&path) {
                    Err(e) => self.report(&path, e.into()),
                    Ok(m) if m.is_dir() => {
                        if *top == Some((m.dev(), m.ino())) { continue; }
                        let to = to.join(&name);
                        if self.moving && self.try_rename(&path, &to, false).unwrap_or(false) { self.renamed(&path, &to); continue; }
                        todo.push((path, to));
                    }
                    Ok(meta) => self.push(Job { from: from.clone(), to: to.clone(), name: Some(name), meta }),
                }
            }
        }
    }

    fn push(&self, job: Job) {
        self.stats.total_files.fetch_add(1, Relaxed);
        let size = if job.meta.is_file() { job.meta.len() } else { 0 };
        self.stats.total_bytes.fetch_add(size, Relaxed);
        let mut q = self.queue.lock().unwrap();
        while q.small.len() + q.big.len() >= QUEUE && !self.stopped() { q = self.room.wait(q).unwrap(); }
        if size >= BIG { q.big.push_back(job) } else { q.small.push_back(job) }
        drop(q);
        self.more.notify_one();
    }

    // ---- copying ----

    fn next(&self) -> Option<(Job, bool)> {
        let mut q = self.queue.lock().unwrap();
        loop {
            if self.stopped() { return None; }
            if !q.big_busy {
                if let Some(j) = q.big.pop_front() { q.big_busy = true; self.room.notify_one(); return Some((j, true)); }
            }
            if let Some(j) = q.small.pop_front() { self.room.notify_one(); return Some((j, false)); }
            if q.closed && q.big.is_empty() { return None; }
            q = self.more.wait(q).unwrap();
        }
    }

    fn work(&self) {
        let mut buf = Vec::new();                       // only filled if the kernel cannot copy by itself
        while let Some((job, big)) = self.next() {
            let (from, to) = job.paths();
            match self.copy_item(&from, &to, &job.meta, &mut buf) {
                Ok(()) => { self.stats.files.fetch_add(1, Relaxed); }
                Err(f) => self.report(&from, f),
            }
            if big { self.queue.lock().unwrap().big_busy = false; self.more.notify_all(); }
        }
    }

    fn copy_item(&self, from: &Path, to: &Path, meta: &Metadata, buf: &mut Vec<u8>) -> Result<(), Fail> {
        let there = match fs::symlink_metadata(to) {
            Ok(m) => Some(m),
            Err(e) if e.kind() == io::ErrorKind::NotFound => None,
            Err(e) => return Err(e.into()),
        };
        if let Some(t) = &there {
            let existing = match self.existing {
                Existing::Skip if self.except.contains(to) => Existing::Overwrite,
                Existing::Overwrite if self.except.contains(to) => Existing::Skip,
                e => e,
            };
            if existing == Existing::Skip {
                self.stats.skipped.fetch_add(1, Relaxed);
                if meta.is_file() { self.stats.bytes.fetch_add(meta.len(), Relaxed); }
                if self.moving { self.kept.lock().unwrap().insert(from.into()); }
                return Ok(());
            }
            if t.is_dir() { return Err(Fail::Conflict("a folder already has this name")); }
            if existing == Existing::Refuse { return Err(Fail::Conflict("already exists")); }
            if t.dev() == meta.dev() && t.ino() == meta.ino() { return Err(Fail::Text("is the same file as the target")); }
        }
        if self.moving {
            if self.try_rename(from, to, there.is_some())? {
                self.note(if there.is_some() { Note::RenamedOver } else { Note::Renamed }, from, to);
                self.stats.renamed.fetch_add(1, Relaxed);
                if meta.is_file() { self.stats.bytes.fetch_add(meta.len(), Relaxed); }
                return Ok(());
            }
            self.copied.store(true, Relaxed);
        }
        // A file that is being replaced stays whole until its successor is complete, and a big file
        // only gets its real name when it is, so a power cut cannot leave a half that looks finished.
        let temp = (there.is_some() || meta.is_file() && meta.len() >= BIG).then(|| {
            let n = self.part.fetch_add(1, Relaxed);
            to.with_file_name(format!(".future-copy-{}-{n}.part", std::process::id()))
        });
        let out = temp.as_deref().unwrap_or(to);
        let kind = meta.file_type();
        if kind.is_file() {
            let src = retry(|| OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(from))?;
            let meta = src.metadata()?;
            if !meta.is_file() { return Err(Fail::Text("changed while it was being copied")); }
            let dst = retry(|| OpenOptions::new().write(true).create_new(true).mode(0o600).open(out))?;
            let done = self.copy_data(&src, &dst, &meta, buf).and_then(|()| Ok(self.keep_attributes(&src, &dst, &meta, true)?));
            if let Err(e) = done { drop(dst); let _ = fs::remove_file(out); return Err(e); }
        } else if kind.is_symlink() {
            symlink(fs::read_link(from)?, out).map_err(|e| match e.raw_os_error() {
                Some(libc::EPERM | libc::EOPNOTSUPP) => Fail::Text("is a link, and the target disk cannot hold links"),
                _ => Fail::Io(e),
            })?;
            if sys::set_link_times(out, meta).is_err() { self.stats.warnings.fetch_add(1, Relaxed); }
        } else if kind.is_fifo() {
            sys::make_fifo(out, meta.mode() & 0o777)?;
            let _ = sys::set_link_times(out, meta);
        } else {
            return Err(Fail::Text("is a device or socket, which cannot be copied"));
        }
        // The file cache would swallow gigabytes and call them copied, long before a stick has them.
        if self.stick.load(Relaxed) && meta.is_file() && meta.len() < BIG
            && self.unwritten.fetch_add(meta.len(), Relaxed) + meta.len() >= UNWRITTEN {
            self.unwritten.store(0, Relaxed);
            sys::flush_disk(out)?;
        }
        if let Some(t) = &temp {
            let done = if there.is_some() { fs::rename(t, to) } else { sys::rename_new(t, to) };
            if let Err(e) = done { let _ = fs::remove_file(t); return Err(e.into()); }
        }
        if let Some(l) = &self.log {
            use std::os::unix::ffi::OsStrExt;
            let (a, b) = (from.as_os_str().as_bytes(), to.as_os_str().as_bytes());
            if there.is_some() { l.add(Note::Over, &[b]); } else { l.add(Note::Copied, &[a, b, undo::stamp(&fs::symlink_metadata(to)?).as_bytes()]); }
        }
        Ok(())
    }

    fn count(&self, n: u64) -> Result<(), Fail> {
        self.stats.bytes.fetch_add(n, Relaxed);
        if self.stopped() { Err(Fail::Stopped) } else { Ok(()) }
    }

    fn copy_data(&self, src: &File, dst: &File, meta: &Metadata, buf: &mut Vec<u8>) -> Result<(), Fail> {
        let size = meta.len();
        if size > 0 && !self.no_reflink.load(Relaxed) {
            match sys::reflink(src, dst) {
                Ok(()) => return self.count(size),
                Err(e) if e.raw_os_error() == Some(libc::ENOSPC) => return Err(e.into()),
                Err(_) => self.no_reflink.store(true, Relaxed),     // different disks or no support: stop asking
            }
        }
        let sparse = size > 0 && meta.blocks() * 512 < size;
        if size >= BIG && !sparse {
            match sys::reserve(dst, size) {
                Err(e) if matches!(e.raw_os_error(), Some(libc::ENOSPC | libc::EDQUOT | libc::EFBIG)) => return Err(e.into()),
                Ok(()) if sys::likes_direct(dst) => return self.copy_direct(src, dst, size),
                _ => {}
            }
        }
        let mut at = 0;
        while at < size {
            let (a, b) = if sparse {
                match sys::next_data(src, at, size) {
                    Ok(Some(x)) => x,
                    Ok(None) => (size, size),
                    Err(_) => (at, size),
                }
            } else { (at, size) };
            self.count(a - at)?;
            if !self.copy_part(src, dst, a, b, buf)? { return Err(Fail::Text("became shorter while it was being copied")); }
            at = b;
        }
        if sparse { dst.set_len(size)?; }
        if size == 0 {                                  // files in /proc say 0 but have contents
            let (mut r, mut w) = (src, dst);
            buf.resize(1 << 16, 0);
            loop {
                let n = retry(|| r.read(buf))?;
                if n == 0 { break; }
                w.write_all(&buf[..n])?;
                self.count(0)?;
            }
        }
        Ok(())
    }

    /// Big files go straight from disk to disk, past the kernel's file cache. That takes about a tenth
    /// of the processor time, and does not push other programs' files out of memory.
    fn copy_direct(&self, src: &File, dst: &File, size: u64) -> Result<(), Fail> {
        use std::os::unix::fs::FileExt;
        dst.set_len(size)?;
        // Not every source disk can do this; then only the writing is direct.
        let (a, b) = (sys::reopen_direct(src, false).ok(), sys::reopen_direct(dst, true).ok());
        // Odd alignment rules, or the uneven end of the file: that piece takes the normal way.
        let odd = |e: &io::Error| e.raw_os_error() == Some(libc::EINVAL);
        let next = AtomicU64::new(0);
        let copy = || -> Result<(), Fail> {
            let mut v = vec![0u8; PIECE as usize + PAGE];
            let k = v.as_ptr().align_offset(PAGE);
            let buf = &mut v[k..k + PIECE as usize];
            loop {
                let at = next.fetch_add(PIECE, Relaxed);
                if at >= size { return Ok(()); }
                let len = PIECE.min(size - at) as usize;
                let mut got = 0;
                while got < len {
                    let pos = at + got as u64;
                    let n = match &a {
                        Some(a) if got % PAGE == 0 => match retry(|| a.read_at(&mut buf[got..], pos)) {
                            Err(e) if odd(&e) => retry(|| src.read_at(&mut buf[got..], pos)),
                            r => r,
                        },
                        _ => retry(|| src.read_at(&mut buf[got..], pos)),
                    }?;
                    if n == 0 { return Err(Fail::Text("became shorter while it was being copied")); }
                    got += n;
                }
                let done = match &b { Some(b) if len % PAGE == 0 => b.write_all_at(&buf[..len], at), _ => dst.write_all_at(&buf[..len], at) };
                match done { Err(e) if odd(&e) => dst.write_all_at(&buf[..len], at)?, r => r? }
                self.count(len as u64)?;
            }
        };
        let guarded = || { let r = copy(); if r.is_err() { next.store(size, Relaxed); } r };
        std::thread::scope(|s| {
            let others: Vec<_> = (1..PIECES).map(|_| s.spawn(guarded)).collect();
            let mine = guarded();
            others.into_iter().map(|t| t.join().unwrap()).fold(mine, |a, b| a.and(b))
        })
    }

    /// Copies bytes a..b. False if the file ended early.
    fn copy_part(&self, src: &File, dst: &File, a: u64, b: u64, buf: &mut Vec<u8>) -> Result<bool, Fail> {
        use std::os::unix::fs::FileExt;
        let (mut at, mut in_kernel) = (a, true);
        let (mut before, mut sent, stick) = (a, a, self.stick.load(Relaxed) && b - a >= BIG);
        while at < b {
            let want = STEP.min(b - at) as usize;
            let n = if in_kernel {
                match retry(|| sys::copy_range(src, dst, at, want)) {
                    Ok(0) => { in_kernel = false; continue; }       // some odd filesystems say 0: read it to be sure
                    Ok(n) => n,
                    Err(e) if matches!(e.raw_os_error(), Some(libc::EXDEV | libc::EINVAL | libc::ENOSYS | libc::EOPNOTSUPP | libc::EPERM)) => {
                        in_kernel = false;
                        continue;
                    }
                    Err(e) => return Err(e.into()),
                }
            } else {
                buf.resize(1 << 20, 0);
                let len = want.min(buf.len());
                let n = retry(|| src.read_at(&mut buf[..len], at))?;
                if n == 0 { return Ok(false); }
                dst.write_all_at(&buf[..n], at)?;
                n
            } as u64;
            at += n;
            if stick && at - sent >= STEP {                 // one step on its way to the stick, one being filled
                sys::write_out(dst, sent, at - sent, false)?;
                if sent > before { sys::write_out(dst, before, sent - before, true)?; }
                (before, sent) = (sent, at);
            }
            self.count(n)?;
        }
        if stick { sys::write_out(dst, before, b - before, true)?; }
        Ok(true)
    }

    fn keep_attributes(&self, src: &File, dst: &File, meta: &Metadata, file: bool) -> io::Result<()> {
        let mut ok = sys::copy_xattrs(src, dst);
        let mut mode = meta.mode() & 0o7777;
        let now = dst.metadata()?;
        if (now.uid(), now.gid()) != (meta.uid(), meta.gid()) && fchown(dst, Some(meta.uid()), Some(meta.gid())).is_err() {
            if file { mode &= 0o1777; }                 // never hand "run as owner" to a different owner
        }
        // FAT and some network disks cannot store these. The contents are safe, so it is only a warning.
        ok &= dst.set_permissions(Permissions::from_mode(mode)).is_ok();
        ok &= sys::set_times(dst, meta).is_ok();
        if !ok { self.stats.warnings.fetch_add(1, Relaxed); }
        Ok(())
    }

    fn finish_dir(&self, from: &Path, to: &Path) -> io::Result<()> {
        let (a, b) = (File::open(from)?, File::open(to)?);
        let m = a.metadata()?;
        self.keep_attributes(&a, &b, &m, false)
    }
}
