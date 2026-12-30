// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! future-archive-engine: the part of Future Archive that does the work. Made to be run by the window and the
//! command line, not typed by people. It says everything as one line of JSON at a time. A password comes in
//! through standard input, so that it never shows in the list of running programs.
//!
//!   future-archive-engine list    [--password] ARCHIVE
//!   future-archive-engine extract [--password] [--allow-bomb] ARCHIVE FOLDER
//!   future-archive-engine create  [--password] [--level 0-9] [--format F] ARCHIVE FILE...
//!
//! It stops cleanly, and takes away what it made, on Ctrl+C or SIGTERM. It does not scan for viruses: Future
//! Archive has Future Shield do that right after, with the list of names that comes out of here.
mod crypt; mod dest; mod pool; mod report; mod sevenz; mod squeeze; mod sys; mod tarx; mod walk; mod zipr; mod zipw;

use report::{fail, quote, say, Fail, Kind, Named, Result, TOTAL};
use std::ffi::{OsStr, OsString};
use std::fs::{File, OpenOptions};
use std::io::Read;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::Ordering::Relaxed;

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Fmt { Zip, SevenZ, Tar, Gz, Bz2, Xz, Zst }
pub struct Listed { pub name: Vec<u8>, pub size: u64, pub dir: bool, pub locked: bool }

const NAMES: [(&str, Fmt); 13] = [(".zip", Fmt::Zip), (".7z", Fmt::SevenZ), (".tar.gz", Fmt::Gz), (".tgz", Fmt::Gz), (".tar.bz2", Fmt::Bz2), (".tbz2", Fmt::Bz2),
    (".tar.xz", Fmt::Xz), (".txz", Fmt::Xz), (".tar.zst", Fmt::Zst), (".tzst", Fmt::Zst), (".tar", Fmt::Tar), (".tbz", Fmt::Bz2), (".jar", Fmt::Zip)];

fn by_name(p: &Path) -> Option<Fmt> {
    let n = p.file_name()?.to_string_lossy().to_lowercase();
    NAMES.iter().find(|x| n.ends_with(x.0)).map(|x| x.1)
}

/// What a file is, from its first bytes: names can be wrong.
fn look(f: &File, p: &Path) -> Result<Fmt> {
    let mut b = [0; 262];
    let n = f.read_at(&mut b, 0)?;
    let b = &b[..n];
    if b.starts_with(b"7z\xbc\xaf\x27\x1c") { return Ok(Fmt::SevenZ); }
    if b.starts_with(b"PK\x03\x04") || b.starts_with(b"PK\x05\x06") { return Ok(Fmt::Zip); }
    if b.starts_with(&[0x1f, 0x8b]) { return Ok(Fmt::Gz); }
    if b.starts_with(b"BZh") { return Ok(Fmt::Bz2); }
    if b.starts_with(b"\xfd7zXZ\0") { return Ok(Fmt::Xz); }
    if b.starts_with(&[0x28, 0xb5, 0x2f, 0xfd]) { return Ok(Fmt::Zst); }
    if b.get(257..262) == Some(b"ustar") { return Ok(Fmt::Tar); }
    by_name(p).map_or_else(|| fail(Kind::Unsupported, format!("Unsupported or unknown archive type: {}", p.file_name().unwrap_or_default().to_string_lossy())), Ok)
}

fn open(p: &Path) -> Result<(File, Fmt)> {
    if !p.is_file() { return fail(Kind::NotFound, format!("Not found: {}", p.display())); }
    let f = File::open(p).named(p.display())?;
    let fmt = look(&f, p)?;
    Ok((f, fmt))
}

#[derive(Default)]
struct Args { password: Option<String>, allow_bomb: bool, level: u32, format: Option<Fmt>, rest: Vec<OsString> }

fn args(it: impl Iterator<Item = OsString>) -> Result<Args> {
    let (mut a, mut it, mut plain) = (Args { level: 6, ..Args::default() }, it, false);
    let usage = |w: &str| Fail { kind: Kind::Unsupported, msg: format!("Unknown option: {w}") };
    while let Some(x) = it.next() {
        match x.to_str() {
            _ if plain => a.rest.push(x),
            Some("--") => plain = true,
            Some("--password") => {
                let mut s = Vec::new();
                std::io::stdin().read_to_end(&mut s)?;
                a.password = String::from_utf8(s).ok().filter(|s| !s.is_empty());
            }
            Some("--allow-bomb") => a.allow_bomb = true,
            Some("--level") => a.level = it.next().and_then(|v| v.to_str()?.parse().ok()).filter(|n| *n <= 9).ok_or_else(|| usage("level"))?,
            Some("--format") => {
                let v = it.next().unwrap_or_default().to_string_lossy().into_owned();
                a.format = Some(by_name(Path::new(&format!("x.{v}"))).ok_or_else(|| usage(&v))?);
            }
            Some(s) if s.starts_with("--") => return Err(usage(s)),
            _ => a.rest.push(x),
        }
    }
    Ok(a)
}

fn list(a: Args) -> Result<String> {
    let [p] = &a.rest[..] else { return fail(Kind::Unsupported, "Give one archive") };
    let (f, fmt) = open(Path::new(p))?;
    let v = match fmt {
        Fmt::Zip => zipr::list(&f)?,
        Fmt::SevenZ => sevenz::list(&f, a.password.as_deref())?,
        _ => tarx::list(&f, fmt)?,
    };
    let mut s = String::from("{\"t\":\"list\",\"entries\":[");
    for (n, e) in v.iter().enumerate() {
        if n > 0 { s.push(','); }
        s.push('[');
        quote(&e.name, &mut s);
        s.push_str(&format!(",{},{},{}]", e.size, e.dir, e.locked));
    }
    s.push_str("]}");
    Ok(s)
}

fn done(names: &[PathBuf], notes: &[String]) -> String {
    let mut s = String::from("{\"t\":\"done\",\"names\":[");
    for (n, p) in names.iter().enumerate() { if n > 0 { s.push(','); } quote(p.as_os_str().as_bytes(), &mut s); }
    s.push_str("],\"notes\":[");
    for (n, x) in notes.iter().enumerate() { if n > 0 { s.push(','); } quote(x.as_bytes(), &mut s); }
    s.push_str("]}");
    s
}

fn extract(a: Args) -> Result<String> {
    let [p, to] = &a.rest[..] else { return fail(Kind::Unsupported, "Give an archive and a folder") };
    let (f, fmt) = open(Path::new(p))?;
    let dest = dest::Dest::new(Path::new(to))?;
    let r = match fmt {
        Fmt::Zip => zipr::extract(&f, &dest, a.password.as_deref().map(str::as_bytes), a.allow_bomb),
        Fmt::SevenZ => sevenz::extract(&f, &dest, a.password.as_deref(), a.allow_bomb),
        _ => tarx::extract(&f, fmt, &dest, a.allow_bomb),
    };
    if let Err(e) = r.and_then(|_| report::check_cancel()) { dest.undo(); return Err(e); }
    let (names, notes) = dest.finish()?;
    Ok(done(&names, &notes))
}

fn create(a: Args) -> Result<String> {
    let [out, sources @ ..] = &a.rest[..] else { return fail(Kind::Unsupported, "Give a new archive and files") };
    if sources.is_empty() { return fail(Kind::Unsupported, "Give files to put in the archive"); }
    let out = Path::new(out);
    let Some(fmt) = a.format.or_else(|| by_name(out)) else { return fail(Kind::Unsupported, format!("Unsupported or unknown archive type: {}", out.display())) };
    if a.password.is_some() && !matches!(fmt, Fmt::Zip | Fmt::SevenZ) { return fail(Kind::Unsupported, "Tar archives cannot be password protected; use zip or 7z"); }
    // Written under a temporary name: an older archive stays until the new one is complete.
    let mut part = OsString::from(".");
    part.push(out.file_name().unwrap_or(OsStr::new("archive")));
    part.push(format!(".{}.part", std::process::id()));
    let part = out.with_file_name(if part.len() > 250 { OsString::from(format!(".future-archive-{}.part", std::process::id())) } else { part });
    let file = OpenOptions::new().write(true).create_new(true).open(&part).named(out.display())?;
    *report::PART.lock().unwrap() = Some(part.clone());
    let mut notes = Vec::new();
    let run = || -> Result<()> {
        let id = |m: std::fs::Metadata| (m.dev(), m.ino());
        let mut skip = vec![id(file.metadata()?)];
        skip.extend(out.metadata().ok().map(id));
        let items = walk::walk(sources, &skip, matches!(fmt, Fmt::Zip | Fmt::SevenZ), &mut notes)?;
        TOTAL.store(items.iter().map(|i| i.size).sum(), Relaxed);
        match fmt {
            Fmt::Zip => zipw::create(&items, file, a.level, a.password.as_deref().map(str::as_bytes)),
            Fmt::SevenZ => sevenz::create(&items, file, a.level, a.password.as_deref()),
            _ => tarx::create(&items, file, fmt, a.level),
        }?;
        let mut unfinished = report::PART.lock().unwrap();
        report::check_cancel()?;
        std::fs::rename(&part, out).named(out.display())?;
        *unfinished = None;
        Ok(())
    };
    if let Err(e) = run() { report::PART.lock().unwrap().take(); let _ = std::fs::remove_file(&part); return Err(e); }
    Ok(done(&[], &notes))
}

fn main() {
    let mut it = std::env::args_os().skip(1);
    let what = it.next().unwrap_or_default();
    if what == "--version" { println!("future-archive-engine {}", env!("CARGO_PKG_VERSION")); return; }
    sys::catch_signals();
    let run = match what.to_str() {
        Some("list") => list,
        Some("extract") => extract,
        Some("create") => create,
        _ => { eprintln!("usage: future-archive-engine list|extract|create ..."); std::process::exit(2) }
    };
    let r = args(it).and_then(|a| { report::start_progress(); run(a) });
    match r {
        Ok(s) => { say(&s); }
        Err(e) => {
            say(&report::error(&e));
            std::process::exit(1);
        }
    }
}
