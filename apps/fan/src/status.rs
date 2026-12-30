// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Everything a window needs to show, as JSON. Needs no special rights.
use crate::config::{self, Mode, Rule};
use crate::hwmon::Reading;
use crate::Root;
use std::fs;

pub fn quote(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o.push('"');
    o
}

fn opt<T: ToString>(v: Option<T>) -> String {
    v.map_or("null".into(), |x| x.to_string())
}

pub fn rules(root: &Root) -> Vec<Rule> {
    fs::read_to_string(root.rules()).ok().and_then(|t| config::parse(&t).ok()).unwrap_or_default()
}

pub fn json(root: &Root, now: &Reading) -> String {
    let rules = rules(root);
    let live = fs::read_to_string(root.run().join("live")).unwrap_or_default();
    let fans: Vec<String> = now
        .fans
        .iter()
        .map(|f| {
            let rule = rules.iter().find(|r| r.fan == f.id);
            let (mode, points, fixed) = match rule.map(|r| &r.mode) {
                None => ("auto", "[]".to_string(), None),
                Some(Mode::Fixed(p)) => ("fixed", "[]".into(), Some(*p)),
                Some(Mode::Curve(p)) => {
                    ("curve", format!("[{}]", p.iter().map(|(t, d)| format!("[{t},{d}]")).collect::<Vec<_>>().join(",")), None)
                }
            };
            let l: Vec<&str> = live.lines().map(|l| l.splitn(4, '\t').collect::<Vec<_>>()).find(|l| l[0] == f.id).unwrap_or_default();
            // With a rule but no word from the service, the service isn't running
            let state = l.get(1).copied().filter(|_| rule.is_some()).unwrap_or(if rule.is_some() { "stopped" } else { "auto" });
            format!(
                "{{\"id\":{},\"label\":{},\"rpm\":{},\"percent\":{},\"control\":{},\"why\":{},\"mode\":\"{mode}\",\"sensor\":{},\"points\":{points},\"fixed\":{},\"state\":{},\"note\":{}}}",
                quote(&f.id), quote(&f.label), opt(f.rpm), opt(f.percent), f.pwm.is_some(), quote(f.why),
                rule.map_or("null".into(), |r| quote(&r.sensor)), opt(fixed), quote(state),
                quote(if rule.is_some() { l.get(3).copied().unwrap_or("") } else { "" })
            )
        })
        .collect();
    let temps: Vec<String> = now
        .temps
        .iter()
        .map(|t| {
            format!("{{\"id\":{},\"label\":{},\"kind\":\"{}\",\"celsius\":{:.1},\"limit\":{:.0}}}",
                quote(&t.id), quote(&t.label), t.kind.word(), t.celsius, t.limit)
        })
        .collect();
    format!("{{\"min\":{},\"fans\":[{}],\"temps\":[{}]}}\n", config::MIN, fans.join(","), temps.join(","))
}
