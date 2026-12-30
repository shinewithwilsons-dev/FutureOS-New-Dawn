// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! A made-up PC in a folder: what the kernel would show, as plain files.
use future_fan::config::{self, Mode, Rule};
use future_fan::control::{release, Controller, State};
use future_fan::hwmon::{limit, parse_nvidia, scan, Kind};
use future_fan::{status, Root};
use std::fs;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};

struct Pc {
    root: Root,
    dir: PathBuf,
}

const FAN: &str = "nct6798@nct6775.656.fan2";
const CPU: &str = "coretemp@coretemp.0.temp1";
const BOARD: &str = "nct6798@nct6775.656.temp1";

impl Pc {
    fn new() -> Pc {
        static N: AtomicU32 = AtomicU32::new(0);
        let dir = std::env::temp_dir().join(format!("ffan-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
        let pc = Pc { root: Root(dir.clone()), dir };
        pc.chip(0, "coretemp", "coretemp.0", &[("temp1_input", "45000"), ("temp1_label", "Package id 0"), ("temp1_max", "80000"),
            ("temp1_crit", "100000"), ("temp2_input", "43000"), ("temp2_label", "Core 0")]);
        pc.chip(1, "nct6798", "nct6775.656", &[("temp1_input", "35000"), ("temp1_label", "SYSTIN"), ("temp1_max", "0"), ("temp2_input", "127000"),
            ("fan1_input", "0"), ("fan2_input", "1200"), ("fan2_label", "CPU fan"), ("pwm2", "100"), ("pwm2_enable", "5"),
            ("fan3_input", "900"), ("pwm3", "120"), ("pwm4", "90"), ("pwm4_enable", "5")]);
        pc
    }
    fn chip(&self, n: u32, name: &str, dev: &str, files: &[(&str, &str)]) {
        let d = self.dir.join(format!("sys/class/hwmon/hwmon{n}"));
        let real = self.dir.join("sys/devices").join(dev);
        fs::create_dir_all(&d).unwrap();
        fs::create_dir_all(&real).unwrap();
        fs::write(d.join("name"), format!("{name}\n")).unwrap();
        std::os::unix::fs::symlink(&real, d.join("device")).unwrap();
        for (f, v) in files {
            fs::write(d.join(f), format!("{v}\n")).unwrap();
        }
    }
    fn set(&self, f: &str, v: &str) {
        fs::write(self.dir.join("sys/class/hwmon").join(f), v).unwrap();
    }
    fn get(&self, f: &str) -> String {
        fs::read_to_string(self.dir.join("sys/class/hwmon").join(f)).unwrap().trim().to_string()
    }
    fn heat(&self, c: u32) {
        self.set("hwmon0/temp1_input", &(c * 1000).to_string());
    }
    fn pwm(&self) -> (String, String) {
        (self.get("hwmon1/pwm2_enable"), self.get("hwmon1/pwm2"))
    }
    fn tick(&self, c: &mut Controller) {
        c.tick(&scan(&self.root));
    }
    fn curve(&self) -> Controller {
        Controller::new(self.root.clone(), config::parse(&format!("fan={FAN} sensor={CPU} mode=curve points=40:30,60:50,75:100")).unwrap())
    }
    fn bin(&self, args: &[&str], input: &str) -> (bool, String, String) {
        use std::io::Write;
        let mut p = Command::new(env!("CARGO_BIN_EXE_future-fan")).args(args).env("FUTURE_FAN_ROOT", &self.dir).env("FUTURE_FAN_TICKS", "4")
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
        let _ = p.stdin.take().unwrap().write_all(input.as_bytes());
        let o = p.wait_with_output().unwrap();
        (o.status.success(), String::from_utf8(o.stdout).unwrap(), String::from_utf8(o.stderr).unwrap())
    }
}

impl Drop for Pc {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

#[test]
fn reads_fans_and_temperatures() {
    let pc = Pc::new();
    let r = scan(&pc.root);
    let t: Vec<_> = r.temps.iter().map(|t| (t.label.as_str(), t.celsius, t.limit)).collect();
    // 127 °C is an input with nothing on it; a max of 0 is "never set"
    assert_eq!(t, [("Processor", 45.0, 80.0), ("Processor core 0", 43.0, 90.0), ("Motherboard SYSTIN", 35.0, 90.0)]);
    let f: Vec<_> = r.fans.iter().map(|f| (f.label.as_str(), f.rpm, f.percent, f.pwm.is_some())).collect();
    // fan3 can't be put back on automatic, and pwm4 has no fan at all: neither can be controlled
    assert_eq!(f, [("Fan 1", Some(0), None, false), ("CPU fan", Some(1200), Some(39), true), ("Fan 3", Some(900), Some(47), false)]);
    assert_eq!(r.fans[1].id, FAN);
    assert_eq!(r.temps[0].kind, Kind::Cpu);
}

#[test]
fn names_survive_a_new_order() {
    let pc = Pc::new();
    let hw = pc.dir.join("sys/class/hwmon");
    fs::rename(hw.join("hwmon0"), hw.join("hwmon7")).unwrap();
    let r = scan(&pc.root);
    assert!(r.temps.iter().any(|t| t.id == CPU) && r.fans.iter().any(|f| f.id == FAN));
}

#[test]
fn limits() {
    assert_eq!(limit(None, None), 90.0);
    assert_eq!(limit(Some(70_000), Some(85_000)), 70.0);
    assert_eq!(limit(Some(0), Some(127_000)), 90.0);
    assert_eq!(limit(Some(100_000), Some(105_000)), 90.0);
}

#[test]
fn nvidia_server_card_has_no_fan() {
    let r = parse_nvidia("00000000:03:00.0, Tesla M10, 41, [N/A]\n00000000:04:00.0, Tesla M10, 44, [N/A]\n00000000:09:00.0, RTX 3060, 50, 35\nrubbish\n");
    assert_eq!(r.temps.iter().map(|t| t.label.as_str()).collect::<Vec<_>>(), ["Tesla M10 (1)", "Tesla M10 (2)", "RTX 3060"]);
    assert_eq!((r.fans.len(), r.fans[0].percent, r.fans[0].pwm.is_none()), (1, Some(35), true));
}

#[test]
fn curve_lines_and_floor() {
    let p = [(40, 30), (60, 50), (80, 100)];
    for (c, d) in [(10.0, 30), (40.0, 30), (50.0, 40), (60.0, 50), (70.0, 75), (80.0, 100), (120.0, 100)] {
        assert_eq!(config::speed(&p, c), d, "{c}");
    }
    assert_eq!(config::speed(&[(40, 0), (60, 5)], 30.0), config::MIN);
}

#[test]
fn bad_settings_are_refused() {
    for bad in [
        "fan=a mode=fixed percent=50", "fan=a sensor=b mode=fixed percent=10", "fan=a sensor=b mode=fixed percent=101",
        "fan=a sensor=b mode=curve points=40:30", "fan=a sensor=b mode=curve points=60:50,40:30", "fan=a sensor=b mode=curve points=40:60,60:30",
        "fan=a sensor=b mode=curve points=40:10,60:30", "fan=a sensor=b mode=curve points=40:30,95:90", "fan=../../x sensor=b mode=fixed percent=50",
        "fan=a sensor=b mode=fixed percent=50\nfan=a sensor=b mode=fixed percent=60", "fan=a fan=c sensor=b mode=fixed percent=50",
        "fan=a sensor=b mode=curve points=40:30,60:50 percent=50", "run=rm", "hello",
    ] {
        assert!(config::parse(bad).is_err(), "{bad}");
    }
    let good = vec![Rule { fan: "a".into(), sensor: "b".into(), mode: Mode::Curve(vec![(40, 30), (60, 50)]) },
        Rule { fan: "c".into(), sensor: "b".into(), mode: Mode::Fixed(40) }];
    assert_eq!(config::parse(&config::write(&good)).unwrap(), good);
}

#[test]
fn follows_the_curve_and_lags_when_cooling() {
    let pc = Pc::new();
    let mut c = pc.curve();
    pc.heat(60);
    pc.tick(&mut c);
    assert_eq!((c.fans[0].duty, pc.pwm()), (50, ("1".into(), "128".into())));
    pc.heat(58);
    pc.tick(&mut c);
    assert_eq!(c.fans[0].duty, 50);
    pc.heat(50);
    pc.tick(&mut c);
    assert_eq!(c.fans[0].duty, 43);
    pc.heat(70);
    pc.tick(&mut c);
    assert_eq!(c.fans[0].duty, 83);
}

#[test]
fn full_speed_at_the_limit_even_when_fixed_and_following_something_else() {
    let pc = Pc::new();
    let mut c = Controller::new(pc.root.clone(), config::parse(&format!("fan={FAN} sensor={BOARD} mode=fixed percent=30")).unwrap());
    pc.tick(&mut c);
    assert_eq!(c.fans[0].duty, 30);
    pc.heat(81);                                    // the processor's own max is 80
    pc.tick(&mut c);
    assert_eq!((c.fans[0].duty, pc.pwm().1.as_str()), (100, "255"));
    assert!(matches!(&c.fans[0].state, State::Full(w) if w == "Processor is at 81 °C"));
    pc.heat(77);
    pc.tick(&mut c);
    assert_eq!(c.fans[0].duty, 100);               // not cool enough yet
    pc.heat(74);
    pc.tick(&mut c);
    assert_eq!((c.fans[0].duty, &c.fans[0].state), (30, &State::Running));
}

#[test]
fn stopping_or_crashing_puts_it_back() {
    let pc = Pc::new();
    let mut c = pc.curve();
    pc.tick(&mut c);
    assert_eq!(pc.pwm().0, "1");
    drop(c);                                        // killed: nothing of ours ran. systemd then runs "release"
    assert!(release(&pc.root));
    assert_eq!(pc.pwm(), ("5".into(), "100".into()));
    pc.set("hwmon1/pwm2", "77");
    assert!(release(&pc.root) && pc.pwm().1 == "77");   // a second time changes nothing
}

#[test]
fn a_fan_that_does_not_turn_is_handed_back() {
    let pc = Pc::new();
    let mut c = pc.curve();
    pc.tick(&mut c);
    pc.set("hwmon1/fan2_input", "0");
    for _ in 0..4 {
        pc.tick(&mut c);
        assert_eq!(c.fans[0].state, State::Running);
    }
    pc.tick(&mut c);
    assert!(matches!(&c.fans[0].state, State::Back(w) if w.contains("isn't turning")));
    assert_eq!(pc.pwm(), ("5".into(), "100".into()));
    pc.set("hwmon1/fan2_input", "1200");
    pc.tick(&mut c);
    assert_eq!(pc.pwm().0, "5");                    // and it stays handed back
    assert!(c.report().contains("\tback\t"));
}

#[test]
fn a_silent_sensor_means_full_speed_then_back() {
    let pc = Pc::new();
    let mut c = pc.curve();
    pc.tick(&mut c);
    fs::remove_file(pc.dir.join("sys/class/hwmon/hwmon0/temp1_input")).unwrap();
    pc.tick(&mut c);
    assert_eq!(pc.pwm(), ("1".into(), "255".into()));
    for _ in 0..4 {
        pc.tick(&mut c);
    }
    assert!(matches!(c.fans[0].state, State::Back(_)));
    assert_eq!(pc.pwm(), ("5".into(), "100".into()));
}

#[test]
fn a_pc_that_insists_keeps_its_fan() {
    let pc = Pc::new();
    let mut c = pc.curve();
    pc.tick(&mut c);
    for _ in 0..3 {
        pc.set("hwmon1/pwm2_enable", "5");
        pc.tick(&mut c);
    }
    assert!(matches!(&c.fans[0].state, State::Back(w) if w.contains("keeps taking")));
    assert_eq!(pc.pwm().0, "5");
}

#[test]
fn a_missing_fan_is_waited_for_then_reported() {
    let pc = Pc::new();
    let mut c = Controller::new(pc.root.clone(), config::parse(&format!("fan=gone sensor={CPU} mode=fixed percent=50")).unwrap());
    for _ in 0..29 {
        pc.tick(&mut c);
    }
    assert_eq!(c.fans[0].state, State::Waiting);
    pc.tick(&mut c);
    assert!(matches!(c.fans[0].state, State::Back(_)));
}

#[test]
fn the_program_itself() {
    let pc = Pc::new();
    let rule = format!("fan={FAN} sensor={CPU} mode=curve points=40:30,60:50\n");
    // nothing that can't be controlled, isn't there or is too slow gets saved
    for bad in [rule.replace("fan2", "fan3"), rule.replace("fan2", "fan9"), rule.replace("temp1", "temp9"), rule.replace("40:30", "40:5")] {
        assert!(!pc.bin(&["apply"], &bad).0, "{bad}");
        assert!(!pc.root.rules().exists());
    }
    assert!(pc.bin(&["apply"], &rule).0 && pc.root.rules().exists());
    let (_, j, _) = pc.bin(&["status", "--json"], "");
    assert!(j.contains("\"mode\":\"curve\"") && j.contains("\"points\":[[40,30],[60,50]]") && j.contains("\"state\":\"stopped\""), "{j}");
    assert!(pc.bin(&["daemon"], "").0);             // stops after a few rounds, like a crash: nothing put back yet
    assert_eq!(pc.pwm().0, "1");
    assert!(pc.bin(&["status", "--json"], "").1.contains("\"state\":\"running\""));
    assert!(pc.bin(&["release"], "").0);
    assert_eq!(pc.pwm(), ("5".into(), "100".into()));
    assert!(pc.bin(&["auto"], "").0 && !pc.root.rules().exists());
    fs::create_dir_all(pc.root.rules().parent().unwrap()).unwrap();
    fs::write(pc.root.rules(), "nonsense").unwrap();
    assert!(!pc.bin(&["daemon"], "").0 && pc.pwm().0 == "5");
}

#[test]
fn a_pc_without_fans() {
    let pc = Pc::new();
    fs::remove_dir_all(pc.dir.join("sys")).unwrap();
    let (ok, out, _) = pc.bin(&[], "");
    assert!(ok && out.contains("doesn't let FutureOS New Dawn read its fans"));
    assert_eq!(status::json(&pc.root, &scan(&pc.root)), "{\"min\":25,\"fans\":[],\"temps\":[]}\n");
}
