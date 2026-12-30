// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! What the user chose for each fan. Anything out of the ordinary is refused, never "corrected".
use std::fmt::Write;

/// A fan we run never goes below this.
pub const MIN: u8 = 25;

#[derive(Clone, Debug, PartialEq)]
pub enum Mode {
    /// (temperature in °C, speed in %)
    Curve(Vec<(u8, u8)>),
    Fixed(u8),
}

/// A fan with no rule is on "Automatic": the PC's own firmware runs it, and we never touch it.
#[derive(Clone, Debug, PartialEq)]
pub struct Rule {
    pub fan: String,
    pub sensor: String,
    pub mode: Mode,
}

fn id(s: &str) -> Result<String, String> {
    let ok = !s.is_empty() && s.len() <= 120 && s.chars().all(|c| c.is_ascii_alphanumeric() || "._:@+-".contains(c));
    ok.then(|| s.to_string()).ok_or_else(|| format!("not a fan or sensor name: {s:?}"))
}

pub fn check_curve(p: &[(u8, u8)]) -> Result<(), String> {
    if !(2..=8).contains(&p.len()) {
        return Err("a curve needs 2 to 8 points".into());
    }
    if p.iter().any(|(t, d)| !(20..=90).contains(t) || !(MIN..=100).contains(d)) {
        return Err(format!("a point must be 20 to 90 °C and {MIN} to 100 %"));
    }
    if p.windows(2).any(|w| w[1].0 <= w[0].0 || w[1].1 < w[0].1) {
        return Err("a hotter point can't have a slower fan".into());
    }
    Ok(())
}

pub fn parse(text: &str) -> Result<Vec<Rule>, String> {
    let mut rules: Vec<Rule> = Vec::new();
    for line in text.lines().map(str::trim).filter(|l| !l.is_empty() && !l.starts_with('#')) {
        let (mut fan, mut sensor, mut mode, mut points, mut percent) = (None, None, None, None, None);
        for part in line.split_whitespace() {
            let (k, v) = part.split_once('=').ok_or_else(|| format!("not understood: {part:?}"))?;
            let slot = match k {
                "fan" => &mut fan,
                "sensor" => &mut sensor,
                "mode" => &mut mode,
                "points" => &mut points,
                "percent" => &mut percent,
                _ => return Err(format!("not understood: {k:?}")),
            };
            if slot.replace(v).is_some() {
                return Err(format!("{k} is given twice"));
            }
        }
        let fan = id(fan.ok_or("a line has no fan")?)?;
        let sensor = id(sensor.ok_or("every fan needs a temperature to watch")?)?;
        let mode = match (mode, points, percent) {
            (Some("curve"), Some(p), None) => {
                let pts = p
                    .split(',')
                    .map(|x| x.split_once(':').and_then(|(t, d)| Some((t.parse().ok()?, d.parse().ok()?))))
                    .collect::<Option<Vec<(u8, u8)>>>()
                    .ok_or("the curve's points can't be read")?;
                check_curve(&pts)?;
                Mode::Curve(pts)
            }
            (Some("fixed"), None, Some(p)) => {
                let p: u8 = p.parse().map_err(|_| "the speed can't be read")?;
                if !(MIN..=100).contains(&p) {
                    return Err(format!("the speed must be {MIN} to 100 %"));
                }
                Mode::Fixed(p)
            }
            _ => return Err("a fan is either mode=curve with points, or mode=fixed with percent".into()),
        };
        if rules.iter().any(|r| r.fan == fan) {
            return Err(format!("{fan} is there twice"));
        }
        rules.push(Rule { fan, sensor, mode });
    }
    if rules.len() > 64 {
        return Err("too many fans".into());
    }
    Ok(rules)
}

pub fn points(p: &[(u8, u8)]) -> String {
    p.iter().map(|(t, d)| format!("{t}:{d}")).collect::<Vec<_>>().join(",")
}

pub fn write(rules: &[Rule]) -> String {
    let mut s = String::from("# FutureOS New Dawn fan settings. Change them in Control Centre > Fans and temperature.\n");
    for r in rules {
        let _ = match &r.mode {
            Mode::Curve(p) => writeln!(s, "fan={} sensor={} mode=curve points={}", r.fan, r.sensor, points(p)),
            Mode::Fixed(p) => writeln!(s, "fan={} sensor={} mode=fixed percent={p}", r.fan, r.sensor),
        };
    }
    s
}

/// The speed a curve gives at a temperature: straight lines between the points.
pub fn speed(p: &[(u8, u8)], c: f64) -> u8 {
    let (first, last) = (p[0], p[p.len() - 1]);
    if c <= first.0 as f64 {
        return first.1.max(MIN);
    }
    for w in p.windows(2) {
        let ((t0, d0), (t1, d1)) = (w[0], w[1]);
        if c <= t1 as f64 {
            let part = (c - t0 as f64) / (t1 as f64 - t0 as f64);
            return ((d0 as f64 + part * (d1 as f64 - d0 as f64)).round() as u8).clamp(MIN, 100);
        }
    }
    last.1.clamp(MIN, 100)
}
