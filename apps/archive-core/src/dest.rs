// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Where files are unpacked. Nothing is ever written outside the chosen folder, and if anything goes
//! wrong everything that was unpacked is taken away again (it has not been checked for viruses yet).
use crate::report::{damaged, fail, Fail, Kind, Named, Result};
use crate::sys;
use std::collections::{HashMap, HashSet};
use std::ffi::OsStr;
use std::fs::{File, OpenOptions, Permissions};
use std::io;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

#[derive(Default)]
struct Made {
    known: HashSet<PathBuf>,                              // folders that are safe to write in
    dirs: Vec<PathBuf>,                                   // folders we made, outermost first
    ours: HashSet<PathBuf>,
    files: Vec<PathBuf>,                                  // files we made (some still under a temporary name)
    swaps: Vec<(PathBuf, PathBuf)>,                       // temporary name -> the older file it replaces
    links: Vec<(PathBuf, Vec<u8>, i64)>,
    hard: Vec<(PathBuf, PathBuf)>,
    looks: HashMap<PathBuf, (Option<u32>, Option<i64>)>,  // permissions and dates of folders, set at the very end
    names: HashSet<PathBuf>,                              // everything that came out of the archive
    notes: Vec<String>,
}

pub struct Dest { root: PathBuf, made: Mutex<Made>, new_root: bool }
pub struct Out { pub file: File, at: PathBuf }

/// The place of an archive member below the folder; None is the folder itself. Refuses "/etc/x" and "../x".
pub fn clean(name: &[u8]) -> Result<Option<PathBuf>> {
    let bad = || Fail { kind: Kind::Unsafe, msg: format!("Blocked unsafe path in archive: {}", String::from_utf8_lossy(name)) };
    if name.starts_with(b"/") || name.contains(&0) { return Err(bad()); }
    let mut p = PathBuf::new();
    for part in name.split(|&b| b == b'/') {
        match part {
            b"" | b"." => {}
            b".." => if !p.pop() { return Err(bad()); },
            part => p.push(OsStr::from_bytes(part)),
        }
    }
    Ok((!p.as_os_str().is_empty()).then_some(p))
}

/// The same rule as before (Python's "data" filter): nobody else may write, and no special powers.
fn safe_mode(m: u32) -> u32 {
    let m = (m & 0o755) | 0o600;
    if m & 0o100 == 0 { m & !0o111 } else { m }
}

/// Where a path really leads, following links, even if the last part does not exist.
fn really(p: &Path) -> Option<PathBuf> {
    let (mut at, mut left, mut hops) = (PathBuf::from("/"), p.components().map(|c| c.as_os_str().to_owned()).rev().collect::<Vec<_>>(), 0);
    while let Some(c) = left.pop() {
        match Path::new(&c).components().next() {
            None | Some(Component::CurDir) => {}
            Some(Component::RootDir) => at = PathBuf::from("/"),
            Some(Component::ParentDir) => { at.pop(); }
            _ => {
                let next = at.join(&c);
                match std::fs::read_link(&next) {
                    Ok(to) => { hops += 1; if hops > 40 { return None; } left.extend(to.components().map(|c| c.as_os_str().to_owned()).rev()); }
                    Err(_) => at = next,
                }
            }
        }
    }
    Some(at)
}

impl Dest {
    pub fn new(dir: &Path) -> Result<Dest> {
        let new_root = !dir.exists();
        std::fs::create_dir_all(dir).named(dir.display())?;
        let root = dir.canonicalize().named(dir.display())?;
        let made = Made { known: HashSet::from([PathBuf::new()]), ..Made::default() };
        Ok(Dest { root, made: Mutex::new(made), new_root })
    }

    pub fn note(&self, s: String) { self.made.lock().unwrap().notes.push(s); }

    /// Asks for room before time is spent. `need` is what the archive says it holds.
    pub fn room_for(&self, need: u64) -> Result<()> {
        match sys::free_space(&self.root) {
            Some(free) if need > free => fail(Kind::Full, format!("There is not enough room: the files need {}, and {} is free", human(need), human(free))),
            _ => Ok(()),
        }
    }

    fn ensure(&self, m: &mut Made, rel: &Path) -> Result<()> {
        if m.known.contains(rel) { return Ok(()); }
        if let Some(up) = rel.parent() { self.ensure(m, up)?; }
        let p = self.root.join(rel);
        match std::fs::create_dir(&p) {
            Ok(()) => { m.ours.insert(p.clone()); m.dirs.push(p); }
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                // A link that was in the folder already may only lead to a folder inside it.
                let real = p.canonicalize().named(p.display())?;
                if !real.starts_with(&self.root) { return fail(Kind::Unsafe, format!("Blocked unsafe path in archive: {} leads out of the folder", rel.display())); }
                if !real.is_dir() { return fail(Kind::Io, format!("{}: there is already a file with the name of this folder", rel.display())); }
            }
            Err(e) => return Err(e).named(p.display()),
        }
        m.known.insert(rel.to_owned());
        Ok(())
    }

    pub fn dir(&self, rel: &Path, mode: Option<u32>, mtime: Option<i64>) -> Result<()> {
        let mut m = self.made.lock().unwrap();
        self.ensure(&mut m, rel)?;
        m.names.insert(rel.to_owned());
        let p = self.root.join(rel);
        if m.ours.contains(&p) { m.looks.insert(p, (mode, mtime)); }
        Ok(())
    }

    pub fn file(&self, rel: &Path) -> Result<Out> {
        let p = self.root.join(rel);
        {
            let mut m = self.made.lock().unwrap();
            if let Some(up) = rel.parent() { self.ensure(&mut m, up)?; }
            m.names.insert(rel.to_owned());
        }
        let open = |p: &Path| OpenOptions::new().write(true).create_new(true).mode(0o666).open(p);
        let (file, at) = match open(&p) {
            Ok(f) => (f, p),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                if p.symlink_metadata().is_ok_and(|m| m.is_dir()) { return fail(Kind::Io, format!("{}: there is already a folder with the name of this file", rel.display())); }
                // The older file stays until everything has worked.
                let mut n = 0;
                loop {
                    let t = p.with_file_name(format!(".future-archive-{}-{n}.part", std::process::id()));
                    match open(&t) {
                        Ok(f) => { self.made.lock().unwrap().swaps.push((t.clone(), p)); break (f, t); }
                        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => n += 1,
                        Err(e) => return Err(e).named(p.display()),
                    }
                }
            }
            Err(e) => return Err(e).named(p.display()),
        };
        self.made.lock().unwrap().files.push(at.clone());
        Ok(Out { file, at })
    }

    pub fn link(&self, rel: &Path, to: Vec<u8>, mtime: i64) { self.made.lock().unwrap().links.push((rel.to_owned(), to, mtime)); }
    pub fn hard_link(&self, rel: &Path, to: PathBuf) { self.made.lock().unwrap().hard.push((rel.to_owned(), to)); }

    /// Everything is unpacked: put replaced files and links in place. Returns the names and the notes.
    pub fn finish(self) -> Result<(Vec<PathBuf>, Vec<String>)> {
        let r = self.place();
        let mut m = self.made.lock().unwrap();
        match r {
            Ok(()) => { let mut n: Vec<_> = m.names.drain().collect(); n.sort(); Ok((n, std::mem::take(&mut m.notes))) }
            Err(e) => { drop(m); self.undo(); Err(e) }
        }
    }

    fn place(&self) -> Result<()> {
        let mut m = self.made.lock().unwrap();
        for (rel, to) in std::mem::take(&mut m.hard) {
            // Only to a file from this same archive: never to something that was here before.
            if !m.names.contains(&to) || rel == to { return Err(damaged(format!("{}: is a copy of a file that is not in the archive", rel.display()))); }
            if let Some(up) = rel.parent() { self.ensure(&mut m, up)?; }
            let (dst, src) = (self.root.join(&rel), self.root.join(&to));
            let src = m.swaps.iter().rev().find(|s| s.1 == src).map_or(src, |s| s.0.clone());
            if dst.symlink_metadata().is_ok_and(|x| !x.is_dir()) { std::fs::remove_file(&dst).named(dst.display())?; }
            if std::fs::hard_link(&src, &dst).is_err() { std::fs::copy(&src, &dst).named(dst.display())?; }
            m.files.push(dst);
            m.names.insert(rel);
        }
        for (t, p) in std::mem::take(&mut m.swaps) { std::fs::rename(&t, &p).named(p.display())?; }
        // Links come last, so no file can ever have been written through one.
        let mut made = Vec::new();
        for (rel, to, mtime) in std::mem::take(&mut m.links) {
            if let Some(up) = rel.parent() { self.ensure(&mut m, up)?; }
            let p = self.root.join(&rel);
            if to.is_empty() || to.starts_with(b"/") || to.contains(&0) { outside(&mut m, &rel); continue; }
            match p.symlink_metadata() {
                Ok(x) if x.is_dir() => { m.notes.push(format!("Left out the link {}: there is a folder with that name", rel.display())); continue; }
                Ok(_) => std::fs::remove_file(&p).named(p.display())?,
                Err(_) => {}
            }
            match std::os::unix::fs::symlink(OsStr::from_bytes(&to), &p) {
                Ok(()) => {}
                Err(e) if matches!(e.raw_os_error(), Some(libc::EPERM | libc::EOPNOTSUPP | libc::ENOSYS)) => {
                    m.notes.push(format!("Left out the link {}: this disk can't hold links", rel.display()));
                    continue;
                }
                Err(e) => return Err(e).named(p.display()),
            }
            let _ = sys::set_path_mtime(&p, mtime);
            m.files.push(p.clone());
            made.push((rel, p));
        }
        // Links can lead through each other, so see where each one really goes, until none leads outside.
        loop {
            let before = made.len();
            made.retain(|(rel, p)| {
                let ok = really(p).is_some_and(|r| r.starts_with(&self.root));
                if !ok { let _ = std::fs::remove_file(p); outside(&mut m, rel); }
                ok
            });
            if made.len() == before { break; }
        }
        m.names.extend(made.into_iter().map(|x| x.0));
        let mut looks: Vec<_> = m.looks.drain().collect();
        looks.sort_by(|a, b| b.0.cmp(&a.0));                // the innermost folder first
        for (p, (mode, mtime)) in looks {
            if let Some(mode) = mode { let _ = std::fs::set_permissions(&p, Permissions::from_mode(safe_mode(mode) | 0o700)); }
            if let Some(t) = mtime { let _ = sys::set_path_mtime(&p, t); }
        }
        Ok(())
    }

    /// Takes away everything we made. Files that were here before are still as they were.
    pub fn undo(&self) {
        let mut m = self.made.lock().unwrap();
        for f in m.files.drain(..) { let _ = std::fs::remove_file(f); }
        for d in m.dirs.drain(..).rev() { let _ = std::fs::remove_dir(d); }
        if self.new_root { let _ = std::fs::remove_dir(&self.root); }
    }
}

fn outside(m: &mut Made, rel: &Path) { m.notes.push(format!("Left out the link {}: it leads out of the folder", rel.display())); }

impl Out {
    pub fn finish(self, mode: Option<u32>, mtime: Option<i64>) -> Result<()> {
        if let Some(t) = mtime { let _ = sys::set_mtime(&self.file, t); }
        // Disks without permissions (FAT) say no; the file itself is fine.
        if let Some(m) = mode { let _ = self.file.set_permissions(Permissions::from_mode(safe_mode(m))); }
        let _ = self.at;
        Ok(())
    }
}

/// Counts what is written against what was read, to catch archives that are made to fill the disk.
pub const BOMB_SIZE: u64 = 1 << 30;
pub fn is_bomb(unpacked: u64, packed: u64) -> bool { unpacked > BOMB_SIZE && unpacked / 250 > packed.max(1) }
pub fn bomb<T>(unpacked: u64, packed: u64, more: bool) -> Result<T> {
    fail(Kind::Bomb, format!("This archive is only {}, but unpacks to {}{}. That can be a trap that fills the disk",
        human(packed), if more { "more than " } else { "" }, human(unpacked)))
}

pub fn human(n: u64) -> String {
    let (mut x, mut u) = (n as f64, 0);
    while x >= 1024.0 && u < 4 { x /= 1024.0; u += 1; }
    if u == 0 { format!("{n} bytes") } else { format!("{x:.1} {}", ["", "KB", "MB", "GB", "TB"][u]) }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn names() {
        let c = |s: &str| clean(s.as_bytes()).map(|p| p.map(|p| p.to_str().unwrap().to_owned()));
        assert_eq!(c("a/./b//c").unwrap().unwrap(), "a/b/c");
        assert_eq!(c("a/../b").unwrap().unwrap(), "b");
        assert!(c("./").unwrap().is_none());
        for bad in ["/etc/passwd", "../x", "a/../../x", "a\0b", "..", "//x"] { assert!(c(bad).is_err(), "{bad}"); }
    }
    #[test]
    fn modes() {
        assert_eq!([0o777, 0o4755, 0o400, 0o666, 0o011].map(safe_mode), [0o755, 0o755, 0o600, 0o644, 0o600]);
    }
}
