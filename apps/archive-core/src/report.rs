// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! What went wrong, how far we are, and saying both as one line of JSON each.
use std::fmt;
use std::io::{self, Write};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};
use std::sync::Mutex;
use std::time::Duration;

/// Set by a signal, or when nobody listens to us any more.
pub static CANCEL: AtomicBool = AtomicBool::new(false);
pub static DONE: AtomicU64 = AtomicU64::new(0);
pub static TOTAL: AtomicU64 = AtomicU64::new(0);
/// The unfinished new archive. The packers of 7z, xz and zst first want to finish the piece they are on, which can
/// take a minute; when the user presses Cancel we don't wait for that.
pub static PART: Mutex<Option<std::path::PathBuf>> = Mutex::new(None);
static NOW: Mutex<String> = Mutex::new(String::new());

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind { Password, Unsafe, Bomb, Full, Cancelled, Damaged, Unsupported, NotFound, Io }

#[derive(Debug, Clone)]
pub struct Fail { pub kind: Kind, pub msg: String }

pub type Result<T> = std::result::Result<T, Fail>;

pub fn fail<T>(kind: Kind, msg: impl Into<String>) -> Result<T> { Err(Fail { kind, msg: msg.into() }) }
pub fn damaged(msg: impl Into<String>) -> Fail { Fail { kind: Kind::Damaged, msg: msg.into() } }

impl fmt::Display for Fail {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result { f.write_str(&self.msg) }
}
impl std::error::Error for Fail {}

impl From<io::Error> for Fail {
    fn from(e: io::Error) -> Fail {
        if let Some(f) = e.get_ref().and_then(|x| x.downcast_ref::<Fail>()) { return f.clone(); }
        let kind = match (e.kind(), e.raw_os_error()) {
            (_, Some(libc::ENOSPC | libc::EDQUOT)) => return Fail { kind: Kind::Full, msg: "The disk is full".into() },
            // The packages that read archives report bad data like this. A real disk error has a number.
            (io::ErrorKind::InvalidData | io::ErrorKind::InvalidInput | io::ErrorKind::UnexpectedEof | io::ErrorKind::Other, None) => Kind::Damaged,
            _ => Kind::Io,
        };
        Fail { kind, msg: e.to_string() }
    }
}
/// So that our own reasons survive a trip through a package that only knows io::Error.
impl From<Fail> for io::Error {
    fn from(f: Fail) -> io::Error { io::Error::other(f) }
}

/// Puts the name of the file in front of an error.
pub trait Named<T> { fn named(self, what: impl fmt::Display) -> Result<T>; }
impl<T, E: Into<Fail>> Named<T> for std::result::Result<T, E> {
    fn named(self, what: impl fmt::Display) -> Result<T> {
        self.map_err(|e| { let mut f = e.into(); if matches!(f.kind, Kind::Io | Kind::Damaged) { f.msg = format!("{what}: {}", f.msg); } f })
    }
}

pub fn check_cancel() -> Result<()> {
    if CANCEL.load(Relaxed) { fail(Kind::Cancelled, "Stopped") } else { Ok(()) }
}
pub fn add(n: u64) { DONE.fetch_add(n, Relaxed); }
pub fn now(name: &str) { if let Ok(mut s) = NOW.try_lock() { s.clear(); s.push_str(name); } }

/// JSON text. A byte that is not valid UTF-8 becomes \udcXX, which is how Python writes such file names.
pub fn quote(bytes: &[u8], out: &mut String) {
    out.push('"');
    for part in bytes.utf8_chunks() {
        for c in part.valid().chars() {
            match c {
                '"' => out.push_str("\\\""),
                '\\' => out.push_str("\\\\"),
                c if (c as u32) < 32 || c as u32 == 127 => out.push_str(&format!("\\u{:04x}", c as u32)),
                c => out.push(c),
            }
        }
        for b in part.invalid() { out.push_str(&format!("\\udc{b:02x}")); }
    }
    out.push('"');
}

pub fn error(e: &Fail) -> String {
    let mut s = format!("{{\"t\":\"error\",\"kind\":\"{}\",\"msg\":", format!("{:?}", e.kind).to_lowercase());
    quote(e.msg.as_bytes(), &mut s);
    s.push('}');
    s
}

pub fn say(line: &str) -> bool {
    let mut o = io::stdout().lock();
    o.write_all(line.as_bytes()).and_then(|_| o.write_all(b"\n")).and_then(|_| o.flush()).is_ok()
}

/// Says how far we are ten times a second. When nobody reads it, the window is gone: stop.
pub fn start_progress() {
    std::thread::spawn(|| {
        let (mut last, mut waited) = ((u64::MAX, u64::MAX), 0);
        loop {
            std::thread::sleep(Duration::from_millis(100));
            if CANCEL.load(Relaxed) {
                waited += 1;
                let part = PART.lock().unwrap();
                if let (Some(p), true) = (&*part, waited > 5) {
                    let _ = std::fs::remove_file(p);
                    say(&error(&Fail { kind: Kind::Cancelled, msg: "Stopped".into() }));
                    std::process::exit(1);
                }
            }
            let at = (DONE.load(Relaxed), TOTAL.load(Relaxed));
            if at == last { continue; }
            last = at;
            let mut s = format!("{{\"t\":\"progress\",\"done\":{},\"total\":{},\"name\":", at.0, at.1);
            quote(NOW.lock().map(|n| n.clone()).unwrap_or_default().as_bytes(), &mut s);
            s.push('}');
            if !say(&s) { CANCEL.store(true, Relaxed); }
        }
    });
}
