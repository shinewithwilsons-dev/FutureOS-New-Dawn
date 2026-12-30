# future-shield-scan

A small helper that has files checked for viruses without real-time protection checking each of them a second time.
Future Shield and Future Archive use it through `future_shield/scanfiles.py`. Without it they still work, only slower.

## What it may do
- Read full paths from standard input (each ended by a zero byte), open each one read-only, pass it to clamd, print one line.
- Nothing else: no arguments, no settings, no programs started, no files written, no file contents printed.

## Why it is setuid root
Only to become the system user `future-scan` (no shell, no home). Root is given up for good before any input is read.
Files are opened with the caller's own permissions (Linux "fsuid"), so the kernel refuses what the caller can't read.

It speaks clamd's own protocol (one PING, then FILDES for each file) instead of starting `clamdscan`: that way no other
program ever runs with these rights, and there is no command line anybody could add something to.

## Installing (for the kit)
1. `/usr/libexec/future-shield-scan`, owner root:root, mode 4755
2. `install/future-scan.sysusers` as `/usr/lib/sysusers.d/future-scan.conf`
3. In `/etc/clamav/clamd.conf`, below `OnAccessExcludeUname clamav`: `OnAccessExcludeUname future-scan`

All three are needed. If the helper or the user is missing, Shield falls back to clamdscan. If only step 3 is missing,
scans are just as slow as before.

## Tests
`tests/test_misuse.py`, as root in a throw-away system. It uses a stand-in for clamd, so it stops if a real one is there.

## Which rule exempts it (measured on ClamAV 1.4.6)
Only `OnAccessExcludeUname future-scan`. `/proc/<pid>` belongs to `future-scan` while it runs, not to root, although the
process is not dumpable. Without that line the helper is blocked like any user, even with `OnAccessExcludeRootUID yes`;
with it, it works even with `OnAccessExcludeRootUID no`.
