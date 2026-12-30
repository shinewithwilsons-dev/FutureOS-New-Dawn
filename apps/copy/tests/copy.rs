// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Runs the real program on real files.
use std::fs::{self, File, Permissions};
use std::io::Write;
use std::os::unix::fs::{symlink, FileExt, MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant, SystemTime};

const EXE: &str = env!("CARGO_BIN_EXE_future-copy");

fn dir(name: &str) -> PathBuf {
    let d = Path::new(env!("CARGO_TARGET_TMPDIR")).join(name);
    let _ = Command::new("chmod").args(["-R", "u+rwx"]).arg(&d).stderr(Stdio::null()).status();
    let _ = fs::remove_dir_all(&d);
    fs::create_dir_all(&d).unwrap();
    d
}
fn run(args: &[&str], paths: &[&Path]) -> Output { Command::new(EXE).args(args).args(paths).output().unwrap() }
fn code(o: &Output) -> i32 { o.status.code().unwrap_or_else(|| panic!("killed: {o:?}")) }
/// Bytes that differ everywhere, so misplaced blocks are noticed.
fn data(n: usize, seed: u64) -> Vec<u8> {
    let mut x = seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1;
    let mut v = Vec::with_capacity(n + 8);
    while v.len() < n { x ^= x << 13; x ^= x >> 7; x ^= x << 17; v.extend_from_slice(&x.to_le_bytes()); }
    v.truncate(n);
    v
}
fn old(p: &Path, secs: u64) { File::open(p).unwrap().set_modified(SystemTime::UNIX_EPOCH + Duration::new(secs, 123_456_789)).unwrap(); }
fn no_parts(d: &Path) { for e in fs::read_dir(d).unwrap() { assert!(!e.unwrap().file_name().to_string_lossy().contains(".part")); } }

#[test]
fn exact_copies_of_all_sizes() {
    let d = dir("exact");
    let s = d.join("src");
    let sizes = [0, 1, 4095, 4096, 4097, 100_000, (8 << 20) + 1, (16 << 20) - 1, 16 << 20, (40 << 20) + 777, 24 << 20];
    for (i, n) in sizes.iter().enumerate() {
        let p = s.join(format!("deep/{i}/ünï code\n{i}"));
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, data(*n, i as u64)).unwrap();
    }
    fs::create_dir(d.join("out")).unwrap();
    let o = run(&[], &[&s, &d.join("out")]);
    assert_eq!(code(&o), 0, "{o:?}");
    for (i, n) in sizes.iter().enumerate() {
        assert!(fs::read(d.join(format!("out/src/deep/{i}/ünï code\n{i}"))).unwrap() == data(*n, i as u64), "size {n}");
    }
}

#[test]
fn many_files_and_nested_folders() {
    let d = dir("many");
    for i in 0..5000u64 {
        let p = d.join(format!("src/{}/{}/f{i}", i % 7, i % 50));
        if i < 350 { fs::create_dir_all(p.parent().unwrap()).unwrap(); }
        fs::write(p, data(i as usize % 9000, i)).unwrap();
    }
    assert_eq!(code(&run(&[], &[&d.join("src"), &d.join("copy")])), 0);
    assert!(Command::new("diff").arg("-r").arg(d.join("src")).arg(d.join("copy")).status().unwrap().success());
}

#[test]
fn permissions_and_times() {
    let d = dir("perm");
    let s = d.join("src");
    fs::create_dir_all(s.join("locked")).unwrap();
    for m in [0o400, 0o644, 0o755, 0o600, 0o4755] {
        let p = s.join(format!("locked/{m:o}"));
        fs::write(&p, "x").unwrap();
        old(&p, 1_000_000_000 + m as u64);
        fs::set_permissions(&p, Permissions::from_mode(m)).unwrap();
    }
    fs::set_permissions(s.join("locked"), Permissions::from_mode(0o555)).unwrap();
    old(&s.join("locked"), 900_000_000);
    old(&s, 800_000_000);
    let o = run(&[], &[&s, &d.join("copy")]);
    assert_eq!(code(&o), 0, "{o:?}");
    for p in ["", "locked", "locked/400", "locked/644", "locked/755", "locked/600", "locked/4755"] {
        let (a, b) = (fs::metadata(s.join(p)).unwrap(), fs::metadata(d.join("copy").join(p)).unwrap());
        assert_eq!((a.mode(), a.mtime(), a.mtime_nsec()), (b.mode(), b.mtime(), b.mtime_nsec()), "{p}");
    }
}

#[test]
fn symlinks_stay_links() {
    let d = dir("links");
    let s = d.join("src");
    fs::create_dir(&s).unwrap();
    fs::write(s.join("real"), "hello").unwrap();
    symlink("real", s.join("good")).unwrap();
    symlink("/nowhere/at/all", s.join("broken")).unwrap();
    symlink("..", s.join("loop")).unwrap();
    assert_eq!(code(&run(&[], &[&s, &d.join("copy")])), 0);
    for (n, t) in [("good", "real"), ("broken", "/nowhere/at/all"), ("loop", "..")] {
        assert_eq!(fs::read_link(d.join("copy").join(n)).unwrap(), Path::new(t));
        assert_eq!(fs::symlink_metadata(s.join(n)).unwrap().mtime_nsec(), fs::symlink_metadata(d.join("copy").join(n)).unwrap().mtime_nsec());
    }
}

#[test]
fn empty_folder() {
    let d = dir("empty");
    fs::create_dir_all(d.join("src/inner")).unwrap();
    assert_eq!(code(&run(&[], &[&d.join("src"), &d.join("copy")])), 0);
    assert_eq!(fs::read_dir(d.join("copy")).unwrap().count(), 1);
    assert_eq!(fs::read_dir(d.join("copy/inner")).unwrap().count(), 0);
}

#[test]
fn holes_stay_holes() {
    let d = dir("sparse");
    let f = File::create(d.join("a")).unwrap();
    f.write_all_at(&data(5000, 1), 0).unwrap();
    f.write_all_at(&data(5000, 2), 50 << 20).unwrap();
    f.set_len(90 << 20).unwrap();
    assert_eq!(code(&run(&[], &[&d.join("a"), &d.join("b")])), 0);
    assert!(fs::read(d.join("a")).unwrap() == fs::read(d.join("b")).unwrap());
    assert!(fs::metadata(d.join("b")).unwrap().blocks() * 512 < 1 << 20);
}

#[test]
fn existing_files() {
    let d = dir("existing");
    let (a, b) = (d.join("a"), d.join("b"));
    for (p, t) in [(&a, "new"), (&b, "old")] { fs::create_dir(p).unwrap(); fs::write(p.join("f"), t).unwrap(); }
    fs::write(a.join("only-a"), "1").unwrap();
    fs::write(b.join("only-b"), "2").unwrap();
    let merge = |arg: &[&str]| { let mut c = Command::new(EXE); c.args(arg).arg(a.join("f")).arg(a.join("only-a")).arg(&b); c.output().unwrap() };
    assert_eq!(code(&merge(&[])), 5);
    assert_eq!(fs::read_to_string(b.join("f")).unwrap(), "old");
    assert_eq!(fs::read_to_string(b.join("only-a")).unwrap(), "1");
    assert_eq!(code(&merge(&["--skip"])), 0);
    assert_eq!(fs::read_to_string(b.join("f")).unwrap(), "old");
    assert_eq!(code(&merge(&["--overwrite"])), 0);
    assert_eq!(fs::read_to_string(b.join("f")).unwrap(), "new");
    assert_eq!(fs::read_to_string(b.join("only-b")).unwrap(), "2");
    no_parts(&b);
}

#[test]
fn never_harms_the_source() {
    let d = dir("self");
    fs::create_dir_all(d.join("src/in")).unwrap();
    fs::write(d.join("src/f"), "keep").unwrap();
    symlink("src", d.join("alias")).unwrap();
    fs::hard_link(d.join("src/f"), d.join("src/in/f")).unwrap();
    assert_eq!(code(&run(&["--overwrite"], &[&d.join("src"), &d.join("src/in")])), 1);
    assert_eq!(code(&run(&["--overwrite"], &[&d.join("src"), &d.join("alias/in/new")])), 1);
    assert_eq!(code(&run(&["--overwrite"], &[&d.join("src/f"), &d.join("alias")])), 1);
    assert_eq!(code(&run(&["--overwrite"], &[&d.join("src/f"), &d.join("src/in")])), 1);
    assert_eq!(fs::read_to_string(d.join("src/f")).unwrap(), "keep");
    assert_eq!(fs::read_dir(d.join("src/in")).unwrap().count(), 1);
}

#[test]
fn one_bad_file_does_not_stop_the_rest() {
    let d = dir("bad");
    fs::create_dir(d.join("src")).unwrap();
    for n in ["a", "secret", "z"] { fs::write(d.join("src").join(n), n).unwrap(); }
    fs::set_permissions(d.join("src/secret"), Permissions::from_mode(0)).unwrap();
    let o = run(&["--progress=json"], &[&d.join("src"), &d.join("copy")]);
    assert_eq!(code(&o), 1);
    assert_eq!(fs::read_to_string(d.join("copy/z")).unwrap(), "z");
    assert!(!d.join("copy/secret").exists());
    let t = String::from_utf8(o.stdout).unwrap();
    assert!(t.contains("\"event\":\"error\"") && t.contains("secret") && t.lines().last().unwrap().contains("\"result\":\"errors\""), "{t}");
}

#[test]
fn pipes_do_not_hang_and_tags_are_kept() {
    let d = dir("odd");
    fs::create_dir(d.join("src")).unwrap();
    fs::write(d.join("src/f"), "x").unwrap();
    assert!(Command::new("mkfifo").arg(d.join("src/pipe")).status().unwrap().success());
    let n = std::ffi::CString::new(d.join("src/f").to_str().unwrap()).unwrap();
    assert_eq!(unsafe { libc::setxattr(n.as_ptr(), c"user.xdg.tags".as_ptr(), b"holiday".as_ptr() as _, 7, 0) }, 0);
    assert_eq!(code(&run(&[], &[&d.join("src"), &d.join("copy")])), 0);
    let n = std::ffi::CString::new(d.join("copy/f").to_str().unwrap()).unwrap();
    let mut b = [0u8; 20];
    assert_eq!(unsafe { libc::getxattr(n.as_ptr(), c"user.xdg.tags".as_ptr(), b.as_mut_ptr() as _, 20) }, 7);
    assert_eq!(&b[..7], b"holiday");
}

#[test]
fn cancel_removes_only_the_unfinished_file() {
    let d = dir("cancel");
    fs::create_dir(d.join("src")).unwrap();
    let block = data(1 << 20, 9);
    let mut f = File::create(d.join("src/big")).unwrap();
    for _ in 0..700 { f.write_all(&block).unwrap(); }
    drop(f);
    let mut c = Command::new(EXE).arg(d.join("src/big")).arg(d.join("big")).stderr(Stdio::null()).spawn().unwrap();
    let t = Instant::now();
    while fs::read_dir(&d).unwrap().count() < 2 { assert!(t.elapsed() < Duration::from_secs(10)); std::thread::sleep(Duration::from_micros(200)); }
    unsafe { libc::kill(c.id() as i32, libc::SIGTERM) };
    let t = Instant::now();
    assert_eq!(c.wait().unwrap().code(), Some(3));
    assert!(t.elapsed() < Duration::from_secs(5), "took {:?}", t.elapsed());
    assert_eq!(fs::read_dir(&d).unwrap().count(), 1);
    // While replacing a file, cancelling must leave the old one alone.
    fs::write(d.join("big"), "old").unwrap();
    let mut c = Command::new(EXE).arg("--overwrite").arg(d.join("src/big")).arg(d.join("big")).stderr(Stdio::null()).spawn().unwrap();
    while fs::read_dir(&d).unwrap().count() < 3 { std::thread::sleep(Duration::from_micros(200)); }
    unsafe { libc::kill(c.id() as i32, libc::SIGINT) };
    assert_eq!(c.wait().unwrap().code(), Some(3));
    assert_eq!(fs::read_to_string(d.join("big")).unwrap(), "old");
    no_parts(&d);
    fs::remove_dir_all(&d).unwrap();
}

/// A private 6 MB disk in memory, seen only by this test. No root needed.
fn on_small_disk(d: &Path, script: &str) -> Output {
    Command::new("unshare").args(["-rm", "sh", "-ec"])
        .arg(format!("mkdir -p small; mount -t tmpfs -o size=6m none small; {script}"))
        .env("FC", EXE).current_dir(d).output().unwrap()
}

#[test]
fn full_disk() {
    let d = dir("full");
    fs::create_dir(d.join("many")).unwrap();
    for i in 0..100 { fs::write(d.join(format!("many/{i}")), data(100_000, i)).unwrap(); }
    fs::write(d.join("big"), data(20 << 20, 1)).unwrap();
    // Many files: stops with 4, and every file that is there is a whole one.
    let o = on_small_disk(&d, "set +e; $FC many small; echo code $?; n=0; for f in small/many/*; do cmp $f many/${f##*/} || echo BROKEN; n=$((n+1)); done; [ $n -gt 20 ] && echo some");
    let t = String::from_utf8_lossy(&o.stdout).into_owned();
    assert!(t.contains("code 4") && t.contains("some") && !t.contains("BROKEN"), "{o:?}");
    // One file that is too big: nothing is left behind, and an old version survives.
    let o = on_small_disk(&d, "set +e; echo old >small/big; $FC --overwrite big small; echo code $?; ls -A small; cat small/big");
    assert_eq!(String::from_utf8_lossy(&o.stdout), "code 4\nbig\nold\n", "{o:?}");
}

#[test]
fn wrong_use() {
    assert_eq!(code(&run(&[], &[])), 2);
    assert_eq!(code(&run(&["--bogus"], &[Path::new("a"), Path::new("b")])), 2);
    assert_eq!(code(&run(&[], &[Path::new("/does/not/exist"), Path::new("/tmp")])), 1);
}

#[test]
fn move_on_the_same_disk_is_a_rename() {
    let d = dir("mv-same");
    fs::create_dir_all(d.join("src/in")).unwrap();
    fs::write(d.join("src/in/f"), "x").unwrap();
    let before = fs::metadata(d.join("src/in/f")).unwrap().ino();
    assert_eq!(code(&run(&["--move"], &[&d.join("src"), &d.join("new")])), 0);
    assert!(!d.join("src").exists());
    assert_eq!(fs::metadata(d.join("new/in/f")).unwrap().ino(), before);
}

#[test]
fn move_into_an_existing_folder_merges() {
    let d = dir("mv-merge");
    for (p, t) in [("a/s/same", "new"), ("a/s/only-a", "1"), ("a/s/sub/x", "2"), ("b/s/same", "old"), ("b/s/only-b", "3")] {
        fs::create_dir_all(d.join(p).parent().unwrap()).unwrap();
        fs::write(d.join(p), t).unwrap();
    }
    let read = |p: &str| fs::read_to_string(d.join(p)).unwrap();
    // Without permission to replace, the original in question stays and so does the old file.
    assert_eq!(code(&run(&["--move"], &[&d.join("a/s"), &d.join("b")])), 5);
    assert_eq!((read("a/s/same"), read("b/s/same"), read("b/s/only-a"), read("b/s/sub/x")), ("new".into(), "old".into(), "1".into(), "2".into()));
    assert!(!d.join("a/s/only-a").exists() && !d.join("a/s/sub").exists());
    assert_eq!(code(&run(&["--move", "--skip"], &[&d.join("a/s"), &d.join("b")])), 0);
    assert_eq!(read("a/s/same"), "new");
    assert_eq!(code(&run(&["--move", "--overwrite"], &[&d.join("a/s"), &d.join("b")])), 0);
    assert_eq!((read("b/s/same"), read("b/s/only-b")), ("new".into(), "3".into()));
    assert!(!d.join("a/s").exists());
}

#[test]
fn move_between_disks() {
    let d = dir("mv-other");
    fs::create_dir_all(d.join("src/deep/empty")).unwrap();
    for i in 0..300 { fs::write(d.join(format!("src/deep/{i}")), data(5000, i)).unwrap(); }
    symlink("deep", d.join("src/link")).unwrap();
    assert!(Command::new("cp").args(["-a", "src", "keep"]).current_dir(&d).status().unwrap().success());
    fs::write(d.join("one"), "one").unwrap();
    let o = on_small_disk(&d, "$FC --move src one small; diff -r --no-dereference keep small/src; cat small/one; ls");
    assert_eq!(String::from_utf8_lossy(&o.stdout), "onekeep\nsmall\n", "{o:?}");
}

#[test]
fn failed_move_keeps_every_original() {
    let d = dir("mv-full");
    fs::create_dir(d.join("src")).unwrap();
    for i in 0..100 { fs::write(d.join(format!("src/{i}")), data(100_000, i)).unwrap(); }
    let o = on_small_disk(&d, "set +e; $FC --move src small; echo code $?; ls src | wc -l");
    assert_eq!(String::from_utf8_lossy(&o.stdout), "code 4\n100\n", "{o:?}");
    // One file that cannot be written: only that original stays.
    let o = on_small_disk(&d, "set +e; rm src/[1-9]*; echo x >src/a; echo x >src/b; mkdir -p small/src/b; $FC --move --overwrite src small; echo code $?; ls src");
    assert_eq!(String::from_utf8_lossy(&o.stdout), "code 5\nb\n", "{o:?}");
}

#[test]
fn check_lists_only_real_conflicts() {
    let d = dir("check");
    for p in ["a/s/same", "a/s/new", "a/s/sub/deep", "b/s/same", "b/s/sub/deep"] {
        fs::create_dir_all(d.join(p).parent().unwrap()).unwrap();
        fs::write(d.join(p), p).unwrap();
    }
    let o = run(&["--check", "--progress=none"], &[&d.join("a/s"), &d.join("b")]);
    let mut l: Vec<_> = std::str::from_utf8(&o.stdout).unwrap().lines().map(PathBuf::from).collect();
    l.sort();
    assert_eq!((code(&o), l), (5, vec![d.join("b/s/same"), d.join("b/s/sub/deep")]));
    assert!(!d.join("b/s/new").exists());
    assert_eq!(code(&run(&["--check"], &[&d.join("a/s"), &d.join("b/s")])), 0);
}

#[test]
fn names_from_standard_input() {
    let d = dir("stdin");
    fs::create_dir(d.join("out")).unwrap();
    for n in ["a", "with\nline"] { fs::write(d.join(n), n).unwrap(); }
    let mut c = Command::new(EXE).args(["--stdin0", "out"]).current_dir(&d).stdin(Stdio::piped()).spawn().unwrap();
    c.stdin.take().unwrap().write_all(b"a\0with\nline\0").unwrap();
    assert_eq!(c.wait().unwrap().code(), Some(0));
    assert_eq!(fs::read_to_string(d.join("out/with\nline")).unwrap(), "with\nline");
}
