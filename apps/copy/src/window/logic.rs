// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Everything the window decides about words, names and numbers. Nothing here draws or copies.
use crate::engine::{Outcome, Stats};
use std::collections::{HashSet, VecDeque};
use std::ffi::{OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::Ordering::Relaxed;
use std::time::{Duration, Instant};

pub fn reason(kind: &str, message: &str) -> String {
    match kind {
        "exists" => "Something with this name is already there.",
        "permission" => "You don't have permission to read or change this.",
        "blocked" => "Blocked. It is protected, or Future Shield found a threat in it.",
        "missing" => "It is not there any more.",
        "read-only" => "The disk can only be read, not written to.",
        "too-big" => "This file is too big for that disk. USB sticks often stop at 4 GB for each file.",
        "disk-fault" => "The disk could not be read or written. It may be damaged.",
        "name" => "That disk cannot store this name.",
        "full" => "The disk is full.",
        _ => return sentence(message),
    }.into()
}

/// The system's own words, as a sentence.
pub fn sentence(message: &str) -> String {
    let m = message.split(" (os error").next().unwrap_or("");
    if ["is ", "has ", "changed", "became"].iter().any(|s| m.starts_with(s)) { return format!("It {m}."); }
    let mut c = m.chars();
    c.next().map_or(String::new(), |f| format!("{}{}.", f.to_uppercase(), c.as_str()))
}

pub fn human(n: u64) -> String {
    if n < 1000 { return format!("{n} bytes"); }
    let mut n = n as f64;
    for unit in ["KB", "MB", "GB"] {
        n /= 1000.0;
        if n < 999.5 { return if n >= 10.0 || unit == "KB" { format!("{n:.0} {unit}") } else { format!("{n:.1} {unit}") }; }
    }
    format!("{:.1} TB", n / 1000.0)
}

pub fn thousands(n: u64) -> String {
    let s = n.to_string();
    let mut o = String::new();
    for (i, c) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 { o.push(','); }
        o.push(c);
    }
    o
}

pub fn count(n: u64, one: &str) -> String {
    if n == 1 { format!("1 {one}") } else { format!("{} {one}s", thousands(n)) }
}

fn was(n: u64) -> &'static str { if n == 1 { "was" } else { "were" } }

pub fn time_left(seconds: f64) -> String {
    if seconds < 5.0 { return "a few seconds left".into(); }
    if seconds < 55.0 { return format!("about {} seconds left", (seconds / 5.0).round() as u64 * 5); }
    let m = ((seconds / 60.0).round() as u64).max(1);
    if m < 60 { return format!("about {} left", count(m, "minute")); }
    format!("about {} left", count((m as f64 / 60.0).round() as u64, "hour"))
}

/// A name that is safe to show: no line breaks and nothing that turns the text around.
pub fn shown(path: &Path) -> String {
    path.to_string_lossy().chars()
        .map(|c| if c.is_control() || matches!(c, '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}') { '\u{fffd}' } else { c })
        .collect()
}

pub fn base_name(path: &Path) -> String {
    let full = std::path::absolute(path).unwrap_or_else(|_| path.into());
    full.file_name().map_or_else(|| shown(&full), |n| shown(Path::new(n)))
}

#[derive(Debug, PartialEq, Default, Clone)]
pub struct Clip { pub files: Vec<PathBuf>, pub cut: bool, pub elsewhere: usize,
    /// Every item as it was on the clipboard, for handing them all to the normal copy.
    pub urls: Vec<String> }

/// Files on the clipboard, whether they were cut, and how many are not on this computer.
pub fn clipboard_files(uri_list: &[u8], cut: &[u8]) -> Clip {
    let mut c = Clip { cut: cut.trim_ascii() == b"1", ..Clip::default() };
    for line in uri_list.split(|&b| b == b'\n' || b == b'\r') {
        if line.is_empty() || line[0] == b'#' { continue; }
        c.urls.push(String::from_utf8_lossy(line).into());
        let path = line.strip_prefix(b"file://").map(|r| r.strip_prefix(b"localhost").unwrap_or(r)).filter(|r| r.first() == Some(&b'/'));
        match path {
            Some(p) => c.files.push(OsString::from_vec(unquote(p)).into()),
            None => c.elsewhere += 1,
        }
    }
    c
}

/// A file's path as an address, the way it goes on the clipboard.
pub fn address(path: &Path) -> String {
    path.as_os_str().as_bytes().iter().fold("file://".into(), |s: String, &b| {
        if b.is_ascii_alphanumeric() || b"/-._~".contains(&b) { s + (b as char).encode_utf8(&mut [0; 4]) } else { s + &format!("%{b:02X}") }
    })
}

fn unquote(s: &[u8]) -> Vec<u8> {
    let hex = |b: u8| (b as char).to_digit(16).map(|d| d as u8);
    let (mut o, mut i) = (Vec::with_capacity(s.len()), 0);
    while i < s.len() {
        if s[i] == b'%' && i + 2 < s.len() {
            if let (Some(a), Some(b)) = (hex(s[i + 1]), hex(s[i + 2])) { o.push(a * 16 + b); i += 3; continue; }
        }
        o.push(s[i]);
        i += 1;
    }
    o
}

/// "photo.jpg" becomes "photo (copy).jpg", then "photo (copy 2).jpg".
fn copy_name(path: &Path, taken: impl Fn(&OsStr) -> bool) -> OsString {
    let name = path.file_name().unwrap_or_default().as_bytes();
    let folder = path.symlink_metadata().is_ok_and(|m| m.is_dir());
    let mut at = if folder { name.len() } else { name.iter().rposition(|&b| b == b'.').filter(|&i| i > 0).unwrap_or(name.len()) };
    if !folder && name[..at].ends_with(b".tar") && at > 4 { at -= 4; }
    (1u32..).map(|n| {
        let mid = if n == 1 { " (copy)".into() } else { format!(" (copy {n})") };
        OsString::from_vec([&name[..at], mid.as_bytes(), &name[at..]].concat())
    }).find(|n| !taken(n)).unwrap()
}

#[derive(Debug, PartialEq, Clone)]
pub struct Job { pub sources: Vec<OsString>, pub target: PathBuf }

/// One run for everything, plus one for each file copied next to itself, which needs a new name.
pub fn plan(sources: &[PathBuf], folder: &Path, moving: bool) -> VecDeque<Job> {
    let here = folder.canonicalize().ok();
    let is_beside = |s: &PathBuf| here.is_some() && std::path::absolute(s).ok().and_then(|p| p.parent()?.canonicalize().ok()) == here;
    let (beside, rest): (Vec<_>, Vec<_>) = sources.iter().cloned().partition(is_beside);
    let mut jobs = VecDeque::new();
    if !rest.is_empty() { jobs.push_back(Job { sources: rest.into_iter().map(Into::into).collect(), target: folder.into() }); }
    if moving { return jobs; }                      // moving something to where it already is: nothing to do
    let mut used = HashSet::new();
    for s in beside {
        let name = copy_name(&s, |n| used.contains(n) || folder.join(n).symlink_metadata().is_ok());
        jobs.push_back(Job { sources: vec![s.into()], target: folder.join(&name) });
        used.insert(name);
    }
    jobs
}

/// What is known about two files with the same name, to help choose.
pub fn compare(new: &Path, old: &Path) -> String {
    use std::os::unix::fs::MetadataExt;
    let (Ok(a), Ok(b)) = (new.symlink_metadata(), old.symlink_metadata()) else { return String::new() };
    let age = match a.mtime() - b.mtime() { 3.. => "newer", -2..=2 => "just as old", _ => "older" };
    let size = if a.len() == b.len() { format!("the same size, {}", human(a.len())) } else { format!("{} instead of {}", human(a.len()), human(b.len())) };
    format!("The new one is {age} and has {size}.").replace("has the", "is the")
}

/// How far one run has come.
#[derive(Default, Clone, Debug)]
pub struct Progress {
    pub files: u64, pub total_files: u64, pub bytes: u64, pub total_bytes: u64,
    pub counted: bool, pub tidying: bool, pub settling: bool,
    pub skipped: u64, pub errors: u64, pub warnings: u64, pub renamed: u64,
    marks: VecDeque<(Instant, u64)>,
}

impl Progress {
    pub fn read(&mut self, s: &Stats, now: Instant) {
        self.counted = s.scanned.load(Relaxed);     // first: once it is set, the totals below are final
        self.tidying = s.tidying.load(Relaxed);
        self.settling = s.settling.load(Relaxed);
        for (to, from) in [(&mut self.files, &s.files), (&mut self.total_files, &s.total_files), (&mut self.bytes, &s.bytes),
            (&mut self.total_bytes, &s.total_bytes), (&mut self.skipped, &s.skipped), (&mut self.errors, &s.errors),
            (&mut self.warnings, &s.warnings), (&mut self.renamed, &s.renamed)] { *to = from.load(Relaxed); }
        self.mark(now);
    }

    fn mark(&mut self, now: Instant) {
        while self.marks.front().is_some_and(|m| now.duration_since(m.0) >= Duration::from_secs(5)) { self.marks.pop_front(); }
        self.marks.push_back((now, self.bytes));
    }

    /// Bytes a second over the last few seconds.
    pub fn speed(&self) -> f64 {
        let (Some(a), Some(b)) = (self.marks.front(), self.marks.back()) else { return 0.0 };
        let t = b.0.duration_since(a.0).as_secs_f64();
        if t >= 0.3 { b.1.saturating_sub(a.1) as f64 / t } else { 0.0 }
    }

    /// Between 0 and 1, or None while the total is not known.
    pub fn fraction(&self) -> Option<f64> {
        if !self.counted || self.tidying || self.settling { return None; }
        let all = |bytes: u64, files: u64| bytes as f64 + files as f64 * 20_000.0;      // small files cost something too
        let total = all(self.total_bytes, self.total_files);
        Some(if total > 0.0 { (all(self.bytes, self.files) / total).min(1.0) } else { 1.0 })
    }

    pub fn detail(&self) -> String {
        if self.tidying { return "Checking the copies and removing the originals…".into(); }
        if self.settling { return "Finishing. Please don't unplug it yet…".into(); }
        if !self.counted { return format!("{} done, still counting…", count(self.files, "file")); }
        let mut s = format!("{} of {} · {} of {}", thousands(self.files), count(self.total_files, "file"), human(self.bytes), human(self.total_bytes));
        let speed = self.speed();
        if speed > 0.0 {
            s += &format!(" · {} a second", human(speed as u64));
            let left = self.total_bytes.saturating_sub(self.bytes);
            if left > 0 { s += &format!(" · {}", time_left(left as f64 / speed)); }
        }
        s
    }

    /// The headline when an undo is over.
    pub fn undo_headline(&self, outcome: Outcome, moved: bool) -> String {
        let (items, done) = (if moved { count(self.files, "item") } else { count(self.files, "copied file") }, if moved { "moved back" } else { "removed again" });
        match outcome {
            Outcome::Cancelled => "Cancelled. Undo again to finish.".into(),
            Outcome::Full => "The disk is full, so not everything could be moved back.".into(),
            Outcome::Ok => format!("Undone. {items} {} {done}.", was(self.files)),
            _ if self.files == 0 => format!("{} could not be undone.", count(self.errors, "item")),
            _ => format!("{} could not be undone. {items} {} {done}.", count(self.errors, "item"), was(self.files)),
        }
    }

    /// The headline when it is over.
    pub fn headline(&self, outcome: Outcome, moving: bool) -> String {
        let done = if moving { "moved" } else { "copied" };
        let files = count(self.files, "file");
        match outcome {
            Outcome::Ok if self.skipped > 0 => format!("Done. {} already there {} left alone.", count(self.skipped, "file"), was(self.skipped)),
            Outcome::Ok => if moving { "Moved." } else { "Copied." }.into(),
            Outcome::Cancelled if self.files == 0 => format!("Cancelled. Nothing was {done}."),
            Outcome::Cancelled if moving && self.tidying => "Cancelled. Everything was copied, but some originals may still be there too.".into(),
            Outcome::Cancelled if moving && self.renamed > 0 => format!("Cancelled. {} {} already moved.", count(self.renamed, "item"), was(self.renamed)),
            Outcome::Cancelled if moving => "Cancelled. No originals were removed.".into(),
            Outcome::Cancelled => format!("Cancelled. {files} {} already copied.", was(self.files)),
            Outcome::Full if moving && self.renamed > 0 => format!("The disk is full. {} {} moved. The other originals are all still there.", count(self.renamed, "item"), was(self.renamed)),
            Outcome::Full if moving => "The disk is full. Your originals are all still there.".into(),
            Outcome::Full => format!("The disk is full. {files} fitted."),
            Outcome::Errors | Outcome::Exists => {
                let rest = if self.files > 0 { format!(" The other {files} {}.", was(self.files)) } else { String::new() };
                format!("{} could not be {done}.{rest}", count(self.errors, "item"))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(files: u64, total_files: u64, bytes: u64, total_bytes: u64) -> Progress {
        Progress { files, total_files, bytes, total_bytes, counted: true, ..Default::default() }
    }

    #[test]
    fn speed_and_time_left() {
        let (mut p, t) = (at(0, 10, 0, 1_000_000_000), Instant::now());
        for i in 0..11 { p.bytes = i * 50_000_000; p.mark(t + Duration::from_millis(500 * i)); }
        assert_eq!(p.speed(), 100_000_000.0);
        assert_eq!(p.detail(), "0 of 10 files · 500 MB of 1.0 GB · 100 MB a second · about 5 seconds left");
    }

    #[test]
    fn fraction() {
        let mut p = Progress::default();
        assert!(p.fraction().is_none() && p.detail().contains("still counting"));
        p.counted = true;
        assert_eq!(p.fraction(), Some(1.0));                            // only empty folders
        assert_eq!(at(5, 10, 0, 0).fraction(), Some(0.5));              // empty files count too
        assert!(Progress { tidying: true, ..at(1, 1, 1, 1) }.fraction().is_none());
        let p = Progress { settling: true, ..at(1, 1, 1, 1) };
        assert!(p.fraction().is_none() && p.detail().contains("don't unplug"));
    }

    #[test]
    fn sticks_are_recognised() {
        let t = std::env::temp_dir().join(format!("future-copy-sys-{}", std::process::id()));
        let blocks = t.join("class");
        let add = |place: &str, name: &str, removable: &str| {
            let d = t.join(place); std::fs::create_dir_all(d.join("slaves")).unwrap(); std::fs::write(d.join("removable"), removable).unwrap();
            std::fs::create_dir_all(&blocks).unwrap(); std::os::unix::fs::symlink(d, blocks.join(name)).unwrap();
        };
        add("pci/usb2/2-1/block/sdb/sdb1", "sdb1", "0"); add("pci/ata1/block/sda", "sda", "0"); add("pci/ata2/block/sdc", "sdc", "1\n");
        add("mmc_host/mmc0/block/mmcblk0", "mmcblk0", "0"); add("virtual/block/dm-0", "dm-0", "0"); add("virtual/block/dm-1", "dm-1", "0");
        for (dm, under) in [("dm-0", "sdb1"), ("dm-1", "sda")] { std::fs::write(t.join(format!("virtual/block/{dm}/slaves/{under}")), "").unwrap(); }
        for (disk, yes) in [("sdb1", true), ("sda", false), ("sdc", true), ("mmcblk0", true), ("dm-0", true), ("dm-1", false), ("gone", false)] {
            assert_eq!(crate::sys::plugged_in(&blocks, disk.as_ref(), 0), yes, "{disk}");
        }
        std::fs::remove_dir_all(t).unwrap();
        assert!(!crate::sys::pulls_out(std::path::Path::new("/proc")));
    }

    #[test]
    fn numbers_in_words() {
        for (n, s) in [(0, "0 bytes"), (999, "999 bytes"), (1500, "2 KB"), (999_999, "1.0 MB"), (12_400_000, "12 MB"), (2_147_483_648, "2.1 GB"), (3_000_000_000_000, "3.0 TB")] { assert_eq!(human(n), s); }
        for (n, s) in [(2.0, "a few seconds left"), (31.0, "about 30 seconds left"), (60.0, "about 1 minute left"), (600.0, "about 10 minutes left"), (7300.0, "about 2 hours left")] { assert_eq!(time_left(n), s); }
        assert_eq!((count(1, "file"), count(1_234_567, "file")), ("1 file".into(), "1,234,567 files".into()));
    }

    #[test]
    fn errors_in_plain_words() {
        assert_eq!(reason("permission", "Permission denied (os error 13)"), "You don't have permission to read or change this.");
        assert_eq!(reason("other", "is a device or socket, which cannot be copied"), "It is a device or socket, which cannot be copied.");
        assert_eq!(reason("other", "Host is down (os error 112)"), "Host is down.");
    }

    #[test]
    fn headlines() {
        let p = Progress::default;
        let three = || Progress { files: 3, ..p() };
        for (q, o, moving, text) in [
            (p(), Outcome::Ok, false, "Copied."), (p(), Outcome::Ok, true, "Moved."),
            (Progress { skipped: 1, ..p() }, Outcome::Ok, false, "Done. 1 file already there was left alone."),
            (p(), Outcome::Cancelled, false, "Cancelled. Nothing was copied."),
            (three(), Outcome::Cancelled, true, "Cancelled. No originals were removed."),
            (three(), Outcome::Cancelled, false, "Cancelled. 3 files were already copied."),
            (Progress { renamed: 2, ..three() }, Outcome::Cancelled, true, "Cancelled. 2 items were already moved."),
            (Progress { tidying: true, ..three() }, Outcome::Cancelled, true, "Cancelled. Everything was copied, but some originals may still be there too."),
            (p(), Outcome::Full, true, "The disk is full. Your originals are all still there."),
            (three(), Outcome::Full, false, "The disk is full. 3 files fitted."),
            (Progress { errors: 3, files: 4, ..p() }, Outcome::Errors, false, "3 items could not be copied. The other 4 files were."),
            (Progress { errors: 1, ..p() }, Outcome::Errors, true, "1 item could not be moved."),
        ] { assert_eq!(q.headline(o, moving), text); }
    }

    #[test]
    fn clipboard() {
        let f = |a: &[u8], b: &[u8]| { let c = clipboard_files(a, b); (c.files, c.cut, c.elsewhere) };
        assert_eq!(f("file:///home/a%20b/%C3%BC.txt\r\n# note\r\nfile://localhost/x\r\n".as_bytes(), b""), (vec!["/home/a b/ü.txt".into(), "/x".into()], false, 0));
        assert_eq!(f(b"file:///a\n", b"1"), (vec!["/a".into()], true, 0));
        assert_eq!(f(b"smb://pc/a\nfile:///a\ntrash:/b\nfile://pc/c", b"0"), (vec!["/a".into()], false, 3));
        for p in ["/a b/ü%41#?.txt", "/x"] { assert_eq!(clipboard_files(address(Path::new(p)).as_bytes(), b"").files, [PathBuf::from(p)]); }
        assert_eq!(f(b"file:///bad%FF\nfile:///100%\nfile:///%41", b"").0, vec![PathBuf::from(OsString::from_vec(b"/bad\xff".to_vec())), "/100%".into(), "/A".into()]);
    }

    #[test]
    fn names_that_try_to_mislead() {
        assert_eq!(shown(Path::new("a\nb\u{202e}gpj.exe")), "a\u{fffd}b\u{fffd}gpj.exe");
        assert_eq!((base_name(Path::new("/x/y/")), base_name(Path::new("/"))), ("y".into(), "/".into()));
    }

    #[test]
    fn copies_next_to_themselves() {
        let d = std::env::temp_dir().join(format!("fc-logic-{}", std::process::id()));
        std::fs::create_dir_all(d.join("v1.5")).unwrap();
        for n in ["a.txt", "a (copy).txt", "b.tar.gz", ".hidden"] { std::fs::write(d.join(n), "").unwrap(); }
        let own: Vec<PathBuf> = ["a.txt", "b.tar.gz", "v1.5", ".hidden"].iter().map(|n| d.join(n)).collect();
        let mut all = own.clone();
        all.push("/etc/hosts".into());
        let jobs = plan(&all, &d, false);
        assert_eq!(jobs[0], Job { sources: vec!["/etc/hosts".into()], target: d.clone() });
        let names: Vec<_> = jobs.iter().skip(1).map(|j| base_name(&j.target)).collect();
        assert_eq!(names, ["a (copy 2).txt", "b (copy).tar.gz", "v1.5 (copy)", ".hidden (copy)"]);
        assert!(plan(&own, &d, true).is_empty());
        std::fs::remove_dir_all(&d).unwrap();
    }
}
