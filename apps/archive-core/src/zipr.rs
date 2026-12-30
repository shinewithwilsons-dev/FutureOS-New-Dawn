// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Reads zip files, many entries at a time. Everything the file says about itself is checked first.
use crate::crypt::{salt_len, AesReader, OldReader};
use crate::dest::{bomb, clean, is_bomb, Dest};
use crate::pool::{cores, each};
use crate::report::{add, check_cancel, damaged, fail, now, Kind, Named, Result, TOTAL};
use crate::sys::from_local_time;
use crate::zipw::BIG;
use crate::Listed;
use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufReader, Read, Write};
use std::os::unix::fs::FileExt;
use std::path::PathBuf;
use std::sync::atomic::Ordering::Relaxed;

pub struct Entry {
    pub name: Vec<u8>, pub size: u64, pub packed: u64, pub dir: bool, pub locked: bool,
    offset: u64, method: u16, flags: u16, crc: u32, mode: u32, mtime: i64, aes: Option<(u16, u8)>, check: u8,
}

fn u16(b: &[u8], at: usize) -> u16 { u16::from_le_bytes([b[at], b[at + 1]]) }
fn u32(b: &[u8], at: usize) -> u32 { u32::from_le_bytes(b[at..at + 4].try_into().unwrap()) }
fn u64(b: &[u8], at: usize) -> u64 { u64::from_le_bytes(b[at..at + 8].try_into().unwrap()) }

fn broken() -> crate::report::Fail { damaged("This is not a zip file, or it is damaged") }

/// Names in old zips are in the alphabet of the first PCs.
fn old_name(b: &[u8]) -> Vec<u8> {
    const HIGH: &str = "ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥₧ƒáíóúñÑªº¿⌐¬½¼¡«»░▒▓│┤╡╢╖╕╣║╗╝╜╛┐└┴┬├─┼╞╟╚╔╩╦╠═╬╧╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀αßΓπΣσµτΦΘΩδ∞φε∩≡±≥≤⌠⌡÷≈°∙·√ⁿ²■\u{a0}";
    let high: Vec<char> = HIGH.chars().collect();
    b.iter().map(|&c| if c < 128 { c as char } else { high[c as usize - 128] }).collect::<String>().into_bytes()
}

pub fn read_list(f: &File) -> Result<Vec<Entry>> {
    let len = f.metadata()?.len();
    let tail = len.min(65557);
    let mut b = vec![0; tail as usize];
    f.read_exact_at(&mut b, len - tail)?;
    let at = (0..b.len().saturating_sub(21)).rev()
        .find(|&i| &b[i..i + 4] == b"PK\x05\x06" && i + 22 + u16(&b, i + 20) as usize <= b.len()).ok_or_else(broken)?;
    let end = len - tail + at as u64;
    let (mut count, mut size, mut start) = (u16(&b, at + 10) as u64, u32(&b, at + 12) as u64, u32(&b, at + 16) as u64);
    let mut list_end = end;
    if let Some(l) = end.checked_sub(20) {
        let mut loc = [0; 20];
        f.read_exact_at(&mut loc, l)?;
        if &loc[..4] == b"PK\x06\x07" {
            let mut z = [0; 56];
            // Where it says, or right before the locator if something was put in front of the zip.
            let mut found = None;
            for p in [Some(u64(&loc, 8)), l.checked_sub(56)].into_iter().flatten() {
                if p < l && f.read_exact_at(&mut z, p).is_ok() && &z[..4] == b"PK\x06\x06" { found = Some(p); break; }
            }
            let p = found.ok_or_else(broken)?;
            (count, size, start) = (u64(&z, 32), u64(&z, 40), u64(&z, 48));
            list_end = p;
        }
    }
    // A program may be stuck in front of the zip (self-extracting files); then all places move along.
    let real = list_end.checked_sub(size).ok_or_else(broken)?;
    let shift = real.checked_sub(start).ok_or_else(broken)?;
    let mut b = vec![0; usize::try_from(size).map_err(|_| broken())?];
    f.read_exact_at(&mut b, real)?;
    let (mut v, mut at) = (Vec::new(), 0);
    while at < b.len() {
        if b.len() - at < 46 || &b[at..at + 4] != b"PK\x01\x02" { return Err(broken()); }
        let h = &b[at..];
        let (n, x, c) = (u16(h, 28) as usize, u16(h, 30) as usize, u16(h, 32) as usize);
        if h.len() < 46 + n + x + c { return Err(broken()); }
        let flags = u16(h, 8);
        let mut e = Entry {
            name: h[46..46 + n].to_vec(), size: u32(h, 24) as u64, packed: u32(h, 20) as u64, dir: false, locked: flags & 1 != 0,
            offset: u32(h, 42) as u64, method: u16(h, 10), flags, crc: u32(h, 16), mode: 0, mtime: 0, aes: None,
            check: if flags & 8 != 0 { h[13] } else { h[19] },
        };
        let (t, d) = (u16(h, 12) as u32, u16(h, 14) as u32);
        e.mtime = from_local_time(1980 + (d >> 9) as i32, (d >> 5 & 15).max(1), (d & 31).max(1), t >> 11, t >> 5 & 63, (t & 31) * 2);
        let mut ex = &h[46 + n..46 + n + x];
        while ex.len() >= 4 {
            let (id, l) = (u16(ex, 0), u16(ex, 2) as usize);
            if ex.len() < 4 + l { break; }
            let d = &ex[4..4 + l];
            match id {
                1 => {
                    let mut d = d;
                    for (field, small) in [(&mut e.size, u32(h, 24)), (&mut e.packed, u32(h, 20)), (&mut e.offset, u32(h, 42))] {
                        if small as u64 == BIG {
                            if d.len() < 8 { return Err(broken()); }
                            *field = u64(d, 0);
                            d = &d[8..];
                        }
                    }
                }
                0x5455 if l >= 5 && d[0] & 1 != 0 => e.mtime = u32(d, 1) as i32 as i64,
                0x9901 if l >= 7 => e.aes = Some((u16(d, 5), d[4])),
                _ => {}
            }
            ex = &ex[4 + l..];
        }
        if flags & 0x800 == 0 && !e.name.is_ascii() { e.name = old_name(&e.name); }
        let host = h[5];
        // Some old Windows programs write folders the Windows way.
        if host == 0 && !e.name.contains(&b'/') { for c in &mut e.name { if *c == b'\\' { *c = b'/'; } } }
        if host == 3 { e.mode = u32(h, 38) >> 16; }
        e.dir = e.name.ends_with(b"/");
        e.offset = e.offset.checked_add(shift).filter(|o| *o < real).ok_or_else(broken)?;
        v.push(e);
        at += 46 + n + x + c;
    }
    if v.len() as u64 != count && count != 0xFFFF && v.len() as u64 % 65536 != count { return Err(broken()); }
    Ok(v)
}

pub fn list(f: &File) -> Result<Vec<Listed>> {
    Ok(read_list(f)?.into_iter().map(|e| Listed { name: e.name, size: e.size, dir: e.dir, locked: e.locked }).collect())
}

/// Part of a file, read without moving its position, so many threads can share it.
pub struct Part<'a> { pub f: &'a File, pub at: u64, pub left: u64 }
impl Read for Part<'_> {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        check_cancel()?;
        let most = b.len().min(self.left.min(1 << 30) as usize);
        let n = self.f.read_at(&mut b[..most], self.at)?;
        if n == 0 && most > 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }
        self.at += n as u64;
        self.left -= n as u64;
        Ok(n)
    }
}

fn method_name(m: u16) -> String { match m { 9 => "Deflate64".into(), 98 => "PPMd".into(), m => format!("number {m}") } }

/// Unpacks one entry into `out`, and checks size, checksum and password.
fn unpack(f: &File, e: &Entry, password: Option<&[u8]>, out: &mut dyn Write) -> Result<()> {
    let mut h = [0; 30];
    f.read_exact_at(&mut h, e.offset)?;
    if &h[..4] != b"PK\x03\x04" { return Err(broken()); }
    if e.flags & 0x2040 != 0 { return fail(Kind::Unsupported, "This zip uses a kind of encryption that Future Archive doesn't know"); }
    let raw = Part { f, at: e.offset + 30 + u16(&h, 26) as u64 + u16(&h, 28) as u64, left: e.packed };
    let (mut method, mut check_crc, mut packed) = (e.method, true, e.packed);
    let raw: Box<dyn Read> = if !e.locked { Box::new(raw) }
    else if method == 99 {
        let Some((m, strength)) = e.aes else { return Err(broken()) };
        method = m;
        check_crc = e.crc != 0;
        packed = packed.saturating_sub(salt_len(strength).unwrap_or(0) as u64 + 12);
        Box::new(AesReader::new(BufReader::with_capacity(64 << 10, raw), e.packed, strength, password)?)
    } else {
        packed = packed.saturating_sub(12);
        Box::new(OldReader::new(raw, e.check, password)?)
    };
    let mut raw = BufReader::with_capacity(64 << 10, raw);
    let bad = |x: crate::report::Fail| if e.locked && e.method != 99 && x.kind == Kind::Damaged { crate::crypt::wrong::<()>().unwrap_err() } else { x };
    let mut run = |r: &mut dyn Read| -> Result<()> {
        let (mut b, mut n, mut crc) = (vec![0; 128 << 10], 0u64, crc32fast::Hasher::new());
        loop {
            let k = r.read(&mut b)?;
            if k == 0 { break; }
            n += k as u64;
            if n > e.size { return Err(damaged("It holds more than it says")); }
            crc.update(&b[..k]);
            out.write_all(&b[..k])?;
            add(k as u64);
        }
        if n != e.size || (check_crc && crc.finalize() != e.crc) { return Err(damaged("The contents are damaged")); }
        Ok(())
    };
    match method {
        0 => { if packed != e.size { return Err(broken()); } run(&mut raw) }
        8 => run(&mut flate2::bufread::DeflateDecoder::new(&mut raw)),
        12 => run(&mut bzip2::bufread::BzDecoder::new(&mut raw)),
        14 => {
            let mut p = [0; 9];
            raw.read_exact(&mut p)?;
            if u16(&p, 2) != 5 { return Err(bad(broken())); }
            // The dictionary never needs to be bigger than the file itself.
            let dict = (u32(&p, 5) as u64).min(e.size.max(4096)) as u32;
            run(&mut lzma_rust2::LzmaReader::new_with_props(&mut raw, e.size, p[4], dict, None).map_err(|x| bad(x.into()))?)
        }
        93 => run(&mut zstd::stream::read::Decoder::with_buffer(&mut raw)?),
        95 => run(&mut lzma_rust2::XzReader::new(&mut raw, false)),
        m => return fail(Kind::Unsupported, format!("This zip is packed in a way that Future Archive doesn't know ({})", method_name(m))),
    }.map_err(bad)?;
    // Read to the end: only then has the password check covered everything.
    io::copy(&mut raw, &mut io::sink())?;
    Ok(())
}

pub fn extract(f: &File, dest: &Dest, password: Option<&[u8]>, allow_bomb: bool) -> Result<()> {
    let list = read_list(f)?;
    let mut last: HashMap<PathBuf, usize> = HashMap::new();
    let mut places = Vec::with_capacity(list.len());
    for (n, e) in list.iter().enumerate() {
        let p = clean(&e.name)?;                       // every name, before anything is written
        if let Some(p) = &p { last.insert(p.clone(), n); }
        places.push(p);
    }
    // A known trick lets many entries share the same data. An honest zip never does.
    let mut order: Vec<usize> = (0..list.len()).collect();
    order.sort_by_key(|&n| list[n].offset);
    let size = f.metadata()?.len();
    for (k, &n) in order.iter().enumerate() {
        let next = order.get(k + 1).map_or(size, |&m| list[m].offset);
        if list[n].offset.checked_add(30).and_then(|x| x.checked_add(list[n].packed)).is_none_or(|x| x > next) {
            return fail(Kind::Unsafe, "Blocked unsafe archive: its files overlap each other");
        }
    }
    let total = list.iter().fold(0u64, |a, e| a.saturating_add(e.size));
    if !allow_bomb && is_bomb(total, size) { return bomb(total, size, false); }
    dest.room_for(total)?;
    TOTAL.store(total, Relaxed);
    let mut files = Vec::new();
    for n in order {
        let (e, Some(p)) = (&list[n], &places[n]) else { continue };
        if last[p] != n { add(e.size); continue; }     // the same name again later: the last one counts
        let mode = (e.mode != 0).then_some(e.mode);
        if e.dir { dest.dir(p, mode, Some(e.mtime))?; } else { files.push((e, p, mode)); }
    }
    each(cores(), files, |(e, p, mode)| {
        now(&p.to_string_lossy());
        if e.mode & 0o170000 == 0o120000 {
            if e.size > 4096 { return Err(broken()); }
            let mut to = Vec::new();
            unpack(f, e, password, &mut to).named(p.display())?;
            dest.link(p, to, e.mtime);
            return Ok(());
        }
        let mut o = dest.file(p)?;
        unpack(f, e, password, &mut o.file).named(p.display())?;
        o.finish(mode, Some(e.mtime))
    })
}
