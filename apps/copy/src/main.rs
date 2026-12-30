// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! future-copy: copies and moves files and folders quickly and with little memory.
mod engine;
mod sys;
mod window;

use engine::{Engine, Existing, Outcome, Stats};
use std::ffi::OsString;
use std::io::{self, IsTerminal, Read, Write};
use std::os::unix::ffi::OsStringExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::time::{Duration, Instant};

pub static CANCEL: AtomicBool = AtomicBool::new(false);

const HELP: &str = "\
future-copy: copy or move files and folders

  future-copy [options] SOURCE... TARGET

If TARGET is a folder, the copies go inside it. Links are copied as links.

  --move             move instead of copy. Between disks the originals are only removed
                     after everything was copied and checked
  --check            copy nothing, only list files that already exist (exit code 5 if any)
  --stdin0           also read sources from standard input, each ending in a zero byte
  --skip             keep files that already exist
  --overwrite        replace files that already exist (without either, they are an error)
  --progress=KIND    auto, none, text or json (one JSON object per line on standard output)
  --threads=N        files copied at the same time (default: one per processor core)
  --help, --version

Started under the name future-copy-window it shows a window instead:
  future-copy-window copy|move [--to FOLDER] FILE...
  future-copy-window paste FOLDER

Exit codes:
  0  everything was copied       3  cancelled
  1  some items failed           4  the disk is full
  2  wrong use                   5  some files already exist; the rest was copied
When cancelled or full, finished files stay and the unfinished one is removed.
";

#[derive(PartialEq, Clone, Copy)]
enum Show { None, Text, Json }

fn usage(msg: &str) -> ! {
    eprintln!("future-copy: {msg}\nTry: future-copy --help");
    std::process::exit(2)
}

fn json(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            c if (c as u32) < 32 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o + "\""
}

fn numbers(s: &Stats) -> String {
    format!("\"files\":{},\"total_files\":{},\"bytes\":{},\"total_bytes\":{},\"counting\":{},\"tidying\":{},\"settling\":{}",
        s.files.load(Relaxed), s.total_files.load(Relaxed), s.bytes.load(Relaxed), s.total_bytes.load(Relaxed), !s.scanned.load(Relaxed), s.tidying.load(Relaxed), s.settling.load(Relaxed))
}

/// Where each source ends up. Refuses what could never work or would do harm.
fn plan(sources: &[OsString], target: &Path) -> Result<Vec<(PathBuf, PathBuf)>, String> {
    let into = target.is_dir();
    if !into && sources.len() > 1 { return Err(format!("{} is not a folder", target.display())); }
    let mut pairs = Vec::new();
    for s in sources {
        let from = PathBuf::from(s);
        let meta = std::fs::symlink_metadata(&from).map_err(|e| format!("{}: {e}", from.display()))?;
        let to = if into {
            let name = match from.file_name() {
                Some(n) => n.to_owned(),
                None => from.canonicalize().ok().and_then(|p| p.file_name().map(|n| n.to_owned()))
                    .ok_or_else(|| format!("{} has no name to copy it under", from.display()))?,
            };
            target.join(name)
        } else { target.to_path_buf() };
        let parent = match to.parent() { Some(p) if !p.as_os_str().is_empty() => p, _ => Path::new(".") };
        let real_parent = parent.canonicalize().map_err(|e| format!("{}: {e}", parent.display()))?;
        if meta.is_dir() {
            let a = from.canonicalize().map_err(|e| format!("{}: {e}", from.display()))?;
            let b = match to.file_name() { Some(n) => real_parent.join(n), None => real_parent };
            if b.starts_with(&a) { return Err(format!("cannot copy the folder {} into itself", from.display())); }
        }
        if pairs.iter().any(|(_, t)| *t == to) { return Err(format!("two sources would both become {}", to.display())); }
        pairs.push((from, to));
    }
    Ok(pairs)
}

/// How many files to copy at the same time.
fn threads() -> usize { std::thread::available_parallelism().map_or(4, |n| n.get()).min(16) }

fn main() {
    let mut args = std::env::args_os();
    let name = args.next().unwrap_or_default();
    if Path::new(&name).file_name().is_some_and(|n| n == "future-copy-window") { std::process::exit(window::main(args.collect())); }
    let (mut paths, mut existing, mut show, mut threads) = (Vec::new(), Existing::Refuse, None, 0usize);
    let (mut options, mut moving, mut check, mut stdin0) = (true, false, false, false);
    for a in std::env::args_os().skip(1) {
        let t = a.to_str().unwrap_or("");
        if !options || !t.starts_with('-') || t == "-" { paths.push(a); continue; }
        match t {
            "--" => options = false,
            "--help" | "-h" => { print!("{HELP}"); return; }
            "--version" => { println!("future-copy {}", env!("CARGO_PKG_VERSION")); return; }
            "--move" => moving = true,
            "--check" => check = true,
            "--stdin0" => stdin0 = true,
            "--skip" => existing = Existing::Skip,
            "--overwrite" => existing = Existing::Overwrite,
            "--progress=auto" => show = None,
            "--progress=none" => show = Some(Show::None),
            "--progress=text" => show = Some(Show::Text),
            "--progress=json" => show = Some(Show::Json),
            _ => match t.strip_prefix("--threads=").and_then(|n| n.parse().ok()) {
                Some(n) if (1..=64).contains(&n) => threads = n,
                _ => usage(&format!("unknown option {t}")),
            },
        }
    }
    if stdin0 {
        let mut all = Vec::new();
        if let Err(e) = io::stdin().read_to_end(&mut all) { usage(&format!("cannot read the list: {e}")); }
        let more = all.split(|&b| b == 0).filter(|p| !p.is_empty()).map(|p| OsString::from_vec(p.to_vec()));
        let at = paths.len().saturating_sub(1);         // before the target
        paths.splice(at..at, more);
    }
    if paths.len() < 2 { usage("give at least one source and a target"); }
    let target = PathBuf::from(paths.pop().unwrap());
    let show = show.unwrap_or(if io::stderr().is_terminal() { Show::Text } else { Show::None });
    if threads == 0 { threads = self::threads(); }

    let fail = |msg: String| -> ! {
        if show == Show::Json { let _ = writeln!(io::stdout(), "{{\"event\":\"error\",\"path\":\"\",\"kind\":\"other\",\"message\":{}}}", json(&msg)); }
        eprintln!("future-copy: {msg}");
        std::process::exit(1)
    };
    let pairs = plan(&paths, &target).unwrap_or_else(|e| fail(e));
    sys::catch_signals();

    if check {
        let mut n = 0u64;
        Engine::conflicts(pairs, &CANCEL, |_, p, can_replace| {
            n += 1;
            if n > 1000 { return; }
            if show == Show::Json {
                let _ = writeln!(io::stdout(), "{{\"event\":\"conflict\",\"path\":{},\"can_replace\":{can_replace}}}", json(&p.to_string_lossy()));
            } else { println!("{}", p.display()); }
        });
        let result = if CANCEL.load(Relaxed) { "cancelled" } else if n > 0 { "exists" } else { "ok" };
        if show == Show::Json { let _ = writeln!(io::stdout(), "{{\"event\":\"done\",\"result\":\"{result}\",\"conflicts\":{n}}}"); }
        std::process::exit(if CANCEL.load(Relaxed) { 3 } else if n > 0 { 5 } else { 0 });
    }

    let engine = Engine::new(existing, moving, &CANCEL);
    let (start, mut last) = (Instant::now(), Instant::now());
    engine.run(pairs, threads, |s| {
        if show == Show::None || last.elapsed() < Duration::from_millis(200) && !s.settling.load(Relaxed) { return; }
        last = Instant::now();
        if show == Show::Json {
            // The window that was listening has gone: stop, as it can no longer show or cancel anything.
            if writeln!(io::stdout(), "{{\"event\":\"progress\",{}}}", numbers(s)).is_err() { CANCEL.store(true, Relaxed); }
        } else {
            let (b, t) = (s.bytes.load(Relaxed), s.total_bytes.load(Relaxed));
            let mb = b as f64 / 1e6;
            let _ = write!(io::stderr(), "\r\x1b[K{} of {} files, {mb:.0} of {:.0} MB, {:.0} MB/s", s.files.load(Relaxed),
                s.total_files.load(Relaxed), t as f64 / 1e6, mb / start.elapsed().as_secs_f64());
        }
    });
    if show == Show::Text { let _ = write!(io::stderr(), "\r\x1b[K"); }

    let s = &engine.stats;
    let errors = s.errors.load(Relaxed);
    let (code, result) = match engine.outcome() {
        Outcome::Ok => (0, "ok"),
        Outcome::Errors => (1, "errors"),
        Outcome::Cancelled => (3, "cancelled"),
        Outcome::Full => (4, "disk-full"),
        Outcome::Exists => (5, "exists"),
    };
    let messages = engine.messages.lock().unwrap();
    for (p, kind, m) in messages.iter() {
        if show == Show::Json {
            let _ = writeln!(io::stdout(), "{{\"event\":\"error\",\"path\":{},\"kind\":\"{kind}\",\"message\":{}}}", json(&p.to_string_lossy()), json(m));
        } else { eprintln!("future-copy: {}: {m}", p.display()); }
    }
    if show == Show::Json {
        let _ = writeln!(io::stdout(), "{{\"event\":\"done\",\"result\":\"{result}\",{},\"skipped\":{},\"errors\":{errors},\"warnings\":{},\"seconds\":{:.2}}}",
            numbers(s), s.skipped.load(Relaxed), s.warnings.load(Relaxed), start.elapsed().as_secs_f64());
    } else {
        if errors as usize > messages.len() { eprintln!("future-copy: and {} more errors", errors as usize - messages.len()); }
        if s.warnings.load(Relaxed) > 0 { eprintln!("future-copy: {} items were copied, but this disk could not keep all their permissions, times or tags", s.warnings.load(Relaxed)); }
        match code { 3 => eprintln!("future-copy: cancelled"), 4 => eprintln!("future-copy: the disk is full"), _ => {} }
    }
    std::process::exit(code);
}
