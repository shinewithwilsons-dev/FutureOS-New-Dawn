// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Thin, safe wrappers around the Linux calls that std does not offer.
use std::ffi::{CString, OsStr};
use std::fs::{File, Metadata, OpenOptions};
use std::io::{self, Error};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

const FICLONE: libc::c_ulong = 0x4004_9409;

fn check(r: libc::c_int) -> io::Result<()> {
    if r == -1 { Err(Error::last_os_error()) } else { Ok(()) }
}

fn cstr(s: &OsStr) -> io::Result<CString> {
    CString::new(s.as_bytes()).map_err(|_| Error::from_raw_os_error(libc::EINVAL))
}

/// Shares the data blocks instead of copying them (btrfs, XFS). Instant, and takes no extra space.
pub fn reflink(src: &File, dst: &File) -> io::Result<()> {
    check(unsafe { libc::ioctl(dst.as_raw_fd(), FICLONE as _, src.as_raw_fd()) })
}

/// Copies inside the kernel from `off` in src to the same place in dst.
pub fn copy_range(src: &File, dst: &File, off: u64, len: usize) -> io::Result<usize> {
    let (mut a, mut b) = (off as libc::loff_t, off as libc::loff_t);
    let n = unsafe { libc::copy_file_range(src.as_raw_fd(), &mut a, dst.as_raw_fd(), &mut b, len, 0) };
    if n < 0 { Err(Error::last_os_error()) } else { Ok(n as usize) }
}

/// Reserves space, so a disk that is too small is noticed before any time is spent.
pub fn reserve(f: &File, len: u64) -> io::Result<()> {
    check(unsafe { libc::fallocate(f.as_raw_fd(), libc::FALLOC_FL_KEEP_SIZE, 0, len as libc::off_t) })
}

/// The next stretch of real data at or after `off`; None when only a hole is left.
pub fn next_data(f: &File, off: u64, size: u64) -> io::Result<Option<(u64, u64)>> {
    let a = unsafe { libc::lseek(f.as_raw_fd(), off as libc::off_t, libc::SEEK_DATA) };
    if a < 0 {
        let e = Error::last_os_error();
        return if e.raw_os_error() == Some(libc::ENXIO) { Ok(None) } else { Err(e) };
    }
    let b = unsafe { libc::lseek(f.as_raw_fd(), a, libc::SEEK_HOLE) };
    if b < 0 { return Err(Error::last_os_error()); }
    Ok(Some((a as u64, (b as u64).min(size))))
}

/// The same open file again, but reading or writing the disk directly instead of through the cache.
pub fn reopen_direct(f: &File, write: bool) -> io::Result<File> {
    OpenOptions::new().read(!write).write(write).custom_flags(libc::O_DIRECT).open(format!("/proc/self/fd/{}", f.as_raw_fd()))
}

/// True on ext4, XFS and btrfs. On FAT, setting a file's size first would write all of it twice.
pub fn likes_direct(f: &File) -> bool {
    let mut s: libc::statfs = unsafe { std::mem::zeroed() };
    let ok = unsafe { libc::fstatfs(f.as_raw_fd(), &mut s) } == 0;
    ok && [0xEF53, 0x5846_5342, 0x9123_683E].contains(&(s.f_type as i64))
}

/// Waits until everything written to the disk that holds `p` is really on it.
pub fn flush_disk(p: &Path) -> io::Result<()> {
    let dir = match p.parent() { Some(d) if !d.as_os_str().is_empty() => d, _ => Path::new(".") };
    let f = File::open(dir)?;
    check(unsafe { libc::syncfs(f.as_raw_fd()) })
}

/// Starts writing this part of the file to the disk, or waits until it is there.
pub fn write_out(f: &File, off: u64, len: u64, wait: bool) -> io::Result<()> {
    let how = libc::SYNC_FILE_RANGE_WRITE | if wait { libc::SYNC_FILE_RANGE_WAIT_BEFORE | libc::SYNC_FILE_RANGE_WAIT_AFTER } else { 0 };
    check(unsafe { libc::sync_file_range(f.as_raw_fd(), off as libc::off64_t, len as libc::off64_t, how) })
}

/// True if `dir` is on something people pull out: a USB stick or disk, or a memory card.
pub fn pulls_out(dir: &Path) -> bool {
    let find = || -> Option<bool> {
        let f = File::open(dir).ok()?;
        let info = std::fs::read_to_string(format!("/proc/self/fdinfo/{}", f.as_raw_fd())).ok()?;
        let id = info.lines().find_map(|l| l.strip_prefix("mnt_id:"))?.trim().to_owned();
        let mounts = std::fs::read_to_string("/proc/self/mountinfo").ok()?;
        let line = mounts.lines().find(|l| l.split(' ').next() == Some(&id))?;
        let disk = std::fs::canonicalize(line.split_once(" - ")?.1.split(' ').nth(1)?).ok()?;
        Some(plugged_in(Path::new("/sys/class/block"), disk.file_name()?, 0))
    };
    find().unwrap_or(false)
}

/// Follows a disk's place in /sys. An encrypted disk is looked through to the real one below it.
pub fn plugged_in(blocks: &Path, disk: &OsStr, depth: u8) -> bool {
    let Ok(place) = std::fs::canonicalize(blocks.join(disk)) else { return false };
    if place.components().any(|c| { let c = c.as_os_str().as_bytes(); c.starts_with(b"usb") || c.starts_with(b"mmc_host") }) { return true; }
    let says = |p: &Path| std::fs::read(p.join("removable")).is_ok_and(|v| v.starts_with(b"1"));
    if says(&place) || place.parent().is_some_and(says) { return true; }
    depth < 4 && std::fs::read_dir(place.join("slaves")).is_ok_and(|l| l.flatten().any(|e| plugged_in(blocks, &e.file_name(), depth + 1)))
}

/// Renames, but never replaces something that appeared there in the meantime.
pub fn rename_new(a: &Path, b: &Path) -> io::Result<()> {
    let (x, y) = (cstr(a.as_os_str())?, cstr(b.as_os_str())?);
    let r = check(unsafe {
        libc::renameat2(libc::AT_FDCWD, x.as_ptr(), libc::AT_FDCWD, y.as_ptr(), libc::RENAME_NOREPLACE)
    });
    match r {
        // Some network disks do not know "do not replace": look first, then rename.
        Err(e) if matches!(e.raw_os_error(), Some(libc::EINVAL | libc::ENOSYS)) => match b.symlink_metadata() {
            Ok(_) => Err(Error::from_raw_os_error(libc::EEXIST)),
            Err(_) => std::fs::rename(a, b),
        },
        r => r,
    }
}

fn times(m: &Metadata) -> [libc::timespec; 2] {
    [
        libc::timespec { tv_sec: m.atime() as _, tv_nsec: m.atime_nsec() as _ },
        libc::timespec { tv_sec: m.mtime() as _, tv_nsec: m.mtime_nsec() as _ },
    ]
}

pub fn set_times(f: &File, m: &Metadata) -> io::Result<()> {
    check(unsafe { libc::futimens(f.as_raw_fd(), times(m).as_ptr()) })
}

pub fn set_link_times(p: &Path, m: &Metadata) -> io::Result<()> {
    let c = cstr(p.as_os_str())?;
    check(unsafe { libc::utimensat(libc::AT_FDCWD, c.as_ptr(), times(m).as_ptr(), libc::AT_SYMLINK_NOFOLLOW) })
}

pub fn make_fifo(p: &Path, mode: u32) -> io::Result<()> {
    let c = cstr(p.as_os_str())?;
    check(unsafe { libc::mkfifo(c.as_ptr(), mode as libc::mode_t) })
}

/// Copies tags, ratings, comments (user.*) and access lists. Returns false if some could not be kept.
pub fn copy_xattrs(src: &File, dst: &File) -> bool {
    let fd = src.as_raw_fd();
    let n = unsafe { libc::flistxattr(fd, std::ptr::null_mut(), 0) };
    if n <= 0 { return true; }                     // nothing there, or the filesystem has none
    let mut names = vec![0u8; n as usize];
    let n = unsafe { libc::flistxattr(fd, names.as_mut_ptr() as _, names.len()) };
    if n < 0 { return false; }
    let mut ok = true;
    for name in names[..n as usize].split_inclusive(|&b| b == 0) {
        if !(name.starts_with(b"user.") || name.starts_with(b"system.posix_acl_")) { continue; }
        let p = name.as_ptr() as *const libc::c_char;       // still ends in its zero byte
        let len = unsafe { libc::fgetxattr(fd, p, std::ptr::null_mut(), 0) };
        if len < 0 { ok = false; continue; }
        let mut v = vec![0u8; len as usize];
        let len = unsafe { libc::fgetxattr(fd, p, v.as_mut_ptr() as _, v.len()) };
        ok &= len >= 0
            && unsafe { libc::fsetxattr(dst.as_raw_fd(), p, v.as_ptr() as _, len as usize, 0) } == 0;
    }
    ok
}

extern "C" fn on_signal(_: libc::c_int) {
    crate::CANCEL.store(true, std::sync::atomic::Ordering::Relaxed);
}

/// Ctrl+C, a closed terminal and a polite "stop" from the desktop all cancel the copy cleanly.
pub fn catch_signals() {
    unsafe {
        let mut a: libc::sigaction = std::mem::zeroed();
        a.sa_sigaction = on_signal as extern "C" fn(libc::c_int) as usize;
        for s in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
            libc::sigaction(s, &a, std::ptr::null_mut());
        }
    }
}

/// The same signals for a program with a window: `stop` runs on a thread of its own, so it also works
/// while the window is waiting for an answer. Call this before any other thread exists.
pub fn on_signals(stop: impl Fn() + Send + 'static) {
    unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        for s in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] { libc::sigaddset(&mut set, s); }
        libc::pthread_sigmask(libc::SIG_BLOCK, &set, std::ptr::null_mut());
        std::thread::spawn(move || loop {
            let mut got = 0;
            if libc::sigwait(&set, &mut got) == 0 { stop(); }
        });
    }
}
