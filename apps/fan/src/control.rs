// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! The part that changes fan speeds. Every way out of here ends with the PC's own control back in charge.
use crate::config::{speed, Mode, Rule, MIN};
use crate::hwmon::{number, Kind, Pwm, Reading};
use crate::{write_whole, Root};
use std::fmt::Write;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

/// A fan only slows down once its sensor has cooled by this much, so it does not hunt up and down.
const LAG: f64 = 3.0;
/// After full speed for safety, how far below the limit it must cool first.
const COOL: f64 = 5.0;
const ZERO_TICKS: u32 = 5;
const LOST_SENSOR: u32 = 5;
const LOST_CONTROL: u32 = 3;
const WAIT: u32 = 30;

#[derive(Clone, Debug, PartialEq)]
pub enum State {
    Waiting,
    Running,
    /// Full speed for safety, and why.
    Full(String),
    /// Handed back to the PC's own control, and why.
    Back(String),
}

pub struct Held {
    pub rule: Rule,
    pub state: State,
    pub duty: u8,
    pwm: Option<Pwm>,
    warm: f64,
    zero: u32,
    miss: u32,
    lost: u32,
    waited: u32,
}

pub struct Controller {
    root: Root,
    pub fans: Vec<Held>,
    hot: bool,
}

/// How a fan was before we touched it, kept on disk so another process can put it back after a crash.
#[derive(Clone, Debug, PartialEq)]
struct Before {
    enable: PathBuf,
    value: PathBuf,
    was_enable: i64,
    was_value: i64,
}

fn put(p: &Path, n: i64) -> io::Result<()> {
    fs::write(p, n.to_string())
}

fn before_file(root: &Root) -> PathBuf {
    root.run().join("before")
}

fn read_before(root: &Root) -> Vec<Before> {
    fs::read_to_string(before_file(root))
        .unwrap_or_default()
        .lines()
        .filter_map(|l| {
            let f: Vec<&str> = l.split('\t').collect();
            let [enable, value, e, v] = f[..] else { return None };
            Some(Before { enable: enable.into(), value: value.into(), was_enable: e.parse().ok()?, was_value: v.parse().ok()? })
        })
        .collect()
}

fn save_before(root: &Root, all: &[Before]) -> io::Result<()> {
    if all.is_empty() {
        return match fs::remove_file(before_file(root)) {
            Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e),
            _ => Ok(()),
        };
    }
    let mut s = String::new();
    for b in all {
        let _ = writeln!(s, "{}\t{}\t{}\t{}", b.enable.display(), b.value.display(), b.was_enable, b.was_value);
    }
    write_whole(&before_file(root), &s)
}

fn restore(b: &Before) -> bool {
    // The speed first: with manual control (1) as the PC's own setting, that speed is what it ran at
    let _ = put(&b.value, b.was_value);
    if put(&b.enable, b.was_enable).is_ok() && number(&b.enable) == Some(b.was_enable) {
        return true;
    }
    // It won't go back: loud is safer than hot
    let _ = put(&b.enable, 1);
    let _ = put(&b.value, 255);
    false
}

/// Put every fan back as it was. Used on stop, after a crash and before sleep. True if all went back.
pub fn release(root: &Root) -> bool {
    let mut ok = true;
    for b in read_before(root) {
        // A fan whose files are gone (its driver was unloaded) has nothing left to put back
        ok &= !b.enable.exists() || restore(&b);
    }
    ok & save_before(root, &[]).is_ok()
}

impl Controller {
    pub fn new(root: Root, rules: Vec<Rule>) -> Controller {
        let fans = rules
            .into_iter()
            .map(|rule| Held { rule, state: State::Waiting, duty: 0, pwm: None, warm: 0.0, zero: 0, miss: 0, lost: 0, waited: 0 })
            .collect();
        Controller { root, fans, hot: false }
    }

    /// One look at the PC, and one decision for each fan. Called every two seconds.
    pub fn tick(&mut self, now: &Reading) {
        // Whichever sensor a fan follows, a processor or graphics card at its limit means full speed for all of them
        let slack = if self.hot { COOL } else { 0.0 };
        let danger = now.temps.iter().find(|t| {
            t.celsius >= t.limit - slack
                && (matches!(t.kind, Kind::Cpu | Kind::Gpu)
                    || self.fans.iter().any(|h| h.rule.sensor == t.id && !matches!(h.state, State::Back(_))))
        });
        self.hot = danger.is_some();
        let danger = danger.map(|t| format!("{} is at {:.0} °C", t.label, t.celsius));
        for i in 0..self.fans.len() {
            if self.fans[i].state == State::Waiting {
                self.take(i, now);
            }
            if matches!(self.fans[i].state, State::Running | State::Full(_)) {
                if let Err(why) = self.run(i, now, danger.as_deref()) {
                    self.give_back(i, why);
                }
            }
        }
    }

    fn take(&mut self, i: usize, now: &Reading) {
        let h = &mut self.fans[i];
        let fan = now.fans.iter().find(|f| f.id == h.rule.fan);
        let sensor = now.temps.iter().any(|t| t.id == h.rule.sensor);
        let (Some(fan), true) = (fan, sensor) else {
            h.waited += 1;
            if h.waited >= WAIT {
                let what = if fan.is_none() { "This fan" } else { "The temperature it follows" };
                h.state = State::Back(format!("{what} isn't there any more."));
            }
            return;
        };
        let Some(pwm) = fan.pwm.clone() else {
            h.state = State::Back(fan.why.into());
            return;
        };
        let (Some(was_enable), Some(was_value)) = (number(&pwm.enable), number(&pwm.value)) else { return };
        // Written down before the first change, so there is always a way back
        let mut all = read_before(&self.root);
        if !all.iter().any(|b| b.enable == pwm.enable) {
            all.push(Before { enable: pwm.enable.clone(), value: pwm.value.clone(), was_enable, was_value });
            if let Err(e) = save_before(&self.root, &all) {
                h.state = State::Back(format!("Couldn't note how it was set ({e}), so it was left alone."));
                return;
            }
        }
        let taken = put(&pwm.enable, 1).is_ok() && number(&pwm.enable) == Some(1);
        h.pwm = Some(pwm);
        h.state = State::Running;
        if !taken {
            self.give_back(i, "This PC doesn't allow its speed to be changed.".into());
        }
    }

    fn run(&mut self, i: usize, now: &Reading, danger: Option<&str>) -> Result<(), String> {
        let h = &mut self.fans[i];
        let pwm = h.pwm.as_ref().ok_or("The fan isn't there any more.")?;
        let heat = now.temps.iter().find(|t| t.id == h.rule.sensor);
        let (duty, state) = match (heat, danger) {
            (None, _) => {
                h.miss += 1;
                if h.miss >= LOST_SENSOR {
                    return Err("The temperature it follows stopped answering.".into());
                }
                (100, State::Full("the temperature it follows isn't answering".into()))
            }
            (Some(_), Some(why)) => {
                h.miss = 0;
                (100, State::Full(why.into()))
            }
            (Some(t), None) => {
                h.miss = 0;
                h.warm = t.celsius.max(h.warm.min(t.celsius + LAG));
                (match &h.rule.mode {
                    Mode::Curve(p) => speed(p, h.warm),
                    Mode::Fixed(p) => *p,
                }, State::Running)
            }
        };
        let duty = duty.clamp(MIN, 100);
        // Some PCs take their fans back by themselves. Take it again twice, then respect it
        if number(&pwm.enable) != Some(1) {
            h.lost += 1;
            if h.lost >= LOST_CONTROL {
                return Err("The PC's own control keeps taking this fan back.".into());
            }
            put(&pwm.enable, 1).map_err(|_| "This PC doesn't allow its speed to be changed.")?;
        }
        put(&pwm.value, (duty as i64 * 255 + 50) / 100).map_err(|_| "This PC doesn't allow its speed to be changed.")?;
        (h.duty, h.state) = (duty, state);
        match now.fans.iter().find(|f| f.id == h.rule.fan).and_then(|f| f.rpm) {
            Some(r) if r > 0 => h.zero = 0,
            _ => {
                h.zero += 1;
                if h.zero >= ZERO_TICKS {
                    return Err("It isn't turning. Check that it's plugged in and nothing is blocking it.".into());
                }
            }
        }
        Ok(())
    }

    fn give_back(&mut self, i: usize, why: String) {
        let h = &mut self.fans[i];
        let mut why = why;
        if let Some(pwm) = h.pwm.take() {
            let mut all = read_before(&self.root);
            if let Some(n) = all.iter().position(|b| b.enable == pwm.enable) {
                if pwm.enable.exists() && !restore(&all[n]) {
                    why += " It couldn't be put back on automatic, so it was set to full speed. Restarting the PC resets it.";
                }
                all.remove(n);
                let _ = save_before(&self.root, &all);
            }
        }
        h.state = State::Back(why);
    }

    /// What the window shows, one line for each fan we were asked to run.
    pub fn report(&self) -> String {
        let mut s = String::new();
        for h in &self.fans {
            let (word, why) = match &h.state {
                State::Waiting => ("waiting", ""),
                State::Running => ("running", ""),
                State::Full(w) => ("full", w.as_str()),
                State::Back(w) => ("back", w.as_str()),
            };
            let _ = writeln!(s, "{}\t{word}\t{}\t{}", h.rule.fan, h.duty, why.replace(['\t', '\n'], " "));
        }
        s
    }
}
