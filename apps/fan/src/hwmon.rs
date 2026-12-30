// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Every fan and temperature the kernel shows in /sys/class/hwmon, and NVIDIA cards through nvidia-smi.
use crate::Root;
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

/// Above this, every fan we run goes to full speed, whatever the sensor's own limit says.
pub const HOT: f64 = 90.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Kind {
    Cpu,
    Gpu,
    Disk,
    Board,
}

impl Kind {
    pub fn word(self) -> &'static str {
        match self {
            Kind::Cpu => "cpu",
            Kind::Gpu => "gpu",
            Kind::Disk => "disk",
            Kind::Board => "board",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Temp {
    pub id: String,
    pub label: String,
    pub kind: Kind,
    pub celsius: f64,
    /// Full speed from here up: the sensor's own max or critical value, at most HOT.
    pub limit: f64,
}

#[derive(Clone, Debug)]
pub struct Fan {
    pub id: String,
    pub label: String,
    pub rpm: Option<u32>,
    pub percent: Option<u8>,
    /// The speed and switch files, only when both are there and belong to a fan we can also measure.
    pub pwm: Option<Pwm>,
    pub why: &'static str,
}

#[derive(Clone, Debug)]
pub struct Pwm {
    pub value: PathBuf,
    pub enable: PathBuf,
    pub input: PathBuf,
}

#[derive(Clone, Debug, Default)]
pub struct Reading {
    pub fans: Vec<Fan>,
    pub temps: Vec<Temp>,
}

pub fn text(p: &Path) -> Option<String> {
    fs::read_to_string(p).ok().map(|s| s.trim().to_string())
}

pub fn number(p: &Path) -> Option<i64> {
    text(p)?.parse().ok()
}

fn safe(s: &str) -> String {
    s.chars().map(|c| if c.is_ascii_alphanumeric() || "._:@+-".contains(c) { c } else { '_' }).collect()
}

fn kind_of(chip: &str) -> Kind {
    match chip {
        "coretemp" | "k10temp" | "zenpower" | "cpu_thermal" => Kind::Cpu,
        "amdgpu" | "radeon" | "nouveau" | "i915" | "xe" => Kind::Gpu,
        "nvme" | "drivetemp" => Kind::Disk,
        _ => Kind::Board,
    }
}

fn temp_label(kind: Kind, own: Option<String>, n: u32) -> String {
    let own = own.unwrap_or_default();
    let low = own.to_lowercase();
    match kind {
        Kind::Cpu if low.starts_with("package") || low == "tctl" || low == "tdie" || own.is_empty() => {
            if low == "tdie" { "Processor (die)".into() } else { "Processor".into() }
        }
        Kind::Cpu if low.starts_with("core ") => format!("Processor {low}"),
        Kind::Cpu => format!("Processor {own}"),
        Kind::Gpu if own.is_empty() || low == "edge" => "Graphics card".into(),
        Kind::Gpu => format!("Graphics card {own}"),
        Kind::Disk if own.is_empty() || low == "composite" => "Drive".into(),
        Kind::Disk => format!("Drive {low}"),
        Kind::Board if own.is_empty() => format!("Motherboard {n}"),
        Kind::Board => format!("Motherboard {own}"),
    }
}

/// The numbers N for which `<prefix>N_input` exists, in order.
fn numbered(dir: &Path, prefix: &str) -> Vec<u32> {
    let mut v: Vec<u32> = fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|e| e.file_name().to_str()?.strip_prefix(prefix)?.strip_suffix("_input")?.parse().ok())
        .collect();
    v.sort_unstable();
    v
}

pub fn limit(max: Option<i64>, crit: Option<i64>) -> f64 {
    // Boards often report 0, -128 or 127 for "never set": only believable limits count
    [max, crit].into_iter().flatten().map(|m| m as f64 / 1000.0).filter(|c| (60.0..=120.0).contains(c)).fold(HOT, f64::min)
}

pub fn celsius(p: &Path) -> Option<f64> {
    // An input with nothing connected reads as something impossible
    number(p).map(|m| m as f64 / 1000.0).filter(|c| *c > 0.0 && *c < 125.0)
}

pub fn scan(root: &Root) -> Reading {
    let mut out = Reading::default();
    let mut dirs: Vec<PathBuf> = fs::read_dir(root.hwmon()).into_iter().flatten().flatten().map(|e| e.path()).collect();
    dirs.sort_by_key(|p| p.file_name().and_then(|n| n.to_str()?.strip_prefix("hwmon")?.parse::<u32>().ok()).unwrap_or(u32::MAX));
    let mut seen: HashMap<String, u32> = HashMap::new();
    for d in dirs {
        let Some(chip) = text(&d.join("name")).filter(|c| !c.is_empty()) else { continue };
        // hwmon numbers change from one start to the next; the device behind them does not
        let dev = fs::canonicalize(d.join("device")).ok().and_then(|p| p.file_name().map(|n| n.to_string_lossy().into_owned()));
        let mut base = safe(&dev.map_or(chip.clone(), |x| format!("{chip}@{x}")));
        let n = seen.entry(base.clone()).or_insert(0);
        *n += 1;
        if *n > 1 {
            base = format!("{base}+{n}");
        }
        let kind = kind_of(&chip);
        for n in numbered(&d, "temp") {
            let Some(c) = celsius(&d.join(format!("temp{n}_input"))) else { continue };
            out.temps.push(Temp {
                id: format!("{base}.temp{n}"),
                label: temp_label(kind, text(&d.join(format!("temp{n}_label"))), n),
                kind,
                celsius: c,
                limit: limit(number(&d.join(format!("temp{n}_max"))), number(&d.join(format!("temp{n}_crit")))),
            });
        }
        for n in numbered(&d, "fan") {
            let input = d.join(format!("fan{n}_input"));
            let rpm = number(&input).and_then(|r| u32::try_from(r).ok());
            let (value, enable) = (d.join(format!("pwm{n}")), d.join(format!("pwm{n}_enable")));
            let duty = number(&value).filter(|v| (0..=255).contains(v));
            let (pwm, why) = if duty.is_none() {
                (None, "Its speed can be read but not changed.")
            } else if number(&enable).is_none() {
                (None, "Its automatic control can't be put back, so FutureOS New Dawn leaves it alone.")
            } else if rpm.is_none() {
                (None, "Its speed can't be measured, so FutureOS New Dawn leaves it alone.")
            } else {
                (Some(Pwm { value, enable, input }), "")
            };
            out.fans.push(Fan {
                id: format!("{base}.fan{n}"),
                label: text(&d.join(format!("fan{n}_label"))).filter(|l| !l.is_empty()).unwrap_or(match kind {
                    Kind::Gpu => "Graphics card fan".into(),
                    _ => format!("Fan {n}"),
                }),
                rpm,
                percent: duty.map(|v| ((v * 100 + 127) / 255) as u8),
                pwm,
                why,
            });
        }
    }
    number_same_names(&mut out);
    out
}

/// Two drives or two graphics cards would otherwise both be called "Drive".
fn number_same_names(r: &mut Reading) {
    fn fix(labels: Vec<&mut String>) {
        let mut count: HashMap<String, (u32, u32)> = HashMap::new();
        for l in &labels {
            count.entry((*l).clone()).or_default().0 += 1;
        }
        for l in labels {
            if let Some(c) = count.get_mut(l.as_str()).filter(|c| c.0 > 1) {
                c.1 += 1;
                *l = format!("{l} ({})", c.1);
            }
        }
    }
    fix(r.temps.iter_mut().map(|t| &mut t.label).collect());
    fix(r.fans.iter_mut().map(|f| &mut f.label).collect());
}

/// NVIDIA's own driver keeps its figures out of hwmon. Slow, so not asked for every time.
pub fn nvidia(root: &Root) -> Reading {
    let smi = std::env::var("FUTURE_FAN_NVIDIA_SMI").ok();
    if smi.is_none() && !(root.real() && Path::new("/proc/driver/nvidia/version").exists()) {
        return Reading::default();
    }
    let out = Command::new("timeout")
        .args(["5", smi.as_deref().unwrap_or("nvidia-smi")])
        .args(["--query-gpu=pci.bus_id,name,temperature.gpu,fan.speed", "--format=csv,noheader,nounits"])
        .output();
    match out {
        Ok(o) if o.status.success() => parse_nvidia(&String::from_utf8_lossy(&o.stdout)),
        _ => Reading::default(),
    }
}

pub fn parse_nvidia(csv: &str) -> Reading {
    let mut r = Reading::default();
    for line in csv.lines() {
        let f: Vec<&str> = line.split(',').map(str::trim).collect();
        if f.len() != 4 {
            continue;
        }
        let base = safe(&format!("nvidia@{}", f[0]));
        if let Some(c) = f[2].parse::<f64>().ok().filter(|c| *c > 0.0 && *c < 125.0) {
            r.temps.push(Temp { id: format!("{base}.temp1"), label: f[1].into(), kind: Kind::Gpu, celsius: c, limit: HOT });
        }
        // Server cards such as the Tesla M10 have no fan of their own and answer [N/A]
        if let Ok(p) = f[3].parse::<u8>() {
            r.fans.push(Fan {
                id: format!("{base}.fan1"),
                label: format!("{} fan", f[1]),
                rpm: None,
                percent: Some(p.min(100)),
                pwm: None,
                why: "The NVIDIA driver runs this fan.",
            });
        }
    }
    number_same_names(&mut r);
    r
}
