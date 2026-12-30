// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Undo for the last copy or move. While copying, a small log notes each thing that was made or moved;
//! undoing reads it backwards. It only ever removes a copy that nobody has changed and whose original is still there.
use super::{Engine, Fail};
use std::collections::HashSet;
use std::ffi::OsStr;
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufWriter, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::{Arc, Mutex};

const HEAD: &[u8] = b"future-copy-undo 1\0";

/// What one line of the log says. Behind the letter come its fields, each ending in a zero byte.
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Note {
    Target = b'T' as isize,                 // folder: where it all went
    Folder = b'D' as isize,                 // original, copy: a folder that was not there before
    Copied = b'C' as isize,                 // original, copy, size and time: a file that was not there before
    Over = b'O' as isize,                   // copy: it replaced something, which cannot come back
    Renamed = b'R' as isize,                // original, now: moved in one step
    RenamedOver = b'X' as isize,            // the same, and it replaced something
    Removed = b'M' as isize,                // original, copy: moved by copying; the original was then deleted
    Emptied = b'Y' as isize,                // original, copy, permissions and time: a folder deleted because everything in it was moved
}

impl Note {
    fn of(b: u8) -> Option<(Note, usize)> {
        use Note::*;
        Some(match b { b'T' => (Target, 1), b'D' => (Folder, 2), b'C' => (Copied, 3), b'O' => (Over, 1), b'R' => (Renamed, 2), b'X' => (RenamedOver, 2),
            b'M' => (Removed, 2), b'Y' => (Emptied, 3), _ => return None })
    }
}

/// Half-written logs of copies that were killed. Those of copies still running stay.
fn clear_leftovers(last: &Path) {
    let (Some(dir), Some(name)) = (last.parent(), last.file_name()) else { return };
    for e in fs::read_dir(dir).into_iter().flatten().flatten() {
        let n = e.file_name();
        let Some(pid) = n.as_bytes().strip_prefix(name.as_bytes()).and_then(|r| r.strip_prefix(b".")) else { continue };
        let number = !pid.is_empty() && pid.iter().all(u8::is_ascii_digit);
        if number && !there(&Path::new("/proc").join(OsStr::from_bytes(pid))) { let _ = fs::remove_file(e.path()); }
    }
}

/// Written during one operation; only becomes "the last one" when `keep` is called.
pub struct Log { file: Mutex<BufWriter<File>>, new: PathBuf, last: PathBuf, any: AtomicBool, broken: AtomicBool }

impl Log {
    /// `last` is where the log of the last operation lives.
    pub fn create(last: &Path, moving: bool) -> io::Result<Log> {
        if let Some(d) = last.parent() { fs::create_dir_all(d)?; }
        let mut name = last.as_os_str().to_owned();
        name.push(format!(".{}", std::process::id()));
        let new = PathBuf::from(name);
        clear_leftovers(last);
        let _ = fs::remove_file(&new);
        let mut file = BufWriter::new(OpenOptions::new().write(true).create_new(true).mode(0o600).open(&new)?);
        file.write_all(HEAD)?;
        file.write_all(if moving { b"move\0" } else { b"copy\0" })?;
        Ok(Log { file: Mutex::new(file), new, last: last.into(), any: AtomicBool::new(false), broken: AtomicBool::new(false) })
    }

    pub fn add(&self, note: Note, fields: &[&[u8]]) {
        let mut f = self.file.lock().unwrap();
        let mut all = || -> io::Result<()> {
            f.write_all(&[note as u8])?;
            for x in fields { f.write_all(x)?; f.write_all(&[0])?; }
            Ok(())
        };
        if all().is_err() { self.broken.store(true, Relaxed); }
        if note != Note::Target { self.any.store(true, Relaxed); }
    }

    pub(super) fn paths(&self, note: Note, a: &Path, b: &Path) { self.add(note, &[a.as_os_str().as_bytes(), b.as_os_str().as_bytes()]); }

    /// The operation is over. True if there is now something to undo.
    pub fn keep(&self) -> bool {
        if !self.any.load(Relaxed) { return false; }
        // With gaps in it, it would be worse than none; and an older one is no longer the last one.
        let whole = self.file.lock().unwrap().flush().is_ok() && !self.broken.load(Relaxed);
        if whole && fs::rename(&self.new, &self.last).is_ok() { return true; }
        let _ = fs::remove_file(&self.last);
        false
    }
}

impl Drop for Log { fn drop(&mut self) { let _ = fs::remove_file(&self.new); } }

type Entry<'a> = (Note, [&'a [u8]; 3]);

fn field<'a>(rest: &mut &'a [u8]) -> Option<&'a [u8]> {
    let all = *rest;
    let n = all.iter().position(|&b| b == 0)?;
    *rest = &all[n + 1..];
    Some(&all[..n])
}

/// None if this is not a complete log.
fn parse(log: &[u8]) -> Option<(bool, Vec<Entry<'_>>)> {
    let mut rest = log.strip_prefix(HEAD)?;
    let moving = match field(&mut rest)? { b"move" => true, b"copy" => false, _ => return None };
    let mut all = Vec::new();
    while let Some(&k) = rest.first() {
        let (note, n) = Note::of(k)?;
        rest = &rest[1..];
        let mut f: [&[u8]; 3] = [b""; 3];
        for x in f.iter_mut().take(n) { *x = field(&mut rest)?; }
        all.push((note, f));
    }
    Some((moving, all))
}

/// Whether the log is about a move, or None if it cannot be used.
pub fn was_move(log: &[u8]) -> Option<bool> { parse(log).map(|p| p.0) }

fn path(b: &[u8]) -> &Path { Path::new(OsStr::from_bytes(b)) }
fn there(p: &Path) -> bool { fs::symlink_metadata(p).is_ok() }

pub(super) fn looks(m: &fs::Metadata) -> String { format!("{} {} {}", m.mode() & 0o7777, m.mtime(), m.mtime_nsec()) }

/// Gives a folder made again the permissions and time it had.
fn look_again(folder: &Path, looks: &[u8]) -> Option<()> {
    let mut n = std::str::from_utf8(looks).ok()?.split(' ');
    let (mode, sec, nsec) = (n.next()?.parse().ok()?, n.next()?.parse().ok()?, n.next()?.parse().ok()?);
    let time = std::time::UNIX_EPOCH + std::time::Duration::new(sec, nsec);
    let f = File::open(folder).ok()?;
    f.set_permissions(fs::Permissions::from_mode(mode)).ok()?;
    f.set_times(fs::FileTimes::new().set_modified(time).set_accessed(time)).ok()
}

pub(super) fn stamp(m: &fs::Metadata) -> String { format!("{} {}.{:09}", m.len(), m.mtime(), m.mtime_nsec()) }

/// How undoing went, apart from what is in the engine's own numbers.
#[derive(Debug, PartialEq)]
pub enum Undone { Done { replaced: usize }, Gone(PathBuf), Unreadable }

impl Engine {
    /// Takes the logged operation back. This engine must be one for moving that refuses to replace anything.
    pub fn undo(self: &Arc<Self>, log: &[u8], threads: usize) -> Undone {
        let Some((_, all)) = parse(log) else { return Undone::Unreadable };
        let of = |k: &'static [Note]| all.iter().filter(move |e| k.contains(&e.0));
        // An unplugged disk is not the same as deleted files.
        if let Some(e) = of(&[Note::Target]).find(|e| !path(e.1[0]).is_dir()) { return Undone::Gone(path(e.1[0]).into()); }
        let back: Vec<(PathBuf, PathBuf)> = of(&[Note::Removed]).map(|e| (path(e.1[1]), path(e.1[0])))
            .filter(|(now, was)| there(now) || !there(was)).map(|(a, b)| (a.into(), b.into())).collect();
        let moved: HashSet<&[u8]> = of(&[Note::Removed]).map(|e| e.1[1]).collect();
        let steps = of(&[Note::Copied, Note::Renamed, Note::RenamedOver]).filter(|e| e.0 != Note::Copied || !moved.contains(e.1[1])).count();
        self.stats.total_files.fetch_add(steps as u64, Relaxed);

        let mut remade = Vec::new();
        for e in of(&[Note::Emptied]).rev() {           // the outer folders first
            let (was, now) = (path(e.1[0]), path(e.1[1]));
            if there(was) { continue; }
            match fs::create_dir_all(was) { Ok(()) => remade.push((now, was, e.1[2])), Err(e) => self.report(was, e.into()) }
        }
        for e in of(&[Note::Renamed, Note::RenamedOver]).rev() {
            if self.stopped() { break; }
            let (was, now) = (path(e.1[0]), path(e.1[1]));
            if !there(now) && there(was) { self.stats.files.fetch_add(1, Relaxed); continue; }      // already back, by an undo that was cancelled
            match crate::sys::rename_new(now, was) {
                Ok(()) => { self.stats.files.fetch_add(1, Relaxed); self.stats.renamed.fetch_add(1, Relaxed); }
                Err(x) if x.kind() == io::ErrorKind::AlreadyExists => self.report(was, Fail::Conflict("already exists")),
                Err(x) => self.report(now, x.into()),
            }
        }
        if back.is_empty() { self.stats.scanned.store(true, Relaxed); } else if !self.stopped() { self.run(back, threads, |_| {}); }
        for e in of(&[Note::Copied]).filter(|e| !moved.contains(e.1[1])) {
            if self.stopped() { break; }
            let (from, copy) = (path(e.1[0]), path(e.1[1]));
            match fs::symlink_metadata(copy) {
                Err(x) if x.kind() == io::ErrorKind::NotFound => {}
                Err(x) => { self.report(copy, x.into()); continue }
                Ok(m) if stamp(&m).as_bytes() != e.1[2] => { self.report(copy, Fail::Text("has been changed since, so it was kept")); continue }
                Ok(_) if !there(from) => { self.report(copy, Fail::Text("is now the only one, because the original is gone, so it was kept")); continue }
                Ok(_) => if let Err(x) = fs::remove_file(copy) { self.report(copy, x.into()); continue },
            }
            self.stats.files.fetch_add(1, Relaxed);
        }
        if !self.stopped() {
            for (now, was, looks) in remade.iter().rev() { let _ = self.finish_dir(now, was); look_again(was, looks); }
            for e in of(&[Note::Folder]).rev() { let _ = fs::remove_dir(path(e.1[1])); }     // stays if something is in it
        }
        Undone::Done { replaced: of(&[Note::Over, Note::RenamedOver]).count() }
    }
}

#[cfg(test)]
#[test]
fn leftovers_of_killed_copies_are_cleared() {
    let d = std::env::temp_dir().join(format!("future-copy-left-{}", std::process::id()));
    fs::create_dir_all(&d).unwrap();
    for n in ["undo", "undo.1", "undo.999999999", "undo.old", "undo.", "other.999999999"] { fs::write(d.join(n), "x").unwrap(); }
    drop(Log::create(&d.join("undo"), false).unwrap());
    let mut left: Vec<_> = fs::read_dir(&d).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
    left.sort();
    assert_eq!(left, ["other.999999999", "undo", "undo.", "undo.1", "undo.old"]);      // number 1 is always running
    fs::remove_dir_all(d).unwrap();
}
