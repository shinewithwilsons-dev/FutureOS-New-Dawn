// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! The Future Copy window: shows progress, asks before replacing anything, and lists what went wrong.
mod access;
mod app;
mod bar;
mod clip;
mod draw;
mod logic;
mod look;
#[cfg(test)]
mod tests;

use app::{App, Button};
use draw::{Canvas, Layout, Mouse, Type};
use std::ffi::{OsStr, OsString};
use std::num::NonZeroU32;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::rc::Rc;
use std::sync::atomic::Ordering::Relaxed;
use std::sync::Arc;
use std::time::Instant;
use winit::application::ApplicationHandler;
use winit::dpi::{LogicalSize, PhysicalPosition};
use winit::event::{ElementState, MouseButton, MouseScrollDelta, StartCause, WindowEvent};
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop, EventLoopProxy, OwnedDisplayHandle};
use winit::keyboard::{Key, ModifiersState, NamedKey};
use winit::platform::startup_notify::{EventLoopExtStartupNotify, WindowAttributesExtStartupNotify};
use winit::platform::wayland::WindowAttributesExtWayland;
use winit::window::{Window, WindowId};

const HELP: &str = "\
Future Copy, with a window

  future-copy-window copy FILE...          asks for a folder, then copies
  future-copy-window move FILE...          asks for a folder, then moves
  future-copy-window paste FOLDER          copies or moves what is on the clipboard
  future-copy-window undo                  takes back the last copy or move made with Future Copy
  add --to FOLDER after copy or move to go there without asking

Files that are not on this computer (network, phone) are given to the desktop's normal copy.";

/// What reaches the window from other threads.
enum Told { Look, Access(accesskit_winit::Event) }
impl From<accesskit_winit::Event> for Told { fn from(e: accesskit_winit::Event) -> Self { Told::Access(e) } }

type Surface = softbuffer::Surface<OwnedDisplayHandle, Rc<Window>>;

struct Gui {
    app: App,
    type_: Type,
    look: look::Look,
    shown: Option<(Rc<Window>, Surface)>,
    layout: Layout,
    mouse: Mouse,
    at: (f32, f32),
    scroll: f32,
    pulling: Option<f32>,
    keys: ModifiersState,
    asked: f32,                             // the height last asked for
    begun: Instant,
    drawn: bool,
    proxy: EventLoopProxy<Told>,
    reader: Option<accesskit_winit::Adapter>,
    seen: access::Seen,
    bar: bar::Bar,
}

impl Gui {
    /// Lets the app go on, then shows what changed.
    fn step(&mut self, el: &ActiveEventLoop) {
        if crate::CANCEL.swap(false, Relaxed) { self.app.close(); }
        let title = self.app.window_title.clone();
        let next = self.app.tick(Instant::now());
        self.bar.show(self.app.bar);
        if self.app.closed { return el.exit(); }
        el.set_control_flow(next.map_or(ControlFlow::Wait, ControlFlow::WaitUntil));
        if let Some((w, _)) = &self.shown {
            if title != self.app.window_title { w.set_title(&self.app.window_title); }
            w.request_redraw();
        }
    }

    fn redraw(&mut self) {
        let Some((window, surface)) = &mut self.shown else { return };
        let (size, scale) = (window.inner_size(), window.scale_factor() as f32);
        let (Some(w), Some(h)) = (NonZeroU32::new(size.width), NonZeroU32::new(size.height)) else { return };
        self.layout = draw::arrange(&self.app, &mut self.type_, size.width as f32 / scale, size.height as f32 / scale, scale);
        if self.asked != self.layout.height {
            self.asked = self.layout.height;
            let width = size.width as f64 / scale as f64;
            window.set_min_inner_size(Some(LogicalSize::new(draw::WIDTH as f64, self.asked as f64)));
            let _ = window.request_inner_size(LogicalSize::new(width, self.asked as f64));
            window.request_redraw();
        }
        self.scroll = self.scroll.clamp(0.0, self.layout.max_scroll());
        if surface.resize(w, h).is_err() { return; }
        let Ok(mut px) = surface.buffer_mut() else { return };
        let mut c = Canvas { px: &mut px, w: size.width as usize, h: size.height as usize, scale };
        draw::paint(&self.app, &self.layout, &mut self.type_, &mut c, &self.look, &self.mouse, self.scroll, self.begun.elapsed().as_secs_f32());
        window.pre_present_notify();
        let _ = px.present();
        self.tell();
        if !std::mem::replace(&mut self.drawn, true) && std::env::var_os("FUTURE_COPY_TIMING").is_some() {
            eprintln!("first picture after {} ms", self.begun.elapsed().as_millis());
        }
    }

    /// Tells a screen reader, if there is one, what has changed.
    fn tell(&mut self) {
        let (Some(r), Some((w, _))) = (&mut self.reader, &self.shown) else { return };
        let now = access::seen(&self.app, self.scroll);
        if now == self.seen { return; }
        let scale = w.scale_factor() as f32;
        r.update_if_active(|| access::tree(&self.app, &self.layout, self.scroll, scale));
        self.seen = now;
    }

    fn heard(&mut self, e: accesskit_winit::WindowEvent) {
        use accesskit_winit::WindowEvent::*;
        match e {
            InitialTreeRequested => {
                self.app.linger = std::time::Duration::from_secs(4);        // time to say how it went
                self.seen = access::Seen::default();
            }
            AccessibilityDeactivated => {}
            ActionRequested(a) => match (a.action, access::thing(&self.app, a.target_node)) {
                (accesskit::Action::Click, Some(access::Thing::Button(b))) => self.app.press(b),
                (accesskit::Action::Focus, Some(access::Thing::Button(b))) if self.app.buttons().contains(&b) => (self.app.focus, self.app.row) = (b, None),
                (accesskit::Action::Focus, Some(access::Thing::Row(i))) if i < self.app.list.len() => { self.app.row = Some(i); self.scroll = self.layout.reveal(i, self.scroll); }
                _ => {}
            },
        }
    }

    fn key(&mut self, key: Key) {
        let row = self.app.row;
        match key {
            Key::Character(c) if self.keys.alt_key() => match (c.to_lowercase().as_str(), self.keys.shift_key()) {
                ("r", false) => self.app.press(Button::Replace), ("k", false) => self.app.press(Button::Keep),
                ("r", true) => self.app.press(Button::ReplaceAll), ("k", true) => self.app.press(Button::KeepAll), _ => {}
            },
            Key::Character(c) if self.keys.control_key() && c.eq_ignore_ascii_case("z") => self.app.press(Button::Undo),
            Key::Named(NamedKey::Escape) => self.app.cancel(),
            Key::Named(NamedKey::Enter | NamedKey::Space) if row.is_none() => self.app.press(self.app.focus),
            Key::Named(NamedKey::Tab) => self.app.move_focus(if self.keys.shift_key() { -1 } else { 1 }),
            Key::Named(NamedKey::ArrowLeft) => self.app.move_focus(-1),
            Key::Named(NamedKey::ArrowRight) => self.app.move_focus(1),
            Key::Named(NamedKey::ArrowUp) => self.app.move_row(-1),
            Key::Named(NamedKey::ArrowDown) => self.app.move_row(1),
            Key::Named(NamedKey::PageUp) => self.app.move_row(-5),
            Key::Named(NamedKey::PageDown) => self.app.move_row(5),
            Key::Named(NamedKey::Home) => self.app.move_row(isize::MIN),
            Key::Named(NamedKey::End) => self.app.move_row(isize::MAX),
            _ => {}
        }
        if let Some(r) = self.app.row.filter(|_| row != self.app.row) { self.scroll = self.layout.reveal(r, self.scroll); }
    }
}

impl ApplicationHandler<Told> for Gui {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        if self.shown.is_some() { return; }
        self.app.tick(Instant::now());
        let height = draw::arrange(&self.app, &mut self.type_, draw::WIDTH, 0.0, 1.0).height;
        self.asked = height;
        let size = LogicalSize::new(draw::WIDTH as f64, height as f64);
        let mut a = Window::default_attributes().with_title(&self.app.window_title).with_inner_size(size).with_min_inner_size(size)
            .with_name("future-copy", "future-copy").with_visible(false);
        if let Some(t) = el.read_token_from_env() { a = a.with_activation_token(t); }
        let made = el.create_window(a).map_err(|e| e.to_string()).and_then(|w| {
            self.reader = Some(accesskit_winit::Adapter::with_event_loop_proxy(el, &w, self.proxy.clone()));     // before it is visible
            w.set_visible(true);
            let w = Rc::new(w);
            let s = softbuffer::Context::new(el.owned_display_handle()).and_then(|c| Surface::new(&c, w.clone())).map_err(|e| e.to_string())?;
            Ok((w, s))
        });
        match made {
            Ok(m) => { m.0.request_redraw(); self.shown = Some(m); }
            Err(e) => { eprintln!("future-copy-window: {e}"); el.exit(); }
        }
    }

    fn new_events(&mut self, el: &ActiveEventLoop, why: StartCause) {
        if matches!(why, StartCause::ResumeTimeReached { .. }) { self.step(el); }
    }

    fn user_event(&mut self, el: &ActiveEventLoop, t: Told) {
        if let Told::Access(e) = t { self.heard(e.window_event); }
        self.step(el);
    }

    fn window_event(&mut self, el: &ActiveEventLoop, _: WindowId, e: WindowEvent) {
        let unit = |p: PhysicalPosition<f64>, s: &Option<(Rc<Window>, Surface)>| {
            let k = s.as_ref().map_or(1.0, |s| s.0.scale_factor());
            ((p.x / k) as f32, (p.y / k) as f32)
        };
        if let (Some(r), Some((w, _))) = (&mut self.reader, &self.shown) { r.process_event(w, &e); }
        match e {
            WindowEvent::RedrawRequested => return self.redraw(),
            WindowEvent::CloseRequested => self.app.close(),
            WindowEvent::Resized(_) | WindowEvent::ScaleFactorChanged { .. } => {}
            WindowEvent::ModifiersChanged(m) => { self.keys = m.state(); return; }
            WindowEvent::KeyboardInput { event, is_synthetic: false, .. } if event.state == ElementState::Pressed => {
                // Holding a key down must not answer the next question as well.
                if event.repeat && matches!(event.logical_key, Key::Named(NamedKey::Enter | NamedKey::Space | NamedKey::Escape)) { return; }
                self.key(event.logical_key);
            }
            WindowEvent::CursorMoved { position, .. } => {
                let to = unit(position, &self.shown);
                if let Some(y) = self.pulling { self.scroll += self.layout.pull(to.1 - y); self.pulling = Some(to.1); }
                self.at = to;
                let over = self.layout.button_at(to);
                if over == self.mouse.over && self.pulling.is_none() { return; }
                self.mouse.over = over;
            }
            WindowEvent::CursorLeft { .. } => self.mouse.over = None,
            WindowEvent::MouseWheel { delta, .. } => self.scroll -= match delta {
                MouseScrollDelta::LineDelta(_, y) => y * 60.0,
                MouseScrollDelta::PixelDelta(p) => unit(p, &self.shown).1,
            },
            WindowEvent::MouseInput { state, button: MouseButton::Left, .. } => {
                let over = self.layout.button_at(self.at);
                if state == ElementState::Pressed {
                    self.mouse.down = over;
                    if self.layout.thumb(self.scroll).is_some_and(|t| draw::Rect { x: t.x - 4.0, w: t.w + 8.0, ..t }.has(self.at)) { self.pulling = Some(self.at.1); }
                } else {
                    self.pulling = None;
                    if let (Some(a), Some(b)) = (self.mouse.down.take(), over) { if a == b { self.app.press(b); } }
                }
            }
            _ => return,
        }
        self.step(el);
    }
}

/// The address of something that is not a file on this computer, such as sftp://… or mtp:/…
fn is_away(s: &Path) -> bool {
    let b = s.as_os_str().as_bytes();
    let n = b.iter().position(|c| !(c.is_ascii_alphanumeric() || b"+-.".contains(c))).unwrap_or(0);
    n > 1 && b[n..].starts_with(b":/") && !s.exists()
}

/// The full address of a file or folder. The desktop's tool takes a bare name for a web address.
fn full(p: &Path) -> String {
    if is_away(p) { p.to_string_lossy().into() } else { logic::address(&std::path::absolute(p).unwrap_or(p.into())) }
}

/// Lets the desktop's own copy do it, with its own progress and questions.
fn hand_over(c: &logic::Clip, folder: &Path) -> Result<(), String> {
    Command::new("kioclient").arg(if c.cut { "move" } else { "copy" }).args(&c.urls).arg(full(folder)).stdin(Stdio::null()).spawn().map(|_| ()).map_err(|e| format!("kioclient: {e}"))
}

/// Asks for a folder with the desktop's own chooser, which also shows USB sticks and favourites.
fn choose_folder(tool: &Path, last: &Path, moving: bool, n: u64) -> std::io::Result<Option<PathBuf>> {
    let start = std::fs::read(last).ok().filter(|v| !v.is_empty()).map(OsString::from_vec).or_else(|| std::env::var_os("HOME")).unwrap_or("/".into());
    let title = format!("{} {} to…", if moving { "Move" } else { "Copy" }, logic::count(n, "item"));
    let o = Command::new(tool).args(["--icon", "future-copy", "--title", &title, "--getexistingdirectory"]).arg(start).stderr(Stdio::null()).output()?;
    let name = o.stdout.strip_suffix(b"\n").unwrap_or(&o.stdout);
    if !o.status.success() || name.is_empty() { return Ok(None); }
    if let Some(d) = last.parent() { let _ = std::fs::create_dir_all(d); }
    let _ = std::fs::write(last, name);
    Ok(Some(OsStr::from_bytes(name).into()))
}

pub fn main(args: Vec<OsString>) -> i32 {
    let begun = Instant::now();
    let word = |i: usize| args.get(i).and_then(|a| a.to_str()).unwrap_or("");
    let (what, to) = (word(0), word(1) == "--to");
    let files: Vec<PathBuf> = args.iter().skip(if to { 3 } else { 1 }).map(PathBuf::from).collect();
    let undo = what == "undo";               // the file manager adds the folder that was clicked on
    if !undo && (!matches!(what, "copy" | "move" | "paste") || files.is_empty() || (what == "paste" && (to || files.len() != 1))) {
        eprintln!("{HELP}");
        return 2;
    }
    let moving = what == "move";
    let folder = match what {
        "undo" => PathBuf::new(),
        "paste" => files[0].clone(),
        _ if to => PathBuf::from(&args[2]),
        _ => match choose_folder(Path::new("kdialog"), &look::config_dir().join("future-os/future-copy-folder"), moving, files.len() as u64) {
            Ok(Some(f)) => f,
            Ok(None) => return 0,
            Err(e) => { eprintln!("future-copy-window: kdialog: {e}"); return 1; }
        },
    };
    if what != "paste" && (is_away(&folder) || files.iter().any(|f| is_away(f))) {
        let c = logic::Clip { cut: moving, urls: files.iter().map(|f| full(f)).collect(), ..Default::default() };
        return match hand_over(&c, &folder) { Ok(()) => 0, Err(e) => { eprintln!("future-copy-window: {e}"); 1 } };
    }
    let el = match EventLoop::<Told>::with_user_event().build() { Ok(l) => l, Err(e) => { eprintln!("future-copy-window: {e}"); return 1; } };
    let proxy = el.create_proxy();
    crate::sys::on_signals(move || { crate::CANCEL.store(true, Relaxed); let _ = proxy.send_event(Told::Look); });
    let proxy = std::sync::Mutex::new(el.create_proxy());
    let mut app = App::new(moving, Arc::new(move || { let _ = proxy.lock().unwrap().send_event(Told::Look); }));
    (app.undo_file, app.hand_over) = (look::state_dir().map(|d| d.join("future-os/future-copy-undo")), hand_over);
    // The work starts now; the window catches up.
    if undo {
        app.undo();
    } else if what == "paste" {
        let away = is_away(&folder);
        let (tell, clip) = std::sync::mpsc::channel();
        let proxy = el.create_proxy();
        std::thread::spawn(move || { let _ = tell.send(clip::read().map(|c| c.map(|mut c| { c.elsewhere += (away && !c.urls.is_empty()) as usize; c }))); let _ = proxy.send_event(Told::Look); });
        app.paste(clip, folder, clip::moved);
    } else {
        app.begin(&files, &folder);
    }
    let mut gui = Gui {
        app, type_: Type::new(), look: look::load(&look::config_dir()), shown: None, layout: Layout::default(), mouse: Mouse { over: None, down: None },
        at: (-1.0, -1.0), scroll: 0.0, pulling: None, keys: ModifiersState::empty(), asked: 0.0, begun, drawn: false, proxy: el.create_proxy(), reader: None, seen: access::Seen::default(), bar: bar::Bar::default(),
    };
    let result = el.run_app(&mut gui);
    gui.app.abandon();                      // also when the desktop itself went away
    if let Err(e) = result { eprintln!("future-copy-window: {e}"); return 1; }
    0
}
