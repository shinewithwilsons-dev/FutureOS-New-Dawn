// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Shapes, text and the layout of the window, drawn into plain pixels.
use super::app::{App, Button, Page};
use super::look::{Look, Rgb};
use cosmic_text::{fontdb, Attrs, Buffer, Family, FontSystem, Metrics, Shaping, SwashCache, SwashContent, Weight, Wrap};
use std::collections::{HashMap, HashSet};
use std::process::{Command, Stdio};

pub const WIDTH: f32 = 600.0;
const SIDE: f32 = 22.0;
const TOP: f32 = 18.0;
const GAP: f32 = 12.0;
const BUTTON: f32 = 34.0;
const TEXT: f32 = 13.4;
const LIST: f32 = 190.0;                    // the least height for the list
const FONTS: &str = "/usr/share/fonts/opentype/inter";

#[derive(Clone, Copy, Default, Debug, PartialEq)]
pub struct Rect { pub x: f32, pub y: f32, pub w: f32, pub h: f32 }

impl Rect {
    pub fn has(&self, (x, y): (f32, f32)) -> bool { x >= self.x && y >= self.y && x < self.x + self.w && y < self.y + self.h }
    fn inset(self, d: f32) -> Rect { Rect { x: self.x + d, y: self.y + d, w: self.w - 2.0 * d, h: self.h - 2.0 * d } }
}

fn mix(over: Rgb, under: Rgb, a: f32) -> Rgb {
    let a = (a.clamp(0.0, 1.0) * 256.0) as u32;
    let part = |s: u32| ((over >> s & 255) * a + (under >> s & 255) * (256 - a)) >> 8 << s;
    part(16) | part(8) | part(0)
}

/// The pixels being drawn. Shapes are given in units that do not depend on the screen's scale.
pub struct Canvas<'a> { pub px: &'a mut [u32], pub w: usize, pub h: usize, pub scale: f32 }

impl Canvas<'_> {
    fn dot(&mut self, x: i32, y: i32, c: Rgb, a: f32) {
        if x >= 0 && y >= 0 && (x as usize) < self.w && (y as usize) < self.h {
            let p = &mut self.px[y as usize * self.w + x as usize];
            *p = if a >= 1.0 { c } else { mix(c, *p, a) };
        }
    }

    /// A filled rectangle with round corners and smooth edges.
    fn fill(&mut self, r: Rect, radius: f32, c: Rgb) {
        let s = self.scale;
        let (x, y, w, h) = (r.x * s, r.y * s, r.w * s, r.h * s);
        if w <= 0.0 || h <= 0.0 { return; }
        let rad = (radius * s).min(w / 2.0).min(h / 2.0);
        let (cx, cy) = (x + w / 2.0, y + h / 2.0);
        for py in (y.floor().max(0.0) as i32)..((y + h).ceil() as i32).min(self.h as i32) {
            for px in (x.floor().max(0.0) as i32)..((x + w).ceil() as i32).min(self.w as i32) {
                let dx = (px as f32 + 0.5 - cx).abs() - (w / 2.0 - rad);
                let dy = (py as f32 + 0.5 - cy).abs() - (h / 2.0 - rad);
                let d = dx.max(0.0).hypot(dy.max(0.0)) + dx.max(dy).min(0.0) - rad;
                if d < 0.5 { self.dot(px, py, c, 0.5 - d); }
            }
        }
    }

    fn frame(&mut self, r: Rect, radius: f32, width: f32, line: Rgb, inside: Rgb) {
        self.fill(r, radius, line);
        self.fill(r.inset(width), radius - width, inside);
    }
}

/// Text with only the fonts it needs. Looking through every installed font would take over a second.
pub struct Type { fonts: FontSystem, cache: SwashCache, looked: HashSet<char>, last: HashMap<(String, u32, bool, u32), Buffer> }

fn ask_fontconfig(pattern: &str) -> Option<String> {
    let o = Command::new("fc-match").args(["-f", "%{file}", pattern]).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    String::from_utf8(o.stdout).ok().filter(|s| !s.is_empty())
}

impl Type {
    pub fn new() -> Self {
        let mut db = fontdb::Database::new();
        for (f, style) in [("Inter-Regular.otf", "regular"), ("Inter-Bold.otf", "bold")] {
            if db.load_font_file(format!("{FONTS}/{f}")).is_err() {
                if let Some(p) = ask_fontconfig(&format!("Inter,sans-serif:style={style}")) { let _ = db.load_font_file(p); }
            }
        }
        Type { fonts: FontSystem::new_with_locale_and_db("en".into(), db), cache: SwashCache::new(), looked: HashSet::new(), last: HashMap::new() }
    }

    fn shape(&mut self, text: &str, size: f32, bold: bool, width: f32) -> Buffer {
        let mut b = Buffer::new(&mut self.fonts, Metrics::new(size, (size * 1.4).round()));
        b.set_wrap(&mut self.fonts, Wrap::WordOrGlyph);
        b.set_size(&mut self.fonts, Some(width), None);
        let a = Attrs::new().family(Family::Name("Inter")).weight(if bold { Weight::BOLD } else { Weight::NORMAL });
        b.set_text(&mut self.fonts, text, &a, Shaping::Advanced, None);
        b.shape_until_scroll(&mut self.fonts, false);
        b
    }

    /// Text set to a width in real pixels. Letters that Inter does not have bring in one more font.
    fn set(&mut self, text: &str, size: f32, bold: bool, width: f32) -> &Buffer {
        let key = (text.to_string(), size.to_bits(), bold, width.to_bits());
        if !self.last.contains_key(&key) {
            let mut b = self.shape(text, size, bold, width);
            for _ in 0..8 {
                let missing = b.layout_runs().flat_map(|r| r.glyphs.iter().filter(|g| g.glyph_id == 0).filter_map(|g| r.text[g.start..g.end].chars().next()).collect::<Vec<_>>())
                    .find(|c| !c.is_control() && !self.looked.contains(c));
                let Some(c) = missing else { break };
                self.looked.insert(c);
                if let Some(f) = ask_fontconfig(&format!("Inter:charset={:x}", c as u32)) {
                    let known = self.fonts.db().faces().any(|x| matches!(&x.source, fontdb::Source::File(p) | fontdb::Source::SharedFile(p, _) if p.as_os_str() == f.as_str()));
                    if !known && self.fonts.db_mut().load_font_file(&f).is_ok() { b = self.shape(text, size, bold, width); }
                }
            }
            if self.last.len() > 60 { self.last.clear(); }
            self.last.insert(key.clone(), b);
        }
        &self.last[&key]
    }

    fn size(&mut self, text: &str, size: f32, bold: bool, width: f32) -> (f32, f32) {
        self.set(text, size, bold, width).layout_runs().fold((0.0, 0.0), |(w, h), r| (r.line_w.max(w), h + r.line_height))
    }

    /// One line, with the middle taken out if it is too long: the end of a path says the most.
    fn one_line(&mut self, text: &str, size: f32, width: f32) -> String {
        if self.size(text, size, false, 1e6).0 <= width { return text.into(); }
        let all: Vec<char> = text.chars().collect();
        let cut = |keep: usize| -> String { let a = keep / 3; all[..a].iter().chain(&['…']).chain(&all[all.len() - (keep - a)..]).collect() };
        let (mut lo, mut hi) = (0, all.len() - 1);
        while lo < hi {
            let mid = (lo + hi).div_ceil(2);
            let b = self.shape(&cut(mid), size, false, 1e6);
            if b.layout_runs().next().map_or(0.0, |r| r.line_w) <= width { lo = mid } else { hi = mid - 1 }
        }
        cut(lo)
    }

    fn draw(&mut self, c: &mut Canvas, text: &str, size: f32, bold: bool, width: f32, at: (f32, f32), colour: Rgb, clip: Option<Rect>) {
        self.set(text, size, bold, width);
        let b = &self.last[&(text.to_string(), size.to_bits(), bold, width.to_bits())];
        let (top, bottom) = clip.map_or((0, i32::MAX), |r| ((r.y * c.scale) as i32, ((r.y + r.h) * c.scale) as i32));
        for run in b.layout_runs() {
            for g in run.glyphs {
                let g = g.physical((at.0, (at.1 + run.line_y).round()), 1.0);
                let Some(i) = self.cache.get_image(&mut self.fonts, g.cache_key) else { continue };
                let (w, x0, y0) = (i.placement.width as i32, g.x + i.placement.left, g.y - i.placement.top);
                for y in 0..i.placement.height as i32 {
                    if y0 + y < top || y0 + y >= bottom { continue; }
                    for x in 0..w {
                        let n = (y * w + x) as usize;
                        match i.content {
                            SwashContent::Mask => { let a = i.data[n]; if a > 0 { c.dot(x0 + x, y0 + y, colour, a as f32 / 255.0); } }
                            _ => { let p = &i.data[n * 4..n * 4 + 4]; if p[3] > 0 { c.dot(x0 + x, y0 + y, (p[0] as u32) << 16 | (p[1] as u32) << 8 | p[2] as u32, p[3] as f32 / 255.0); } }
                        }
                    }
                }
            }
        }
    }
}

/// Where everything is, so that the mouse finds it.
#[derive(Default, Clone, Debug)]
pub struct Layout {
    /// The height the window would like to have.
    pub height: f32,
    pub buttons: Vec<(Button, Rect)>,
    pub list: Option<Rect>,
    row: f32,
    all_rows: f32,
    title: f32,
    detail: f32,
    detail_h: f32,
    inner: f32,
}

impl Layout {
    pub fn title_at(&self) -> Rect { Rect { x: SIDE, y: TOP, w: self.inner, h: self.title } }
    pub fn bar_at(&self) -> Rect { Rect { x: SIDE, y: TOP + self.title + GAP, w: self.inner, h: 8.0 } }
    pub fn detail_at(&self) -> Rect { Rect { x: SIDE, y: self.detail, w: self.inner, h: self.detail_h } }
    pub fn row_at(&self, i: usize, scroll: f32) -> Rect { let l = self.list.unwrap_or_default(); Rect { x: l.x, y: l.y + 4.0 + i as f32 * self.row - scroll, w: l.w, h: self.row } }
    /// The scroll position that shows this line, moving no more than needed.
    pub fn reveal(&self, i: usize, scroll: f32) -> f32 {
        let (top, room) = (i as f32 * self.row, self.list.map_or(0.0, |l| l.h - 8.0));
        scroll.min(top).max(top + self.row - room)
    }
    pub fn button_at(&self, at: (f32, f32)) -> Option<Button> { self.buttons.iter().find(|b| b.1.has(at)).map(|b| b.0) }
    pub fn max_scroll(&self) -> f32 { self.list.map_or(0.0, |l| (self.all_rows - (l.h - 8.0)).max(0.0)) }
    pub fn thumb(&self, scroll: f32) -> Option<Rect> {
        let (l, max) = (self.list?, self.max_scroll());
        if max <= 0.0 { return None; }
        let (track, h) = (l.h - 8.0, ((l.h - 8.0) * (l.h - 8.0) / self.all_rows).max(28.0));
        Some(Rect { x: l.x + l.w - 11.0, y: l.y + 4.0 + (track - h) * (scroll / max).clamp(0.0, 1.0), w: 7.0, h })
    }
    /// How far the list moves when its scroll bar is pulled by this much.
    pub fn pull(&self, by: f32) -> f32 { self.thumb(0.0).map_or(0.0, |t| by * self.max_scroll() / (self.list.unwrap().h - 8.0 - t.h).max(1.0)) }
}

pub struct Mouse { pub over: Option<Button>, pub down: Option<Button> }

/// Works out the layout for a window of this size (in units, not pixels).
pub fn arrange(app: &App, t: &mut Type, w: f32, h: f32, scale: f32) -> Layout {
    let inner = (w - 2.0 * SIDE).max(50.0);
    let mut l = Layout { inner, title: t.size(&app.title, TEXT * 1.25 * scale, true, inner * scale).1 / scale, ..Layout::default() };
    let mut y = TOP + l.title + GAP;
    if app.shows_bar() { y += 8.0 + GAP; }
    if !app.detail.is_empty() {
        l.detail = y;
        l.detail_h = t.size(&app.detail, TEXT * scale, false, inner * scale).1 / scale;
        y += l.detail_h + GAP;
    }
    if !app.list.is_empty() {
        l.row = if app.page == Page::Ask { 21.0 } else { 45.0 };
        l.all_rows = l.row * app.list.len() as f32;
        l.list = Some(Rect { x: SIDE, y, w: inner, h: (h - y - GAP - BUTTON - TOP).max(LIST) });
        y += LIST + GAP;
    }
    l.height = (y + BUTTON + TOP).ceil();
    let (mut x, by) = (w - SIDE, h.max(l.height) - TOP - BUTTON);
    for b in app.buttons().iter().rev() {
        let bw = (t.size(app.label(*b), TEXT * scale, false, 1e6).0 / scale + 34.0).max(84.0);
        x -= bw;
        l.buttons.push((*b, Rect { x, y: by, w: bw, h: BUTTON }));
        x -= 8.0;
    }
    l
}

pub fn paint(app: &App, l: &Layout, t: &mut Type, c: &mut Canvas, k: &Look, mouse: &Mouse, scroll: f32, moment: f32) {
    let (s, w) = (c.scale, c.w as f32 / c.scale);
    let inner = (w - 2.0 * SIDE).max(50.0);
    c.px.fill(k.back);
    t.draw(c, &app.title, TEXT * 1.25 * s, true, inner * s, (SIDE * s, TOP * s), k.ink, None);
    if app.shows_bar() {
        let r = l.bar_at();
        c.fill(r, 4.0, k.line);
        let part = match app.bar {
            Some(f) => Rect { w: if f > 0.0 { (inner * f as f32).max(8.0) } else { 0.0 }, ..r },
            None => { let p = moment % 2.4 / 1.2; let p = if p > 1.0 { 2.0 - p } else { p }; Rect { x: r.x + inner * 0.7 * p * p * (3.0 - 2.0 * p), w: inner * 0.3, ..r } }
        };
        c.fill(part, 4.0, k.accent);
    }
    if l.detail > 0.0 { t.draw(c, &app.detail, TEXT * s, false, inner * s, (SIDE * s, l.detail * s), if app.page == Page::Ask { k.ink } else { k.muted }, None); }
    if let Some(r) = l.list {
        c.frame(r, 8.0, if app.row.is_some() { 2.0 } else { 1.0 }, if app.row.is_some() { k.accent } else { k.line }, k.surface);
        let clip = r.inset(4.0);
        let room = (r.w - 36.0) * s;
        for (i, (a, b)) in app.list.iter().enumerate().skip((scroll / l.row) as usize) {
            let y = clip.y + i as f32 * l.row - scroll;
            if y > clip.y + clip.h { break; }
            if app.row == Some(i) {
                let (a, b) = (y.max(clip.y), (y + l.row).min(clip.y + clip.h));
                c.fill(Rect { x: r.x + 5.0, y: a, w: r.w - 20.0, h: b - a }, 5.0, mix(k.accent, k.surface, 0.18));
            }
            let first = if a.is_empty() { b } else { a };
            let first = t.one_line(first, TEXT * s, room);
            t.draw(c, &first, TEXT * s, false, 1e6, ((r.x + 12.0) * s, (y + 1.0) * s), k.ink, Some(clip));
            if !a.is_empty() && !b.is_empty() {
                let b = t.one_line(b, TEXT * s, room);
                t.draw(c, &b, TEXT * s, false, 1e6, ((r.x + 12.0) * s, (y + 20.0) * s), k.muted, Some(clip));
            }
        }
        if let Some(thumb) = l.thumb(scroll) { c.fill(thumb, 3.5, k.faint); }
    }
    for (b, r) in &l.buttons {
        let on = *b != Button::Stop || app.stop_enabled;
        let (focus, over) = (on && app.focus == *b && app.row.is_none(), on && mouse.over == Some(*b));
        let inside = if on && mouse.down == Some(*b) && over { mix(k.accent, k.raised, 0.28) } else if over { mix(k.accent, k.raised, 0.12) } else { k.raised };
        c.frame(*r, 8.0, if focus { 2.0 } else { 1.0 }, if focus || over { k.accent } else { k.line }, inside);
        let (tw, th) = t.size(app.label(*b), TEXT * s, false, 1e6);
        t.draw(c, app.label(*b), TEXT * s, false, 1e6, ((r.x * s + (r.w * s - tw) / 2.0).round(), (r.y * s + (r.h * s - th) / 2.0).round()), if on { k.ink } else { k.faint }, None);
    }
}
