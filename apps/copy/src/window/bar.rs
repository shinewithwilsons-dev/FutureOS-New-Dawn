// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! How far the job is, on Future Copy's button on the bar at the bottom of the screen (com.canonical.Unity.LauncherEntry).
use std::collections::HashMap;
use std::sync::mpsc::{channel, Sender};
use zbus::zvariant::Value;

#[derive(Default)]
pub struct Bar { to: Option<Sender<Option<u32>>>, last: Option<u32> }

impl Bar {
    /// At most one message for each percent, from a thread of its own: copying never waits for the desktop.
    pub fn show(&mut self, part: Option<f64>) {
        let now = percent(part);
        if now == self.last { return; }
        self.last = now;
        let _ = self.to.get_or_insert_with(start).send(now);
    }
}

fn percent(part: Option<f64>) -> Option<u32> { part.map(|p| (p.clamp(0.0, 1.0) * 100.0) as u32) }

fn words(p: Option<u32>) -> (&'static str, HashMap<&'static str, Value<'static>>) {
    ("application://future-copy.desktop", HashMap::from([("progress", Value::from(p.unwrap_or(0) as f64 / 100.0)), ("progress-visible", Value::from(p.is_some()))]))
}

fn start() -> Sender<Option<u32>> {
    let (to, from) = channel();
    std::thread::spawn(move || {
        let Ok(bus) = zbus::blocking::Connection::session() else { return };
        while let Ok(mut p) = from.recv() {
            while let Ok(newer) = from.try_recv() { p = newer; }
            let _ = bus.emit_signal(None::<&str>, "/com/futureos/future_copy", "com.canonical.Unity.LauncherEntry", "Update", &words(p));
        }
    });
    to
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn numbers() {
        assert_eq!((percent(None), percent(Some(0.256)), percent(Some(1.4))), (None, Some(25), Some(100)));
        assert_eq!(words(Some(50)).1["progress"], Value::from(0.5));
        assert_eq!(words(None).1["progress-visible"], Value::from(false));
    }
}
