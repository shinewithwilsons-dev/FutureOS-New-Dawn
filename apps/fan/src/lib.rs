// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Future Fan: fans and temperatures of this PC. Only the standard library, so there is little to go wrong in a root service.
pub mod config;
pub mod control;
pub mod hwmon;
pub mod status;

use std::path::{Path, PathBuf};

/// Where /sys, /etc and /run are looked for. Tests point it at a made-up PC.
#[derive(Clone, Debug)]
pub struct Root(pub PathBuf);

impl Root {
    pub fn from_env() -> Root {
        Root(std::env::var_os("FUTURE_FAN_ROOT").map_or_else(|| PathBuf::from("/"), PathBuf::from))
    }
    pub fn real(&self) -> bool {
        self.0 == Path::new("/")
    }
    pub fn hwmon(&self) -> PathBuf {
        self.0.join("sys/class/hwmon")
    }
    pub fn rules(&self) -> PathBuf {
        self.0.join("etc/future-fan/fans.conf")
    }
    pub fn run(&self) -> PathBuf {
        self.0.join("run/future-fan")
    }
}

/// Write a whole file or leave the old one: never half of it.
pub fn write_whole(path: &Path, text: &str) -> std::io::Result<()> {
    let dir = path.parent().unwrap_or(Path::new("/"));
    std::fs::create_dir_all(dir)?;
    let tmp = path.with_extension("new");
    std::fs::write(&tmp, text)?;
    std::fs::rename(&tmp, path)
}
