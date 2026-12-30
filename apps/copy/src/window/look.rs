// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! The FutureOS New Dawn colours: light or dark as the desktop is, with the accent colour the user chose.
use std::fs::read_to_string;
use std::path::{Path, PathBuf};

pub type Rgb = u32;

#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Look { pub back: Rgb, pub surface: Rgb, pub raised: Rgb, pub line: Rgb, pub ink: Rgb, pub muted: Rgb, pub faint: Rgb, pub accent: Rgb }

const LIGHT: Look = Look { back: 0xf6f7f9, surface: 0xffffff, raised: 0xffffff, line: 0xd3d8df, ink: 0x16191d, muted: 0x5d6673, faint: 0x8a93a0, accent: 0xf26b3a };
const DARK: Look = Look { back: 0x14171c, surface: 0x1c2027, raised: 0x242a33, line: 0x3b4350, ink: 0xeef1f5, muted: 0xa9b2be, faint: 0x7d8693, accent: 0xf26b3a };

pub fn config_dir() -> PathBuf {
    std::env::var_os("XDG_CONFIG_HOME").filter(|v| !v.is_empty()).map(PathBuf::from)
        .unwrap_or_else(|| Path::new(&std::env::var_os("HOME").unwrap_or_default()).join(".config"))
}

/// Where programs keep what they need to remember, but nobody has set.
pub fn state_dir() -> Option<PathBuf> {
    let set = |n: &str| std::env::var_os(n).filter(|v| !v.is_empty()).map(PathBuf::from);
    set("XDG_STATE_HOME").or_else(|| set("HOME").map(|h| h.join(".local/state")))
}

pub fn load(config: &Path) -> Look {
    let of = |p: &str| read_to_string(config.join(p)).unwrap_or_default();
    choose(&of("future-os/look.json"), &of("kdeglobals"))
}

pub fn choose(look: &str, kde: &str) -> Look {
    // What the desktop really shows comes first: it may have been changed in the system's own settings.
    let dark = kde_dark(kde).unwrap_or_else(|| text(look, "mode") == Some("dark"));
    let accent = match text(look, "accent").unwrap_or("") {
        "Ocean" => 0x1e88e5, "Lagoon" => 0x00897b, "Forest" => 0x2e7d32, "Berry" => 0xc2185b, "Violet" => 0x6d4bd8, "Graphite" => 0x546e7a,
        a => a.strip_prefix('#').filter(|h| h.len() == 6).and_then(|h| u32::from_str_radix(h, 16).ok()).unwrap_or(LIGHT.accent),
    };
    Look { accent, ..if dark { DARK } else { LIGHT } }
}

/// The text stored under a key in a small, flat JSON file.
fn text<'a>(json: &'a str, key: &str) -> Option<&'a str> {
    let rest = &json[json.find(&format!("\"{key}\""))? + key.len() + 2..];
    let rest = rest.trim_start().strip_prefix(':')?.trim_start().strip_prefix('"')?;
    rest.split('"').next()
}

fn kde_dark(ini: &str) -> Option<bool> {
    let mut lines = ini.lines().skip_while(|l| l.trim() != "[Colors:Window]").skip(1).take_while(|l| !l.starts_with('['));
    let v = lines.find_map(|l| l.strip_prefix("BackgroundNormal="))?.trim();
    let c: Vec<u32> = match v.strip_prefix('#') {
        Some(h) => { let n = u32::from_str_radix(h, 16).ok()?; vec![n >> 16 & 255, n >> 8 & 255, n & 255] }
        None => v.split(',').filter_map(|n| n.trim().parse().ok()).collect(),
    };
    (c.len() >= 3).then(|| c[0] * 3 + c[1] * 6 + c[2] < 1280)
}

#[test]
fn follows_the_desktop() {
    let kde = |c: &str| format!("[Colors:View]\nBackgroundNormal=255,255,255\n\n[Colors:Window]\nBackgroundAlternate=1,2,3\nBackgroundNormal={c}\n\n[KDE]\n");
    assert_eq!(choose("", ""), LIGHT);
    assert_eq!(choose("{\n \"mode\": \"dark\",\n \"accent\": \"Ocean\"\n}", ""), Look { accent: 0x1e88e5, ..DARK });
    assert_eq!(choose("{\"accent\":\"#010203\",\"mode\":\"dark\"}", &kde("239,240,241")), Look { accent: 0x010203, ..LIGHT });
    assert_eq!(choose("", &kde("32,35,38")), DARK);
    assert_eq!(choose("", &kde("#202326")), DARK);
}
