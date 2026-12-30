// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Files on the clipboard, read directly from the desktop, so the window does not need the focus first.
use super::logic::{address, clipboard_files, Clip};
use std::io::Read;
use std::path::Path;
use std::time::Duration;

const FILES: &str = "text/uri-list";
const CUT: &str = "application/x-kde-cutselection";

pub fn read() -> Result<Option<Clip>, String> {
    if std::env::var_os("WAYLAND_DISPLAY").is_some() { wayland() } else { x11() }
}

fn wayland() -> Result<Option<Clip>, String> {
    use wl_clipboard_rs::paste::{get_contents, get_mime_types, ClipboardType::Regular, Error, MimeType, Seat::Unspecified};
    let types = match get_mime_types(Regular, Unspecified) {
        Ok(t) => t,
        Err(Error::ClipboardEmpty | Error::NoMimeType) => return Ok(None),
        Err(e) => return Err(e.to_string()),
    };
    let get = |t: &str| -> Result<Vec<u8>, String> {
        let mut v = Vec::new();
        if types.contains(t) { get_contents(Regular, Unspecified, MimeType::Specific(t)).map_err(|e| e.to_string())?.0.read_to_end(&mut v).map_err(|e| e.to_string())?; }
        Ok(v)
    };
    if !types.contains(FILES) { return Ok(None); }
    Ok(Some(clipboard_files(&get(FILES)?, &get(CUT)?)))
}

fn x11() -> Result<Option<Clip>, String> {
    let c = x11_clipboard::Clipboard::new().map_err(|e| e.to_string())?;
    let get = |t: &str| {
        let kind = c.getter.get_atom(t).ok()?;
        c.load(c.getter.atoms.clipboard, kind, c.getter.atoms.property, Duration::from_secs(3)).ok()
    };
    Ok(get(FILES).filter(|f| !f.is_empty()).map(|f| clipboard_files(&f, &get(CUT).unwrap_or_default())))
}

/// Something cut has been moved to this folder. The clipboard still names the old place, where nothing is left.
/// It gets the new place instead: Plasma never leaves the clipboard empty, and would bring the old one back.
/// Anything copied since then stays.
pub fn moved(was: &Clip, folder: &Path) {
    if read().ok().flatten().as_ref() != Some(was) { return; }
    let now: Vec<_> = was.files.iter().filter_map(|f| f.file_name()).map(|n| folder.join(n)).filter(|p| p.symlink_metadata().is_ok()).collect();
    if std::env::var_os("WAYLAND_DISPLAY").is_some() {
        use wl_clipboard_rs::copy::{MimeSource, MimeType, Options, Source};
        let list: String = now.iter().map(|p| address(p) + "\r\n").collect();
        // Offered for as long as this window is open; the clipboard's own history takes it over at once.
        let _ = Options::new().copy_multi(vec![MimeSource { source: Source::Bytes(list.into_bytes().into()), mime_type: MimeType::Specific(FILES.into()) }]);
    } else if let Ok(c) = x11_clipboard::Clipboard::new() {
        use x11rb::protocol::xproto::ConnectionExt;
        if let Ok(done) = c.getter.connection.set_selection_owner(0u32, c.getter.atoms.clipboard, 0u32) { let _ = done.check(); }
    }
}
