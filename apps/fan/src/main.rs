// SPDX-FileCopyrightText: © 2026 Toparma Ltd
use future_fan::config::{self, Mode};
use future_fan::control::{release, Controller};
use future_fan::hwmon::{nvidia, scan, Reading};
use future_fan::{status, write_whole, Root};
use std::fs;
use std::io::Read;
use std::os::unix::net::UnixDatagram;
use std::path::Path;
use std::process::{exit, Command};
use std::thread::sleep;
use std::time::Duration;

const HELP: &str = "future-fan: fans and temperatures

  future-fan                 show them
  future-fan status --json   the same, for programs
  future-fan apply           (administrator) read fan settings from standard input and use them
  future-fan auto            (administrator) put every fan back on the PC's own control
  future-fan find            (administrator) look for the motherboard's fan sensors
";

/// Fan chips on ordinary motherboards. Linux doesn't load these by itself because they can't announce themselves.
const CHIPS: [&str; 7] = ["nct6775", "it87", "nct6683", "f71882fg", "w83627ehf", "sch5627", "sch5636"];

fn fail(why: &str) -> ! {
    eprintln!("future-fan: {why}");
    exit(1)
}

fn all(root: &Root) -> Reading {
    let (mut r, n) = (scan(root), nvidia(root));
    r.fans.extend(n.fans);
    r.temps.extend(n.temps);
    r
}

fn systemctl(root: &Root, args: &[&str]) -> bool {
    !root.real() || Command::new("systemctl").args(args).status().is_ok_and(|s| s.success())
}

fn use_rules(root: &Root, rules: &[config::Rule]) {
    if rules.is_empty() {
        if let Err(e) = fs::remove_file(root.rules()) {
            if e.kind() != std::io::ErrorKind::NotFound {
                fail(&format!("couldn't save the settings: {e}"));
            }
        }
        if !systemctl(root, &["stop", "future-fan.service"]) {
            fail("the fan service didn't stop");
        }
        return;
    }
    if let Err(e) = write_whole(&root.rules(), &config::write(rules)) {
        fail(&format!("couldn't save the settings: {e}"));
    }
    // A service that failed before must be allowed to try the new settings
    let _ = !root.real() || Command::new("systemctl").args(["reset-failed", "future-fan.service"]).output().is_ok();
    if !systemctl(root, &["restart", "future-fan.service"]) {
        fail("the fan service didn't start");
    }
}

fn apply(root: &Root) {
    let mut text = String::new();
    if std::io::stdin().take(65536).read_to_string(&mut text).is_err() {
        fail("the settings can't be read");
    }
    let rules = config::parse(&text).unwrap_or_else(|e| fail(&e));
    let now = all(root);
    for r in &rules {
        match now.fans.iter().find(|f| f.id == r.fan) {
            None => fail(&format!("there is no fan {}", r.fan)),
            Some(f) if f.pwm.is_none() => fail(&format!("{}: {}", f.label, f.why)),
            _ => {}
        }
        if !now.temps.iter().any(|t| t.id == r.sensor) {
            fail(&format!("there is no temperature {}", r.sensor));
        }
    }
    use_rules(root, &rules);
}

fn find(root: &Root) {
    let before = scan(root).fans.len();
    let mut useful = Vec::new();
    for chip in CHIPS {
        if Path::new("/sys/module").join(chip).exists() {
            continue;
        }
        // A driver that doesn't recognise the board refuses to load, or shows nothing
        let had = scan(root).fans.len();
        if !Command::new("modprobe").args(["-q", chip]).status().is_ok_and(|s| s.success()) {
            continue;
        }
        sleep(Duration::from_millis(400));
        if scan(root).fans.len() > had {
            useful.push(chip);
        } else {
            let _ = Command::new("modprobe").args(["-q", "-r", chip]).status();
        }
    }
    if !useful.is_empty() {
        let mut keep = fs::read_to_string("/etc/modules-load.d/future-fan.conf").unwrap_or_default();
        for u in &useful {
            keep += &format!("{u}\n");
        }
        if let Err(e) = write_whole(Path::new("/etc/modules-load.d/future-fan.conf"), &keep) {
            fail(&format!("found fans, but couldn't remember them for next time: {e}"));
        }
    }
    println!("{}", scan(root).fans.len().saturating_sub(before));
}

/// Tells systemd we're well. If this stops, systemd stops us and puts the fans back.
fn tell(word: &str) {
    let Some(path) = std::env::var_os("NOTIFY_SOCKET") else { return };
    let Ok(s) = UnixDatagram::unbound() else { return };
    let name = path.to_string_lossy().into_owned();
    let _ = match name.strip_prefix('@') {
        Some(n) => {
            use std::os::linux::net::SocketAddrExt;
            std::os::unix::net::SocketAddr::from_abstract_name(n).and_then(|a| s.send_to_addr(word.as_bytes(), &a))
        }
        None => s.send_to(word.as_bytes(), &path),
    };
}

fn daemon(root: &Root) {
    // Left over from a run that ended badly: start from how the PC wants it
    release(root);
    let rules = fs::read_to_string(root.rules()).map_err(|e| e.to_string()).and_then(|t| config::parse(&t));
    let rules = rules.unwrap_or_else(|e| fail(&format!("the settings can't be used, so every fan stays automatic: {e}")));
    let mut c = Controller::new(root.clone(), rules);
    let ticks: Option<u32> = std::env::var("FUTURE_FAN_TICKS").ok().and_then(|t| t.parse().ok());
    let pause = Duration::from_millis(if root.real() { 2000 } else { 20 });
    let mut cards = Reading::default();
    let mut said = String::new();
    tell("READY=1");
    let mut n = 0u32;
    while ticks.is_none_or(|t| n < t) {
        if n % 3 == 0 {
            cards = nvidia(root);           // a separate program, so every six seconds is enough
        }
        let mut now = scan(root);
        now.temps.extend(cards.temps.iter().cloned());
        c.tick(&now);
        let words = c.report();
        if words != said {
            let _ = write_whole(&root.run().join("live"), &words);
            said = words;
        }
        tell("WATCHDOG=1");
        n = n.wrapping_add(1);
        sleep(pause);
    }
}

fn show(root: &Root) {
    let now = all(root);
    let rules = status::rules(root);
    if now.fans.is_empty() {
        println!("This PC doesn't let FutureOS New Dawn read its fans.");
    }
    for f in &now.fans {
        let rpm = f.rpm.map_or("speed unknown".into(), |r| format!("{r} RPM"));
        let pc = f.percent.map_or(String::new(), |p| format!(", {p} %"));
        let how = match rules.iter().find(|r| r.fan == f.id).map(|r| &r.mode) {
            None => "automatic".into(),
            Some(Mode::Curve(_)) => "follows temperature".into(),
            Some(Mode::Fixed(p)) => format!("fixed at {p} %"),
        };
        println!("{}: {rpm}{pc} ({how})", f.label);
    }
    for t in &now.temps {
        println!("{}: {:.0} °C", t.label, t.celsius);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let root = Root::from_env();
    match args[..] {
        [] | ["status"] => show(&root),
        ["status", "--json"] => print!("{}", status::json(&root, &all(&root))),
        ["apply"] => apply(&root),
        ["auto"] => use_rules(&root, &[]),
        ["find"] => find(&root),
        ["daemon"] => daemon(&root),
        ["release"] => {
            let ok = release(&root);
            let _ = fs::remove_file(root.run().join("live"));
            if !ok {
                fail("a fan couldn't be put back on automatic, so it was set to full speed");
            }
        }
        ["--version"] => println!("future-fan {}", env!("CARGO_PKG_VERSION")),
        ["--help"] | ["-h"] => print!("{HELP}"),
        _ => {
            eprint!("{HELP}");
            exit(2)
        }
    }
}
