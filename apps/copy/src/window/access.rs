// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! What a screen reader finds in the window: the same words, the bar as a number, the list and the buttons.
use super::app::{App, Button, Page};
use super::draw::{Layout, Rect};
use accesskit::{Action, Node, NodeId, Role, TreeId, TreeInfo, TreeUpdate};

const ROOT: NodeId = NodeId(1);
const PAGE: u64 = 2;
const TITLE: u64 = 3;
const BAR: u64 = 4;
const DETAIL: u64 = 5;
const LIST: u64 = 6;
const BUTTONS: u64 = 10;
const ROWS: u64 = 100;
const ALOUD: usize = 3;                     // problems read out without being asked for
const ROOM: u64 = 1 << 20;                  // more than a page ever has

/// Every new page and every new question is a new dialog with new contents. Screen readers read a
/// dialog's words when the keyboard comes into it, but would say nothing about words that changed.
fn page(app: &App) -> u64 {
    use std::hash::{DefaultHasher, Hash, Hasher};
    let mut h = DefaultHasher::new();
    (app.page as u8, &app.title, says(app)).hash(&mut h);
    ((h.finish() >> 24) + 1) * ROOM
}

/// What a page has to say besides its title. While working the words change all the time; the bar tells enough then.
fn says(app: &App) -> &str { if app.page == Page::Work { "" } else { &app.detail } }

/// One line of the list in one piece: what, and why.
fn line(row: &(String, String)) -> String {
    match row { (a, b) if a.is_empty() => b.clone(), (a, b) if b.is_empty() => a.clone(), (a, b) => format!("{a}: {b}") }
}

/// Read out when the page appears. At the end that includes the first few problems, as nothing else would mention them.
fn aloud(app: &App) -> String {
    let mut all: Vec<String> = [says(app)].into_iter().filter(|s| !s.is_empty()).map(Into::into).collect();
    if app.page == Page::End {
        all.extend(app.list.iter().take(ALOUD).map(line));
        if app.list.len() > ALOUD { all.push(format!("And {} more. The arrow keys go through the list.", app.list.len() - ALOUD)); }
    }
    all.join(" ")
}

fn id(b: Button) -> u64 { BUTTONS + b as u64 }

pub enum Thing { Button(Button), Row(usize) }

pub fn thing(app: &App, n: NodeId) -> Option<Thing> {
    let n = n.0.checked_sub(page(app)).filter(|n| *n < ROOM)?;      // not meant for a page that has gone
    [Button::ReplaceAll, Button::KeepAll, Button::Replace, Button::Keep, Button::Undo, Button::Stop].into_iter().find(|b| id(*b) == n).map(Thing::Button)
        .or_else(|| n.checked_sub(ROWS).map(|i| Thing::Row(i as usize)))
}

/// Everything that is worth telling a screen reader about. While it stays the same, nothing is sent.
#[derive(PartialEq, Clone, Default)]
pub struct Seen { page: Option<Page>, title: String, note: String, percent: Option<u32>, focus: u64, rows: usize, on: bool, top: u32 }

pub fn seen(app: &App, scroll: f32) -> Seen {
    Seen {
        page: Some(app.page), title: app.title.clone(), note: says(app).into(),
        percent: percent(app), focus: focus(app).0, rows: app.list.len(), on: app.stop_enabled, top: scroll as u32,
    }
}

fn percent(app: &App) -> Option<u32> { app.bar.map(|b| (b * 100.0) as u32) }

fn focus(app: &App) -> NodeId { NodeId(page(app) + app.row.map_or(id(app.focus), |r| ROWS + r as u64)) }

pub fn tree(app: &App, l: &Layout, scroll: f32, scale: f32) -> TreeUpdate {
    let place = |n: &mut Node, r: Rect| n.set_bounds(accesskit::Rect {
        x0: (r.x * scale) as f64, y0: (r.y * scale) as f64, x1: ((r.x + r.w) * scale) as f64, y1: ((r.y + r.h) * scale) as f64 });
    let base = page(app);
    let nr = |n: u64| NodeId(base + n);
    let mut nodes = Vec::new();
    let mut inside = Vec::new();
    let mut add = |i: NodeId, n: Node| { nodes.push((i, n)); };

    let mut title = Node::new(Role::Label);
    title.set_value(app.title.as_str());
    place(&mut title, l.title_at());
    add(nr(TITLE), title);
    inside.push(nr(TITLE));
    if app.shows_bar() {
        let mut bar = Node::new(Role::ProgressIndicator);
        bar.set_label("Progress");
        bar.set_min_numeric_value(0.0);
        bar.set_max_numeric_value(100.0);
        if let Some(p) = percent(app) { bar.set_numeric_value(p as f64); }
        place(&mut bar, l.bar_at());
        add(nr(BAR), bar);
        inside.push(nr(BAR));
    }
    if !app.detail.is_empty() {
        let mut n = Node::new(Role::Label);
        n.set_value(app.detail.as_str());
        place(&mut n, l.detail_at());
        add(nr(DETAIL), n);
        inside.push(nr(DETAIL));
    }
    if let Some(r) = l.list {
        let mut list = Node::new(Role::List);
        list.set_label(if app.page == Page::Ask { "Files already there" } else { "Problems" });
        list.set_size_of_set(app.list.len());
        place(&mut list, r);
        for (i, row) in app.list.iter().enumerate() {
            let mut n = Node::new(Role::ListItem);
            n.set_label(line(row));
            n.set_position_in_set(i + 1);
            n.add_action(Action::Focus);
            place(&mut n, l.row_at(i, scroll));
            add(nr(ROWS + i as u64), n);
            list.push_child(nr(ROWS + i as u64));
        }
        add(nr(LIST), list);
        inside.push(nr(LIST));
    }
    for (b, r) in l.buttons.iter().rev() {
        let mut n = Node::new(Role::Button);
        n.set_label(app.label(*b));
        // On Linux only the description reaches the screen reader, so the shortcut is in both places.
        n.set_keyboard_shortcut(shortcut(*b));
        n.set_description(shortcut(*b));
        n.add_action(Action::Click);
        n.add_action(Action::Focus);
        if *b == Button::Stop && !app.stop_enabled { n.set_disabled(); }
        place(&mut n, *r);
        add(nr(id(*b)), n);
        inside.push(nr(id(*b)));
    }
    let mut dialog = Node::new(if app.page == Page::Work { Role::Dialog } else { Role::AlertDialog });
    dialog.set_label(app.title.as_str());
    let words = aloud(app);
    if !words.is_empty() { dialog.set_description(words); }
    dialog.set_children(inside);
    add(nr(PAGE), dialog);
    let mut root = Node::new(Role::Window);
    root.set_label(app.window_title.as_str());
    root.set_children(vec![nr(PAGE)]);
    add(ROOT, root);
    let mut info = TreeInfo::new(ROOT);
    info.toolkit_name = Some("Future Copy".into());
    TreeUpdate { nodes, tree: Some(info), tree_id: TreeId::ROOT, focus: focus(app) }
}

pub fn shortcut(b: Button) -> &'static str {
    match b { Button::Replace => "Alt+R", Button::Keep => "Alt+K", Button::ReplaceAll => "Alt+Shift+R", Button::KeepAll => "Alt+Shift+K", Button::Undo => "Ctrl+Z", Button::Stop => "Escape" }
}
