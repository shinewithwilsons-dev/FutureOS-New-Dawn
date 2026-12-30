// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! future-shield-watch: runs ClamAV's on-access scanner (clamonacc) so that every disk is really covered.
//!
//! clamonacc alone has three problems (seen with ClamAV 1.4.6):
//!   * a disk that is plugged in later is not watched;
//!   * a disk with folders that is already mounted inside a watched folder makes it give up the whole folder;
//!   * when it gives up, or runs into a Linux limit, it goes on running (or stops watching) and nobody is told.
//!
//! So this program starts one clamonacc for each disk, tells each to leave out the other disks inside it, starts and
//! stops them as disks come and go, reads what they say, and writes what is and is not watched to STATUS.
//! Future Shield shows that file. It takes no arguments; its settings are the OnAccess lines in clamd.conf.
use std::collections::BTreeMap;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{channel, Sender};
use std::time::{Duration, Instant};

const CONF: &str = "/etc/clamav/clamd.conf";
const DIR: &str = "/run/future-shield";
const LOG: &str = "/var/log/clamav/clamonacc.log";
const SCANNER: &str = "/usr/sbin/clamonacc";
/// Kinds of disk that Linux can watch. Others (network folders, vaults and other FUSE mounts) are reported instead.
const DISKS: [&str; 13] = ["fuseblk", "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "vfat", "exfat", "ntfs3", "iso9660", "udf", "tmpfs"];
const SETTLE: Duration = Duration::from_secs(3);

/// proven: clamonacc has said that it now watches the whole folder.
struct Watch { child: Child, no: u64, since: Instant, trouble: Option<String>, proven: bool }

/// Mount points in /proc/self/mountinfo: (path, kind). Spaces and such are written there as \040.
fn mounts(info: &str) -> Vec<(String, String)> {
    let plain = |s: &str| {
        let (b, mut out, mut i) = (s.as_bytes(), Vec::new(), 0);
        while i < b.len() {
            let code = b.get(i + 1..i + 4).and_then(|d| std::str::from_utf8(d).ok()).and_then(|d| u8::from_str_radix(d, 8).ok());
            match code { Some(c) if b[i] == b'\\' => { out.push(c); i += 4 } _ => { out.push(b[i]); i += 1 } }
        }
        String::from_utf8(out).unwrap_or_else(|e| String::from_utf8_lossy(e.as_bytes()).into_owned())
    };
    info.lines().filter_map(|l| {
        let (left, right) = l.split_once(" - ")?;
        Some((plain(left.split(' ').nth(4)?), right.split(' ').next()?.to_owned()))
    }).collect()
}

fn inside(path: &str, folder: &str) -> bool {
    path.strip_prefix(folder).is_some_and(|r| r.starts_with('/'))
}

/// Which folders need a scanner of their own, and which can't be watched (with the reason).
fn plan(roots: &[String], mounts: &[(String, String)]) -> (Vec<String>, BTreeMap<String, String>) {
    let mut watch: Vec<String> = roots.to_vec();
    let mut not = BTreeMap::new();
    for (path, kind) in mounts {
        if !roots.iter().any(|r| inside(path, r)) || watch.contains(path) { continue }
        if !DISKS.contains(&kind.as_str()) {
            not.insert(path.clone(), format!("Linux can't watch this kind of disk or folder ({kind})"));
        } else if path.chars().any(|c| c.is_control() || c == '"') {
            not.insert(path.clone(), "its name has characters the scanner can't handle".into());
        } else {
            watch.push(path.clone());
        }
    }
    (watch, not)
}

/// clamd.conf for one folder: the same, but only this folder, and without the disks inside it.
fn config(conf: &str, folder: &str, mounts: &[(String, String)]) -> String {
    let mut s: String = conf.lines()
        .filter(|l| !["OnAccessIncludePath", "OnAccessMountPath"].contains(&l.split_whitespace().next().unwrap_or("")))
        .map(|l| format!("{l}\n")).collect();
    s += &format!("OnAccessIncludePath \"{folder}\"\n");
    for (m, _) in mounts.iter().filter(|(m, _)| inside(m, folder)) {
        if !m.contains(['"', '\n']) { s += &format!("OnAccessExcludePath \"{m}\"\n"); }
    }
    s
}

fn roots(conf: &str) -> Vec<String> {
    conf.lines().filter_map(|l| l.trim().strip_prefix("OnAccessIncludePath"))
        .map(|p| p.trim().trim_matches('"').trim_end_matches('/').to_owned()).filter(|p| p.starts_with('/')).collect()
}

fn start(folder: &str, conf: &str, mounts: &[(String, String)], no: u64, tell: &Sender<(u64, String)>) -> std::io::Result<Watch> {
    let file = format!("{DIR}/watch-{no}.conf");
    fs::write(&file, config(conf, folder, mounts))?;
    let mut child = Command::new(SCANNER).args(["-F", "--fdpass", "--config-file"]).arg(&file)
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn()?;
    let pipes: [Box<dyn std::io::Read + Send>; 2] = [Box::new(child.stdout.take().unwrap()), Box::new(child.stderr.take().unwrap())];
    for p in pipes {
        let tell = tell.clone();
        std::thread::spawn(move || {
            let mut r = BufReader::new(p);
            let mut b = Vec::new();
            while matches!(r.read_until(b'\n', &mut b), Ok(n) if n > 0) {
                if tell.send((no, String::from_utf8_lossy(&b).trim_end().to_owned())).is_err() { return }
                b.clear();
            }
        });
    }
    Ok(Watch { child, no, since: Instant::now(), trouble: None, proven: false })
}

/// A line that means something is not being watched, in plain words.
fn trouble(line: &str) -> Option<&'static str> {
    if line.ends_with(" FOUND") { return None }                               // the rest is a file's name, which can be anything
    if line.contains("No space left on device") || line.contains("to be watched by fanotify") || line.contains("watch descriptor issue") {
        Some("there are more folders than Linux can watch")
    } else if line.contains("ClamInotif: stopped") || line.contains("could not watch path") || line.contains("when adding watch for")
        || line.contains("could not add element") || (line.contains("ERROR") && line.contains("ClamInotif")) {
        Some("the scanner could not watch all of it")
    } else { None }
}

fn json(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c { '"' | '\\' => { o.push('\\'); o.push(c) } c if c.is_control() => o += &format!("\\u{:04x}", c as u32), c => o.push(c) }
    }
    o + "\""
}

fn write_status(watching: &[&String], not: &BTreeMap<String, String>, ready: bool) {
    let w: Vec<_> = watching.iter().map(|p| json(p)).collect();
    let n: Vec<_> = not.iter().map(|(p, why)| format!("{{\"path\": {}, \"why\": {}}}", json(p), json(why))).collect();
    let text = format!("{{\"pid\": {}, \"ready\": {ready}, \"watching\": [{}], \"not_watching\": [{}]}}\n", std::process::id(), w.join(", "), n.join(", "));
    let (new, file) = (format!("{DIR}/realtime.new"), format!("{DIR}/realtime.json"));
    if fs::write(&new, text).and_then(|_| fs::rename(&new, &file)).is_err() { let _ = fs::remove_file(&file); }  // none is better than a wrong one
}

fn main() {
    if std::env::args_os().len() > 1 { eprintln!("future-shield-watch takes no arguments"); std::process::exit(2) }
    // SAFETY: plain call. Files made here (the log aside) may be read by everyone; Shield runs as the user.
    unsafe { libc::umask(0o022); }
    let _ = fs::create_dir_all(DIR);
    let conf = fs::read_to_string(CONF).unwrap_or_default();
    let roots = roots(&conf);
    if roots.is_empty() { eprintln!("no OnAccessIncludePath in {CONF}"); std::process::exit(3) }
    let mut log = fs::OpenOptions::new().append(true).create(true).open(LOG).ok();
    let info = fs::File::open("/proc/self/mountinfo").expect("mountinfo");
    let (tell, hear) = channel::<(u64, String)>();
    let mut on: BTreeMap<String, Watch> = BTreeMap::new();
    let mut again: BTreeMap<String, (Instant, u32, String)> = BTreeMap::new(); // when to try a folder again, tries so far, why
    let mut no = 0;
    let mut last = String::new();
    loop {
        let now = mounts(&fs::read_to_string("/proc/self/mountinfo").unwrap_or_default());
        let (want, mut not) = plan(&roots, &now);
        on.retain(|p, w| want.contains(p) || { let _ = w.child.kill(); let _ = w.child.wait(); println!("{p}: gone, no longer watched"); false });
        again.retain(|p, _| want.contains(p));
        while let Ok((n, line)) = hear.try_recv() {
            let Some((path, w)) = on.iter_mut().find(|(_, w)| w.no == n) else { continue };
            if line.is_empty() || line.starts_with("-----") { continue }
            println!("{path}: {line}");
            if let Some(l) = log.as_mut() { let _ = writeln!(l, "{line}"); }
            if line.starts_with(&format!("ClamInotif: watching '{path}'")) { w.proven = true; }
            if let Some(why) = trouble(&line) {
                if w.trouble.is_none() || why.contains("Linux") { w.trouble = Some(why.into()); }
            }
        }
        // One that has stopped, or could not watch everything, is started again: soon at first, then every 5 minutes.
        let mut down = Vec::new();
        for (p, w) in on.iter_mut() {
            if let Ok(Some(code)) = w.child.try_wait() { w.trouble.get_or_insert(format!("the scanner stopped ({code})")); down.push(p.clone()); }
            else if w.trouble.is_some() && w.since.elapsed() > Duration::from_secs(300) { down.push(p.clone()); }
            else if w.trouble.is_none() && w.proven && w.since.elapsed() > Duration::from_secs(60) { again.remove(p); }
        }
        for p in down {
            if let Some(mut w) = on.remove(&p) {
                let _ = w.child.kill();
                let _ = w.child.wait();
                let _ = fs::remove_file(format!("{DIR}/watch-{}.conf", w.no));
                let tries = again.get(&p).map_or(0, |a| a.1) + 1;
                again.insert(p, (Instant::now() + Duration::from_secs(if tries < 4 { 5 } else { 300 }), tries, w.trouble.take().unwrap_or_default()));
            }
        }
        for p in &want {
            if on.contains_key(p) || again.get(p).is_some_and(|a| a.0 > Instant::now()) { continue }
            if !fs::metadata(p).is_ok_and(|m| m.is_dir()) { continue }          // for example no /media yet: nothing in it either
            no += 1;
            match start(p, &conf, &now, no, &tell) {
                Ok(w) => { println!("{p}: starting to watch"); on.insert(p.clone(), w); }
                Err(e) => { eprintln!("{p}: {e}"); again.insert(p.clone(), (Instant::now() + Duration::from_secs(60), 9, "the scanner could not be started".into())); }
            }
        }
        let mut good = Vec::new();
        let mut ready = true;
        for p in &want {
            let before = again.get(p).map(|a| a.2.clone());          // a new try is not a success until clamonacc says so
            match on.get(p) {
                Some(w) => match w.trouble.clone().or(if w.proven { None } else { before }) {
                    Some(why) => { not.insert(p.clone(), why); }
                    None if !w.proven || w.since.elapsed() < SETTLE => ready = false,
                    None => good.push(p),
                },
                None if fs::metadata(p).is_ok_and(|m| m.is_dir()) => { not.insert(p.clone(), before.unwrap_or_else(|| "the scanner stopped".into())); }
                None => {}
            }
        }
        let state = format!("{good:?}{not:?}{ready}");
        if state != last { write_status(&good, &not, ready); last = state; }
        // Wakes at once when a disk comes or goes, else every 2 seconds.
        let mut pfd = libc::pollfd { fd: std::os::fd::AsRawFd::as_raw_fd(&info), events: libc::POLLPRI, revents: 0 };
        // SAFETY: one valid pollfd.
        unsafe { libc::poll(&mut pfd, 1, 2000); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn m(x: &[(&str, &str)]) -> Vec<(String, String)> { x.iter().map(|(a, b)| (a.to_string(), b.to_string())).collect() }

    #[test]
    fn mountinfo() {
        let s = "36 35 98:0 / /media/a/USB\\040DISK rw,noatime shared:1 - vfat /dev/sdb1 rw\n37 35 0:5 /@home /home rw - btrfs /dev/sda2 rw\nbroken\n";
        assert_eq!(mounts(s), m(&[("/media/a/USB DISK", "vfat"), ("/home", "btrfs")]));
    }

    #[test]
    fn each_disk_gets_its_own() {
        let r = vec!["/home".to_string(), "/media".to_string()];
        let (w, n) = plan(&r, &m(&[("/", "btrfs"), ("/home", "btrfs"), ("/home/a/disk", "ext4"), ("/homework", "ext4"), ("/media/a/S", "exfat"),
                                   ("/home/a/Vault", "fuse.gocryptfs"), ("/media/a/x\ny", "vfat")]));
        assert_eq!(w, ["/home", "/media", "/home/a/disk", "/media/a/S"]);
        assert_eq!(n.keys().collect::<Vec<_>>(), ["/home/a/Vault", "/media/a/x\ny"]);
    }

    #[test]
    fn settings_for_one() {
        let c = "MaxFileSize 25M\nOnAccessIncludePath /home\nOnAccessIncludePath /media\nOnAccessPrevention yes\n";
        assert_eq!(roots(c), ["/home", "/media"]);
        let s = config(c, "/home", &m(&[("/home/a/my disk", "ext4"), ("/media/S", "vfat")]));
        assert_eq!(s, "MaxFileSize 25M\nOnAccessPrevention yes\nOnAccessIncludePath \"/home\"\nOnAccessExcludePath \"/home/a/my disk\"\n");
    }

    #[test]
    fn what_clamonacc_says() {
        for l in ["ERROR: ClamInotif: could not add element to hash table for /home/x", "ClamInotif: stopped",
                  "ERROR: ClamInotif: error when marking /home/f/many/24830 to be watched by fanotify",
                  "ERROR: ClamInotif: could not watch path '/media', No space left on device"] { assert!(trouble(l).is_some(), "{l}"); }
        for l in ["ClamInotif: watching '/home' (and all sub-directories)", "/home/x: Eicar-Test-Signature FOUND", "/home/No space left on device: Eicar FOUND"] { assert!(trouble(l).is_none(), "{l}"); }
        assert_eq!(json("a\"b\\\n"), "\"a\\\"b\\\\\\u000a\"");
    }
}
