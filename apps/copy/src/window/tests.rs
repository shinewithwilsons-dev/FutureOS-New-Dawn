// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! The whole window without a screen: its buttons, with the real copy engine and real files.
use super::app::{App, Button, Page};
use super::logic::Clip;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering::Relaxed};
use std::sync::mpsc::{channel, Receiver};
use std::sync::Arc;
use std::time::{Duration, Instant};

struct Dir(PathBuf);
impl Drop for Dir { fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); } }
impl std::ops::Deref for Dir { type Target = Path; fn deref(&self) -> &Path { &self.0 } }

fn dir() -> Dir {
    static N: AtomicU32 = AtomicU32::new(0);
    let d = std::env::temp_dir().join(format!("fc-window-{}-{}", std::process::id(), N.fetch_add(1, Relaxed)));
    fs::create_dir_all(d.join("src")).unwrap();
    fs::create_dir_all(d.join("out")).unwrap();
    for i in 0..20 { fs::write(d.join(format!("src/f{i}")), format!("new{i}")).unwrap(); }
    Dir(d)
}

fn old(d: &Dir) {
    fs::create_dir(d.join("out/src")).unwrap();
    fs::write(d.join("out/src/f1"), "old").unwrap();
}

fn empty(d: &Dir) -> bool { fs::read_dir(d.join("out")).unwrap().next().is_none() }

fn app(moving: bool) -> App { App::new(moving, Arc::new(|| {})) }

fn start(d: &Dir, moving: bool, name: &str) -> App {
    let mut a = app(moving);
    a.begin(&[d.join(name)], &d.join("out"));
    a
}

fn wait(a: &mut App, until: impl Fn(&App) -> bool) {
    let t = Instant::now();
    while !until(a) {
        assert!(t.elapsed() < Duration::from_secs(20), "took too long: {:?} {} {}", a.page, a.title, a.detail);
        a.tick(Instant::now());
        std::thread::sleep(Duration::from_millis(1));
    }
}

fn read(p: PathBuf) -> String { fs::read_to_string(p).unwrap() }

#[test]
fn copies_and_closes() {
    let d = dir();
    let mut a = start(&d, false, "src");
    assert_eq!(a.title, "Copying “src” to “out”");
    wait(&mut a, |a| a.closed);
    assert_eq!(a.detail, "Copied.");
    assert!(read(d.join("out/src/f7")) == "new7" && d.join("src/f7").exists());
}

#[test]
fn moves() {
    let d = dir();
    let mut a = start(&d, true, "src");
    wait(&mut a, |a| a.closed);
    assert!(d.join("out/src/f7").exists() && !d.join("src").exists());
}

#[test]
fn asks_before_replacing() {
    for (button, text) in [(Button::Replace, "new1"), (Button::Keep, "old")] {
        let d = dir();
        old(&d);
        let mut a = start(&d, false, "src");
        wait(&mut a, |a| a.page == Page::Ask);
        assert!(a.list.len() == 1 && a.focus == Button::Keep && a.title.contains("Replace it?"));
        assert!(!d.join("out/src/f2").exists(), "nothing happens before the answer");
        a.press(button);
        wait(&mut a, |a| a.page == Page::End);
        assert!(read(d.join("out/src/f1")) == text && d.join("out/src/f2").exists());
    }
}

#[test]
fn cancel_at_the_question_changes_nothing() {
    let d = dir();
    old(&d);
    let mut a = start(&d, true, "src");
    wait(&mut a, |a| a.page == Page::Ask);
    a.cancel();
    assert!(a.closed && fs::read_dir(d.join("out/src")).unwrap().count() == 1 && d.join("src/f1").exists());
    assert_eq!(read(d.join("out/src/f1")), "old");
}

#[test]
fn errors_are_listed_and_stay() {
    use std::os::unix::fs::PermissionsExt;
    if unsafe { libc::geteuid() } == 0 { return; }                      // root may read everything
    let d = dir();
    fs::set_permissions(d.join("src/f3"), fs::Permissions::from_mode(0)).unwrap();
    let mut a = start(&d, false, "src");
    wait(&mut a, |a| a.page == Page::End);
    assert_eq!(a.title, "1 item could not be copied. The other 19 files were.");
    assert!(a.list.len() == 1 && a.list[0].0.ends_with("f3") && a.list[0].1.contains("permission"));
    assert_eq!(a.tick(Instant::now() + Duration::from_secs(9)), None);  // stays, and costs nothing
    assert!(!a.closed && a.label(Button::Stop) == "Close");
}

fn big(d: &Dir) {
    let mut f = fs::File::create(d.join("big")).unwrap();
    for i in 0..400u32 { f.write_all(&vec![i as u8; 1 << 20]).unwrap(); }
}

#[test]
fn cancel_and_close_while_copying() {
    let d = dir();
    big(&d);
    for close in [false, true] {
        let mut a = start(&d, false, "big");
        wait(&mut a, |_| !empty(&d));
        if close { a.close() } else { a.press(Button::Stop) }
        assert!(!a.closed, "waits until the unfinished file is gone");
        wait(&mut a, |a| if close { a.closed } else { a.page == Page::End });
        assert!(empty(&d));
        assert!(close || a.title == "Cancelled. Nothing was copied.", "{}", a.title);
    }
    let mut a = start(&d, false, "big");
    wait(&mut a, |_| !empty(&d));
    a.abandon();
    assert!(empty(&d));
}

#[test]
fn cancel_during_the_first_check() {
    let d = dir();
    for close in [false, true] {
        let mut a = start(&d, true, "src");
        if close { a.close() } else { a.cancel() }
        wait(&mut a, |a| if close { a.closed } else { a.page == Page::End });
        assert!(empty(&d) && d.join("src/f1").exists());
        assert!(close || a.title == "Cancelled. Nothing was moved.");
    }
}

fn clip(c: Result<Option<Clip>, String>) -> Receiver<Result<Option<Clip>, String>> {
    let (s, r) = channel();
    s.send(c).unwrap();
    r
}

#[test]
fn paste() {
    static CLEARED: AtomicU32 = AtomicU32::new(0);
    for cut in [false, true] {
        let d = dir();
        let mut a = app(false);
        let files = vec![d.join("src/f1"), d.join("src/f2")];
        a.paste(clip(Ok(Some(Clip { files, cut, ..Clip::default() }))), d.join("out"), |c, f| { assert!(f.ends_with("out")); CLEARED.fetch_add(c.files.len() as u32, Relaxed); });
        wait(&mut a, |a| a.closed);
        assert!(d.join("out/f2").exists() && d.join("src/f2").exists() != cut);
    }
    assert_eq!(CLEARED.load(Relaxed), 2);                               // only after the cut
}

#[test]
fn paste_without_files() {
    let away = Clip { elsewhere: 1, files: vec!["/a".into()], cut: true, ..Clip::default() };
    for (c, words) in [(Ok(None), "no files"), (Ok(Some(Clip::default())), "no files"), (Ok(Some(away)), "could not be started"), (Err("x".into()), "could not be read")] {
        let mut a = app(false);
        a.paste(clip(c), "/nowhere".into(), |_, _| panic!("nothing was moved"));
        wait(&mut a, |a| a.page == Page::End);
        assert!(a.title.contains(words), "{}", a.title);
    }
}

#[test]
fn beside_itself_and_refusals() {
    let d = dir();
    let mut a = app(false);
    a.begin(&[d.join("src/f1"), d.join("src/f2")], &d.join("src"));
    wait(&mut a, |a| a.closed);
    assert!(read(d.join("src/f1 (copy)")) == "new1" && d.join("src/f2 (copy)").exists());
    let mut a = app(true);
    a.begin(&[d.join("src/f1")], &d.join("src"));
    assert!(a.page == Page::End && a.title.contains("already in that folder"));
    fs::create_dir(d.join("src/inner")).unwrap();
    let mut a = app(true);
    a.begin(&[d.join("src")], &d.join("src/inner"));
    wait(&mut a, |a| a.page == Page::End);
    assert!(a.title.contains("into itself") && d.join("src/f1").exists(), "{}", a.title);
}

#[test]
fn keyboard_goes_around_the_buttons() {
    let d = dir();
    old(&d);
    let mut a = start(&d, false, "src");
    wait(&mut a, |a| a.page == Page::Ask);
    let mut seen = vec![];
    for _ in 0..4 { a.move_focus(1); seen.push((a.row, a.focus)); }
    assert_eq!(seen, [(None, Button::Stop), (Some(0), Button::Stop), (None, Button::Replace), (None, Button::Keep)]);
    a.move_focus(-1);
    assert_eq!(a.focus, Button::Replace);
    a.list = vec![Default::default(); 12];
    let rows: Vec<_> = [1, 1, 5, 99, -5, isize::MIN, -1].into_iter().map(|by| { a.move_row(by); a.row.unwrap() }).collect();
    assert_eq!(rows, [0, 1, 6, 11, 6, 0, 0]);
    a.press(Button::Keep);
    assert_eq!((a.row, a.focus), (None, Button::Stop));
}

#[test]
fn chooser() {
    use std::os::unix::fs::PermissionsExt;
    let d = dir();
    let (tool, last) = (d.join("kdialog"), d.join("conf/last"));
    for (script, want) in [("printf '/some/where \\n'", Some("/some/where ")), ("exit 1", None)] {     // a name ending in a space; Cancel
        fs::write(&tool, format!("#!/bin/sh\necho \"$@\" > '{}'\n{script}\n", d.join("args").display())).unwrap();
        fs::set_permissions(&tool, fs::Permissions::from_mode(0o755)).unwrap();
        assert_eq!(super::choose_folder(&tool, &last, true, 3).unwrap(), want.map(PathBuf::from));
    }
    assert!(read(d.join("args")).contains("Move 3 items to…") && read(d.join("args")).contains("/some/where "));     // starts where it was last
    assert!(super::choose_folder(Path::new("/no/such/tool"), &last, false, 1).is_err());
}

/// Draws the pages; with FUTURE_COPY_PICTURES set to a folder they are also saved there, to look at.
#[test]
fn draws_every_page() {
    use super::draw::{arrange, paint, Canvas, Mouse, Type, WIDTH};
    use super::look;
    let save = std::env::var_os("FUTURE_COPY_PICTURES").map(PathBuf::from);
    let d = dir();
    old(&d);
    fs::write(d.join("src/Ein sehr langer Name mit vielen Wörtern, damit er bestimmt nicht in eine Zeile passt.txt"), "").unwrap();
    for n in ["Ein sehr langer Name mit vielen Wörtern, damit er bestimmt nicht in eine Zeile passt.txt", "写真 2026.jpg", "صورة.png", "Привет 🎉.txt", "a\nb"] {
        for s in ["src", "out/src"] { fs::write(d.join(s).join(n), "x").unwrap(); }
    }
    let mut type_ = Type::new();
    let mut picture = |a: &App, name: &str, scale: f32, dark: bool, extra: f32| {
        let look = look::choose(if dark { r#"{"mode":"dark"}"# } else { "" }, "");
        let h = arrange(a, &mut type_, WIDTH, 0.0, scale).height + extra;
        let l = arrange(a, &mut type_, WIDTH, h, scale);
        assert_eq!(l.height, h - extra, "asks for one height and stays with it");
        let last = l.buttons.last().unwrap().1;
        assert!(last.x >= 0.0 && l.buttons.iter().all(|b| b.1.y + b.1.h <= h), "{:?}", l.buttons);
        for p in l.buttons.windows(2) { assert!(p[1].1.x + p[1].1.w < p[0].1.x); }
        assert_eq!(l.button_at((last.x + 5.0, last.y + 5.0)), Some(l.buttons.last().unwrap().0));
        let (w, h) = ((WIDTH * scale) as usize, (h * scale) as usize);
        let mut px = vec![0u32; w * h];
        paint(a, &l, &mut type_, &mut Canvas { px: &mut px, w, h, scale }, &look, &Mouse { over: Some(Button::Stop), down: None }, 0.0, 0.6);
        assert!(px.iter().filter(|p| **p == look.ink).count() > 50, "there is text");
        if let Some(s) = &save {
            let mut o = format!("P6 {w} {h} 255\n").into_bytes();
            for p in &px { o.extend_from_slice(&p.to_be_bytes()[1..]); }
            fs::write(s.join(format!("{name}.ppm")), o).unwrap();
        }
        l
    };
    let mut a = start(&d, false, "src");
    let ready = picture(&a, "1-ready", 1.0, false, 0.0).height;
    a.bar = Some(0.42);
    a.detail = "999,999 of 999,999 files · 999 MB of 99.9 GB · 186 MB a second · about 55 minutes left".into();
    assert_eq!(picture(&a, "2-working", 1.0, false, 0.0).height, ready, "the window must not jump");
    picture(&a, "3-working-dark-double", 2.0, true, 0.0);
    wait(&mut a, |a| a.page == Page::Ask);
    let l = picture(&a, "4-ask", 1.0, false, 0.0);
    assert!(l.list.is_some() && l.max_scroll() == 0.0);
    assert_eq!(l.buttons.len(), 5);
    picture(&a, "5-ask-dark-1.5", 1.5, true, 0.0);
    a.list = (0..200).map(|i| (format!("/mnt/usb/Photos/file{i}.jpg"), "You don't have permission to read or change this.".into())).collect();
    a.page = Page::End;
    a.title = "200 items could not be copied. The other 9,800 files were.".into();
    let l = picture(&a, "6-errors", 1.0, false, 60.0);
    assert!(l.max_scroll() > 8000.0 && l.thumb(l.max_scroll()).unwrap().y > l.thumb(0.0).unwrap().y);
}

#[test]
fn screen_readers_find_everything() {
    use super::{access, draw::{arrange, Type, WIDTH}};
    use accesskit::{Action, Node, NodeId, Role};
    let d = dir();
    old(&d);
    let mut type_ = Type::new();
    let mut look = |a: &App| {
        let l = arrange(a, &mut type_, WIDTH, 0.0, 1.0);
        let t = access::tree(a, &l, 0.0, 1.0);
        let n: std::collections::HashMap<NodeId, Node> = t.nodes.into_iter().collect();
        assert!(n.contains_key(&t.focus) && n.values().flat_map(|x| x.children()).all(|c| n.contains_key(c)), "no loose ends");
        assert_eq!(n.values().map(|x| x.children().len()).sum::<usize>(), n.len() - 1, "everything can be reached");
        assert!(n.values().filter(|x| !matches!(x.role(), Role::Window | Role::Dialog | Role::AlertDialog)).all(|x| x.bounds().is_some_and(|b| b.x1 > b.x0 && b.y1 > b.y0)));
        (n[&t.focus].clone(), n)
    };
    let all = |n: &std::collections::HashMap<NodeId, Node>, r: Role| { let mut v: Vec<_> = n.values().filter(|x| x.role() == r).cloned().collect(); v.sort_by_key(|x| x.bounds().map(|b| b.x0 as i64)); v };
    let mut a = start(&d, false, "src");
    a.bar = Some(0.426);
    let (_, n) = look(&a);
    assert_eq!(all(&n, Role::ProgressIndicator)[0].numeric_value(), Some(42.0));
    assert!(all(&n, Role::Label).iter().any(|x| x.value() == Some("Copying “src” to “out”")));
    wait(&mut a, |a| a.page == Page::Ask);
    let (f, n) = look(&a);
    assert_eq!((f.label(), f.description()), (Some("Keep"), Some("Alt+K")));
    let words: Vec<_> = all(&n, Role::Button).iter().map(|b| (b.label().unwrap().to_string(), b.keyboard_shortcut().unwrap().to_string(), b.supports_action(Action::Click))).collect();
    assert_eq!(words, [("Replace".into(), "Alt+R".into(), true), ("Keep".into(), "Alt+K".into(), true), ("Cancel".to_string(), "Escape".to_string(), true)]);
    assert!(all(&n, Role::Label).iter().any(|x| x.value().unwrap().contains("Replace it?")));
    let (q, work) = (all(&n, Role::AlertDialog), all(&n, Role::Dialog));
    assert!(work.is_empty() && q[0].label().unwrap().contains("Replace it?") && q[0].description().unwrap().contains("cannot be brought back"));
    a.list = vec![("/a".into(), "It is not there any more.".into()), ("/b".into(), String::new())];
    a.move_row(1);
    let (f, n) = look(&a);
    assert_eq!((f.role(), f.label()), (Role::ListItem, Some("/a: It is not there any more.")));
    assert_eq!(all(&n, Role::ListItem).len(), 2);
    let before = access::seen(&a, 0.0);
    a.move_row(1);
    assert!(before != access::seen(&a, 0.0) && access::seen(&a, 0.0) == access::seen(&a, 0.0));
    (a.page, a.focus, a.row) = (Page::End, Button::Stop, None);
    let read = |a: &App, look: &mut dyn FnMut(&App) -> (Node, std::collections::HashMap<NodeId, Node>)| all(&look(a).1, Role::AlertDialog)[0].description().unwrap().to_string();
    assert!(read(&a, &mut look).ends_with("/a: It is not there any more. /b"));                 // which ones failed, and why
    a.list = (0..5).map(|i| (format!("/{i}"), String::new())).collect();
    assert!(read(&a, &mut look).ends_with("/0 /1 /2 And 2 more. The arrow keys go through the list."));
}

fn undoable(d: &Dir, moving: bool, name: &str) -> App {
    let mut a = app(moving);
    a.undo_file = Some(d.join("state/undo"));
    a.begin(&[d.join(name)], &d.join("out"));
    a
}

fn undo(d: &Dir) -> App {
    let mut a = app(false);
    a.undo_file = Some(d.join("state/undo"));
    a.undo();
    wait(&mut a, |a| a.page == Page::End);
    a
}

/// Everything below a folder, with contents, permissions and times.
fn picture_of(p: &Path) -> Vec<String> {
    use std::os::unix::fs::MetadataExt;
    let mut all = vec![];
    let mut todo = vec![p.to_path_buf()];
    while let Some(q) = todo.pop() {
        for e in fs::read_dir(&q).unwrap().flatten() {
            let m = e.metadata().unwrap();
            if m.is_dir() { todo.push(e.path()); }
            all.push(format!("{:?} {:o} {}.{} {:?}", e.path().strip_prefix(p).unwrap(), m.mode(), m.mtime(), m.mtime_nsec(), fs::read(e.path()).ok()));
        }
    }
    all.sort();
    all
}

#[test]
fn answers_file_by_file() {
    for (answers, now) in [
        (vec![Button::Replace, Button::Keep, Button::Replace], ["new1", "old", "new3"]), (vec![Button::Keep, Button::ReplaceAll], ["old", "new2", "new3"]),
        (vec![Button::Replace, Button::KeepAll], ["new1", "old", "old"]), (vec![Button::KeepAll], ["old"; 3]), (vec![Button::ReplaceAll], ["new1", "new2", "new3"]),
    ] {
        for moving in [false, true] {
            let d = dir();
            old(&d);
            for n in ["f2", "f3"] { fs::write(d.join("out/src").join(n), "old").unwrap(); }
            let mut a = undoable(&d, moving, "src");
            wait(&mut a, |a| a.page == Page::Ask);
            assert!(a.title.contains("“f1”") && a.detail.starts_with("File 1 of 3. The new one is ") && a.list.len() == 3, "{} {}", a.title, a.detail);
            for (i, b) in answers.iter().enumerate() {
                assert!(a.focus == Button::Keep && a.page == Page::Ask && a.list.len() == 3 - i && !d.join("out/src/f7").exists());
                a.press(*b);
            }
            wait(&mut a, |a| a.page == Page::End);
            assert_eq!([1, 2, 3].map(|i| read(d.join(format!("out/src/f{i}")))), now);
            for i in 1..4 { assert_eq!(d.join(format!("src/f{i}")).exists(), !moving || now[i - 1] == "old"); }
            assert_eq!(read(d.join("out/src/f7")), "new7");
        }
    }
}

#[test]
fn what_cannot_be_replaced_is_not_asked() {
    let d = dir();
    fs::create_dir_all(d.join("out/src/f1")).unwrap();
    let mut a = undoable(&d, false, "src");
    wait(&mut a, |a| a.page == Page::End);
    assert!(a.list.len() == 1 && a.list[0].0.ends_with("f1") && d.join("out/src/f2").exists(), "{:?}", a.list);
}

#[test]
fn undo_a_copy() {
    let d = dir();
    fs::create_dir_all(d.join("src/deep/er")).unwrap();
    fs::write(d.join("src/deep/er/x\n"), "x").unwrap();
    std::os::unix::fs::symlink("nowhere", d.join("src/link")).unwrap();
    old(&d);
    fs::write(d.join("out/src/mine"), "mine").unwrap();
    let before = picture_of(&d.join("src"));
    let mut a = undoable(&d, false, "src");
    wait(&mut a, |a| a.page == Page::Ask);
    a.press(Button::Keep);
    wait(&mut a, |a| a.page == Page::End);
    assert!(a.buttons() == [Button::Undo, Button::Stop] && a.focus == Button::Stop && d.join("out/src/deep/er/x\n").exists());
    a.press(Button::Undo);
    wait(&mut a, |a| a.page == Page::End);
    assert_eq!(a.detail, "Undone. 21 copied files were removed again.");
    let mut left: Vec<_> = fs::read_dir(d.join("out/src")).unwrap().map(|e| e.unwrap().file_name().into_string().unwrap()).collect();
    left.sort();
    assert_eq!(left, ["f1", "mine"]);                                   // what was there before
    assert_eq!((read(d.join("out/src/f1")).as_str(), picture_of(&d.join("src")) == before), ("old", true));
    assert!(undo(&d).title.contains("nothing to undo"));                // only once
    assert_eq!(fs::read_dir(d.join("state")).unwrap().count(), 0);
}

#[test]
fn undo_never_removes_the_only_or_a_changed_copy() {
    let d = dir();
    let mut a = undoable(&d, false, "src");
    wait(&mut a, |a| a.closed);
    fs::write(d.join("out/src/f1"), "edit").unwrap();                   // same size
    fs::remove_file(d.join("src/f2")).unwrap();
    fs::remove_file(d.join("out/src/f3")).unwrap();
    fs::write(d.join("out/src/added"), "").unwrap();
    let a = undo(&d);
    assert!(a.title.starts_with("2 items could not be undone.") && a.list.len() == 2, "{} {:?}", a.title, a.list);
    assert!(a.list.iter().any(|l| l.0.ends_with("f1") && l.1.contains("changed since")) && a.list.iter().any(|l| l.0.ends_with("f2") && l.1.contains("only one")));
    assert!(read(d.join("out/src/f1")) == "edit" && read(d.join("out/src/f2")) == "new2" && d.join("out/src/added").exists() && !d.join("out/src/f4").exists());
}

#[test]
fn undo_a_move() {
    // In one step; merged into a folder that is there; and copied between disks.
    let other = Dir(PathBuf::from(format!("/dev/shm/fc-undo-{}", std::process::id())));
    fs::create_dir_all(&*other).unwrap();
    for (merge, away) in [(false, false), (true, false), (false, true), (true, true)] {
        use std::os::unix::fs::PermissionsExt;
        let d = dir();
        fs::create_dir_all(d.join("src/deep/er")).unwrap();
        fs::write(d.join("src/deep/er/x"), "x").unwrap();
        fs::set_permissions(d.join("src/deep"), fs::Permissions::from_mode(0o750)).unwrap();
        let out = if away { other.join(format!("{merge}")) } else { d.join("out") };
        fs::create_dir_all(if merge { out.join("src/deep") } else { out.clone() }).unwrap();
        if merge { fs::write(out.join("src/f1"), "old").unwrap(); }
        let before = picture_of(&d.join("src"));
        let mut a = app(true);
        a.undo_file = Some(d.join("state/undo"));
        a.begin(&[d.join("src")], &out);
        if merge { wait(&mut a, |a| a.page == Page::Ask); a.press(Button::Replace); }
        wait(&mut a, |a| a.closed);
        assert!(!d.join("src").exists() && read(out.join("src/deep/er/x")) == "x" && read(out.join("src/f1")) == "new1");
        let a = undo(&d);
        assert!(a.title.starts_with("Undone.") || a.detail.starts_with("Undone."), "{} {} {:?}", a.title, a.detail, a.list);
        assert_eq!(picture_of(&d.join("src")), before, "{merge} {away}");
        assert_eq!(a.detail.contains("cannot be brought back"), merge);
        assert_eq!(out.join("src").exists(), merge);
        if merge { assert!(picture_of(&out.join("src")).len() == 1 && out.join("src/deep").exists()); }
    }
}

#[test]
fn undo_that_cannot_go_on_can_be_tried_again() {
    let d = dir();
    let mut a = undoable(&d, true, "src");
    wait(&mut a, |a| a.closed);
    fs::rename(d.join("out"), d.join("unplugged")).unwrap();
    assert!(undo(&d).detail.contains("plug that in"));
    fs::rename(d.join("unplugged"), d.join("out")).unwrap();
    fs::create_dir(d.join("src")).unwrap();                             // something new has taken its place
    let a = undo(&d);
    assert!(a.title.contains("could not be undone") && d.join("out/src/f1").exists() && fs::read_dir(d.join("src")).unwrap().next().is_none(), "{}", a.title);
    fs::write(d.join("state/undo"), "future-copy-undo 1\0copy\0C/half").unwrap();
    assert!(undo(&d).title.contains("nothing to undo"));
}

#[test]
fn a_copy_that_does_nothing_keeps_the_last_undo() {
    let d = dir();
    let mut a = undoable(&d, false, "src");
    wait(&mut a, |a| a.closed);
    let mut a = undoable(&d, false, "src");
    wait(&mut a, |a| a.page == Page::Ask);
    a.press(Button::KeepAll);
    wait(&mut a, |a| a.page == Page::End);
    assert_eq!(a.buttons(), [Button::Stop]);
    assert!(undo(&d).detail.contains("20 copied files") && empty(&d));
}

#[test]
fn undo_after_cancel() {
    let d = dir();
    big(&d);
    let mut a = app(false);
    a.undo_file = Some(d.join("state/undo"));
    a.begin(&[d.join("src"), d.join("big")], &d.join("out"));
    wait(&mut a, |_| d.join("out/src/f9").exists() && fs::read_dir(d.join("out")).unwrap().count() == 2);
    a.cancel();
    wait(&mut a, |a| a.page == Page::End);
    a.press(Button::Undo);
    wait(&mut a, |a| a.closed);
    assert!(empty(&d));
}

#[test]
fn files_elsewhere_go_to_the_normal_copy() {
    let mut a = app(false);
    a.hand_over = |c, f| if c.urls == ["sftp://pc/x"] && f == Path::new("/tmp") { Ok(()) } else { Err("wrong".into()) };
    a.paste(clip(Ok(Some(super::logic::clipboard_files(b"sftp://pc/x\r\n", b"0")))), "/tmp".into(), |_, _| {});
    wait(&mut a, |a| a.closed);
    for (s, away) in [("sftp://pc/a", true), ("mtp:/Phone/x", true), ("smb://x", true), ("/home/a:/b", false), ("a:b", false), ("/", false), ("", false)] { assert_eq!(super::is_away(Path::new(s)), away, "{s}"); }
}
