// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! The few Linux calls that std does not offer.
use std::ffi::CString;
use std::fs::File;
use std::io::{self, Error};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

fn check(r: libc::c_int) -> io::Result<()> {
    if r == -1 { Err(Error::last_os_error()) } else { Ok(()) }
}

fn cstr(p: &Path) -> io::Result<CString> {
    CString::new(p.as_os_str().as_bytes()).map_err(|_| Error::from_raw_os_error(libc::EINVAL))
}

fn stamp(secs: i64) -> [libc::timespec; 2] {
    [libc::timespec { tv_sec: 0, tv_nsec: libc::UTIME_OMIT }, libc::timespec { tv_sec: secs as _, tv_nsec: 0 }]
}

pub fn set_mtime(f: &File, secs: i64) -> io::Result<()> {
    check(unsafe { libc::futimens(f.as_raw_fd(), stamp(secs).as_ptr()) })
}

/// For folders and links: does not follow a link.
pub fn set_path_mtime(p: &Path, secs: i64) -> io::Result<()> {
    let c = cstr(p)?;
    check(unsafe { libc::utimensat(libc::AT_FDCWD, c.as_ptr(), stamp(secs).as_ptr(), libc::AT_SYMLINK_NOFOLLOW) })
}

/// Free space for an ordinary user on the disk that holds `dir`.
pub fn free_space(dir: &Path) -> Option<u64> {
    let c = cstr(dir).ok()?;
    let mut s: libc::statvfs = unsafe { std::mem::zeroed() };
    (unsafe { libc::statvfs(c.as_ptr(), &mut s) } == 0).then(|| s.f_bavail as u64 * s.f_frsize as u64)
}

/// Memory that programs can still use without swapping.
pub fn free_memory() -> u64 {
    std::fs::read_to_string("/proc/meminfo").ok()
        .and_then(|t| t.lines().find_map(|l| l.strip_prefix("MemAvailable:")?.trim().split(' ').next()?.parse::<u64>().ok()))
        .map_or(1 << 30, |kb| kb << 10)
}

/// (year, month 1-12, day, hour, minute, second) in local time: zip's old dates have no time zone.
pub fn local_time(secs: i64) -> (i32, u32, u32, u32, u32, u32) {
    let t = secs as libc::time_t;
    let mut m: libc::tm = unsafe { std::mem::zeroed() };
    if unsafe { libc::localtime_r(&t, &mut m) }.is_null() { return (1980, 1, 1, 0, 0, 0); }
    (m.tm_year + 1900, m.tm_mon as u32 + 1, m.tm_mday as u32, m.tm_hour as u32, m.tm_min as u32, m.tm_sec as u32)
}

pub fn from_local_time(y: i32, mo: u32, d: u32, h: u32, mi: u32, s: u32) -> i64 {
    let mut m: libc::tm = unsafe { std::mem::zeroed() };
    (m.tm_year, m.tm_mon, m.tm_mday) = (y - 1900, mo as i32 - 1, d as i32);
    (m.tm_hour, m.tm_min, m.tm_sec, m.tm_isdst) = (h as i32, mi as i32, s as i32, -1);
    unsafe { libc::mktime(&mut m) as i64 }
}

extern "C" fn on_signal(_: libc::c_int) {
    crate::report::CANCEL.store(true, std::sync::atomic::Ordering::Relaxed);
}

/// Ctrl+C, a closed terminal and a polite "stop" all cancel cleanly.
pub fn catch_signals() {
    unsafe {
        let mut a: libc::sigaction = std::mem::zeroed();
        a.sa_sigaction = on_signal as extern "C" fn(libc::c_int) as usize;
        for s in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
            libc::sigaction(s, &a, std::ptr::null_mut());
        }
    }
}
