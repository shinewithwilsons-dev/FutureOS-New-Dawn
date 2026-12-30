// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! The files that go into a new archive, and the names they get there.
use crate::report::{fail, Kind, Named, Result};
use std::collections::HashSet;
use std::ffi::OsString;
use std::fs::{File, Metadata};
use std::io::{self, Read};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{FileTypeExt, MetadataExt};
use std::path::{Component, Path, PathBuf};

pub enum What { File, Dir, Link(Vec<u8>) }
pub struct Item { pub path: PathBuf, pub name: Vec<u8>, pub what: What, pub size: u64, pub mode: u32, pub mtime: i64, pub id: (u64, u64), pub links: u64 }

impl Item {
    fn new(path: PathBuf, name: Vec<u8>, what: What, m: &Metadata) -> Item {
        let size = if matches!(what, What::File) { m.len() } else { 0 };
        Item { path, name, what, size, mode: m.mode(), mtime: m.mtime(), id: (m.dev(), m.ino()), links: m.nlink() }
    }
    pub fn show(&self) -> String { String::from_utf8_lossy(&self.name).into_owned() }
}

/// `skip` is the new archive itself: it may be inside a folder that goes into it.
/// `copy_outside`: a link to a file that is not in the archive becomes that file (zip and 7z go to other people).
pub fn walk(sources: &[OsString], skip: &[(u64, u64)], copy_outside: bool, notes: &mut Vec<String>) -> Result<Vec<Item>> {
    let (mut items, mut used) = (Vec::new(), HashSet::new());
    for s in sources {
        let path = PathBuf::from(s);
        // A link that is named itself stands for what it points to.
        let Ok(m) = path.metadata() else { return fail(Kind::NotFound, format!("Not found: {}", path.display())) };
        let real = match path.components().next_back() {
            Some(Component::Normal(n)) => n.to_owned(),
            _ => path.canonicalize().named(path.display())?.file_name().map_or_else(|| "files".into(), |n| n.to_owned()),
        };
        // Two things with the same name from different places both get in.
        let (stem, dot) = (Path::new(&real).file_stem().unwrap_or(&real).to_owned(), Path::new(&real).extension().map(|e| e.to_owned()));
        let (mut name, mut n) = (real, 1);
        while !used.insert(name.clone()) {
            n += 1;
            name = stem.clone();
            name.push(format!(" ({n})"));
            if let Some(d) = &dot { name.push("."); name.push(d); }
        }
        let base = path.canonicalize().named(path.display())?;
        add(&mut items, path, name.into_vec(), &m, &base, skip, copy_outside, notes)?;
    }
    Ok(items)
}

#[allow(clippy::too_many_arguments)]
fn add(items: &mut Vec<Item>, path: PathBuf, name: Vec<u8>, m: &Metadata, base: &Path, skip: &[(u64, u64)], copy_outside: bool, notes: &mut Vec<String>) -> Result<()> {
    crate::report::check_cancel()?;
    let t = m.file_type();
    if t.is_dir() {
        let mut inside: Vec<_> = std::fs::read_dir(&path).and_then(|d| d.collect::<io::Result<Vec<_>>>()).named(path.display())?;
        inside.sort_by_key(|e| e.file_name());
        items.push(Item::new(path, name.clone(), What::Dir, m));
        for e in inside {
            let (p, mut n) = (e.path(), name.clone());
            n.push(b'/');
            n.extend_from_slice(e.file_name().as_bytes());
            let m = match p.symlink_metadata() { Ok(m) => m, Err(e) if e.kind() == io::ErrorKind::NotFound => continue, Err(e) => return Err(e).named(p.display()) };
            add(items, p, n, &m, base, skip, copy_outside, notes)?;
        }
    } else if t.is_symlink() {
        let to = std::fs::read_link(&path).named(path.display())?;
        if copy_outside {
            if let (Ok(real), Ok(rm)) = (path.canonicalize(), path.metadata()) {
                if (to.is_absolute() || !real.starts_with(base)) && rm.is_file() {
                    items.push(Item::new(path, name, What::File, &rm));
                    return Ok(());
                }
            }
        }
        items.push(Item::new(path, name, What::Link(to.into_os_string().into_vec()), m));
    } else if t.is_file() {
        if !skip.contains(&(m.dev(), m.ino())) { items.push(Item::new(path, name, What::File, m)); }
    } else {
        let what = if t.is_socket() || t.is_fifo() { "a connection between programs" } else { "a device" };
        notes.push(format!("Left out {}: it is {what}, not a file", String::from_utf8_lossy(&name)));
    }
    Ok(())
}

/// Reads the source and counts it as progress.
pub struct Counted(pub File);
impl Read for Counted {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        crate::report::check_cancel()?;
        let n = self.0.read(b)?;
        crate::report::add(n as u64);
        Ok(n)
    }
}
