// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! future-shield-scan: has files checked for viruses without real-time protection checking each one a second time.
//!
//! It is installed setuid root, only so that it can become the system user "future-scan". Real-time protection
//! (clamonacc) decides by the owner of a process whom to ignore; everything this user could do is in this file:
//!
//!   1. Give up root for good, before reading any input. Files are opened with the CALLER's own permissions (the
//!      kernel's "fsuid"), so Linux itself refuses whatever the caller could not read. There is no check first and
//!      open later that somebody could slip in between.
//!   2. Read full paths from standard input, each ended by a zero byte.
//!   3. Open each one read-only if it is an ordinary file, and pass the open file to clamd's fixed socket.
//!   4. Print one line for each: number, OK / FOUND / ERROR, "a" if it looks like an archive, and what clamd said.
//!
//! It takes no arguments or settings, starts no programs, writes no files and never prints what is in a file.
//! Exit codes: 0 every path was answered, 2 wrong use, 3 not installed properly, 4 the scanner does not answer,
//! 5 the caller stopped listening. Only 0 means that every path was answered.
use std::ffi::CString;
use std::fs::File;
use std::io::{self, BufRead, Read, Write};
use std::mem::{size_of, zeroed};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::net::UnixStream;
use std::process::exit;
use std::sync::{mpsc, Arc, Mutex};
use std::time::Duration;

const SOCKET: &str = "/run/clamav/clamd.ctl";
const USER: &str = "future-scan";
const MAX_PATH: u64 = 4096;

fn stop(code: i32, why: &str) -> ! {
    eprintln!("future-shield-scan: {why}");
    exit(code)
}

fn uid_of(name: &str) -> Option<u32> {
    std::fs::read_to_string("/etc/passwd").ok()?.lines().find_map(|l| {
        let mut p = l.split(':');
        (p.next()? == name).then(|| p.nth(1)?.parse().ok())?
    })
}

#[repr(C)]
struct CapHead { version: u32, pid: i32 }
#[repr(C)]
#[derive(Clone, Copy)]
struct CapData { effective: u32, permitted: u32, inheritable: u32 }

/// MUST run before any thread is created: setfsuid, capset and prctl act on the calling thread only, and threads made
/// later start with what this one has.
///
/// Root becomes: real user = caller (so they can stop it), effective and saved = future-scan, files = caller.
fn give_up_root(clamav: Option<u32>) -> Result<(), &'static str> {
    // SAFETY: plain system calls with values, or with structs that live until the call returns.
    unsafe {
        let me = libc::getuid();
        if me == 0 { return Err("root is not watched by real-time protection; use clamdscan"); }
        if libc::geteuid() != 0 { return Err("not installed setuid root"); }
        let scan = uid_of(USER).ok_or("the user future-scan does not exist")?;
        if scan == 0 || scan == me || Some(scan) == clamav { return Err("the user future-scan is not set up properly"); }
        let none = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
        if libc::setrlimit(libc::RLIMIT_CORE, &none) != 0 { return Err("could not switch off core files"); }
        if libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 { return Err("could not give up root"); }
        if libc::setresuid(me, scan, scan) != 0 { return Err("could not give up root"); }
        libc::setfsuid(me);
        let head = CapHead { version: 0x2008_0522, pid: 0 };
        let zero = [CapData { effective: 0, permitted: 0, inheritable: 0 }; 2];
        if libc::syscall(libc::SYS_capset, &head, zero.as_ptr()) != 0 { return Err("could not give up root"); }
        if libc::prctl(libc::PR_CAP_AMBIENT, libc::PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) != 0 { return Err("could not give up root"); }
        // Nobody, the caller included, may look into this process or take its open files.
        if libc::prctl(libc::PR_SET_DUMPABLE, 0, 0, 0, 0) != 0 || libc::prctl(libc::PR_GET_DUMPABLE, 0, 0, 0, 0) != 0 {
            return Err("could not close itself to others");
        }
        // Trust none of the above: look.
        let (mut r, mut e, mut s) = (0, 0, 0);
        libc::getresuid(&mut r, &mut e, &mut s);
        let files = libc::setfsuid(u32::MAX) as u32;
        if (r, e, s, files) != (me, scan, scan, me) || libc::setuid(0) == 0 || libc::seteuid(0) == 0 {
            return Err("could not give up root");
        }
        libc::umask(0o077);
    }
    Ok(())
}

/// The scanner, if it is really root's or clamav's program at the other end.
fn connect(clamav: Option<u32>) -> io::Result<UnixStream> {
    let s = UnixStream::connect(SOCKET)?;
    // SAFETY: `who` is as large as `len` says.
    let who = unsafe {
        let mut who: libc::ucred = zeroed();
        let mut len = size_of::<libc::ucred>() as libc::socklen_t;
        if libc::getsockopt(s.as_raw_fd(), libc::SOL_SOCKET, libc::SO_PEERCRED, (&raw mut who).cast(), &mut len) != 0 {
            return Err(io::Error::last_os_error());
        }
        who
    };
    if who.uid != 0 && Some(who.uid) != clamav { return Err(io::Error::other("another program answers in its place")); }
    s.set_read_timeout(Some(Duration::from_secs(400)))?;         // it may still be loading its virus list
    s.set_write_timeout(Some(Duration::from_secs(60)))?;
    Ok(s)
}

fn answer(s: &UnixStream) -> io::Result<String> {
    let mut b = Vec::new();
    io::BufReader::new(s.take(8192)).read_until(0, &mut b)?;
    if b.pop() != Some(0) { return Err(io::Error::other("the scanner broke off")); }
    Ok(String::from_utf8_lossy(&b).trim().to_owned())
}

/// Opens an ordinary file the way the caller could. Links, devices, pipes and the kernel's own files are refused.
fn open(path: &[u8]) -> io::Result<File> {
    let refuse = || io::Error::other("not an ordinary file");
    if path.first() != Some(&b'/') { return Err(io::Error::other("not a full path")); }
    let c = CString::new(path)?;
    // SAFETY: `c` ends in a zero byte, the structs are ours, and the new file handle is owned by `File` at once.
    unsafe {
        let mut st: libc::stat = zeroed();
        if libc::lstat(c.as_ptr(), &mut st) != 0 { return Err(io::Error::last_os_error()); }
        if st.st_mode & libc::S_IFMT != libc::S_IFREG { return Err(refuse()); }
        let fd = libc::open(c.as_ptr(), libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_NOCTTY | libc::O_CLOEXEC);
        if fd < 0 { return Err(io::Error::last_os_error()); }
        let f = File::from_raw_fd(fd);
        let mut fs: libc::statfs = zeroed();
        if libc::fstat(fd, &mut st) != 0 || libc::fstatfs(fd, &mut fs) != 0 { return Err(io::Error::last_os_error()); }
        if st.st_mode & libc::S_IFMT != libc::S_IFREG || [libc::PROC_SUPER_MAGIC, 0x6265_6572].contains(&(fs.f_type as i64)) {
            return Err(refuse());
        }
        Ok(f)
    }
}

/// Is it a zip, 7z, tar, or something a tar may be packed in? Only yes or no leaves this program.
fn archive(f: &File) -> bool {
    use std::os::unix::fs::FileExt;
    let mut b = [0u8; 262];
    let n = f.read_at(&mut b, 0).unwrap_or(0);
    let b = &b[..n];
    let starts: [&[u8]; 5] = [b"PK\x03\x04", b"7z\xbc\xaf\x27\x1c", b"\x1f\x8b", b"BZh", b"\xfd7zXZ\0"];
    starts.iter().any(|m| b.starts_with(m)) || b.get(257..262) == Some(b"ustar")
}

fn pass(s: &UnixStream, f: &File) -> io::Result<()> {
    (&*s).write_all(b"zFILDES\0")?;
    let (mut byte, fd) = ([0u8; 1], f.as_raw_fd());
    // SAFETY: the message points at buffers that outlive the call; `room` is aligned and large enough for one handle.
    unsafe {
        let mut room = [0u64; 4];
        let mut io_ = libc::iovec { iov_base: byte.as_mut_ptr().cast(), iov_len: 1 };
        let mut m: libc::msghdr = zeroed();
        (m.msg_iov, m.msg_iovlen, m.msg_control) = (&mut io_, 1, room.as_mut_ptr().cast());
        m.msg_controllen = libc::CMSG_SPACE(size_of::<i32>() as u32) as _;
        let c = libc::CMSG_FIRSTHDR(&m);
        ((*c).cmsg_level, (*c).cmsg_type) = (libc::SOL_SOCKET, libc::SCM_RIGHTS);
        (*c).cmsg_len = libc::CMSG_LEN(size_of::<i32>() as u32) as _;
        libc::CMSG_DATA(c).cast::<i32>().write_unaligned(fd);
        if libc::sendmsg(s.as_raw_fd(), &m, libc::MSG_NOSIGNAL) != 1 { return Err(io::Error::last_os_error()); }
    }
    Ok(())
}

fn check(path: &[u8], clamav: Option<u32>) -> (&'static str, bool, String) {
    let mut packed = false;
    let mut ask = || -> io::Result<String> {
        let f = open(path)?;
        packed = archive(&f);
        let s = connect(clamav)?;
        pass(&s, &f)?;
        answer(&s)
    };
    let said = match ask() { Ok(x) => x, Err(e) => return ("ERROR", packed, e.to_string()) };
    let said = said.split_once(": ").map_or(said.as_str(), |x| x.1);          // "fd[10]: Name FOUND"
    if said == "OK" { return ("OK", packed, String::new()); }
    if let Some(name) = said.strip_suffix(" FOUND") { return ("FOUND", packed, name.to_owned()); }
    ("ERROR", packed, said.strip_suffix(" ERROR").unwrap_or(said).to_owned())
}

fn main() {
    let clamav = uid_of("clamav");
    if let Err(why) = give_up_root(clamav) { stop(3, why) }
    if std::env::args_os().len() > 1 { stop(2, "takes no arguments; give it paths on standard input, each ended by a zero byte") }
    let alive = connect(clamav).and_then(|s| { (&s).write_all(b"zPING\0")?; answer(&s) });
    if alive.as_deref().ok() != Some("PONG") { stop(4, "the virus scanner does not answer") }

    let cores = std::thread::available_parallelism().map_or(2, |n| n.get()).clamp(1, 8);
    let (send, get) = mpsc::sync_channel::<(u64, Vec<u8>)>(cores * 4);
    let get = Arc::new(Mutex::new(get));
    let team: Vec<_> = (0..cores).map(|_| {
        let get = get.clone();
        std::thread::spawn(move || loop {
            let next = get.lock().unwrap().recv();
            let Ok((n, path)) = next else { return };
            let (state, packed, detail) = check(&path, clamav);
            let detail: String = detail.chars().take(200).map(|c| if c.is_control() { '?' } else { c }).collect();
            let line = format!("{n}\t{state}\t{}\t{detail}\n", if packed { "a" } else { "" });
            if io::stdout().lock().write_all(line.as_bytes()).is_err() { exit(5) }      // nobody is listening any more
        })
    }).collect();
    let mut input = io::stdin().lock();
    for n in 0.. {
        let mut path = Vec::new();
        match input.by_ref().take(MAX_PATH + 1).read_until(0, &mut path) {
            Ok(0) => break,
            Ok(_) if path.last() == Some(&0) => { path.pop(); }
            _ => stop(2, "a path is too long or not ended by a zero byte"),
        }
        if send.send((n, path)).is_err() { break }
    }
    drop(send);
    for t in team { let _ = t.join(); }
}
