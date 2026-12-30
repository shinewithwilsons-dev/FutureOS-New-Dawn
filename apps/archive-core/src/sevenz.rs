// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! 7z. The format and its packing come from the sevenz-rust2 package; the safety and the threads are ours.
use crate::dest::{bomb, clean, is_bomb, Dest};
use crate::pool::{cores, each};
use crate::report::{add, damaged, now, Fail, Kind, Named, Result, TOTAL};
use crate::tarx::{lzma_dict, lzma_threads};
use crate::walk::{Counted, Item, What};
use crate::zipr::Part;
use crate::Listed;
use sevenz_rust2::encoder_options::{AesEncoderOptions, EncoderOptions, Lzma2Options};
use sevenz_rust2::{Archive, ArchiveEntry, ArchiveWriter, BlockDecoder, EncoderConfiguration, EncoderMethod, Error, NtTime, Password, SourceReader};
use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufReader, BufWriter, Read, Write};
use std::os::unix::fs::FileExt;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};

/// Small files share a block, which packs much better; one block is unpacked by one core.
const BLOCK: u64 = 32 << 20;
const PIECE: u64 = 8 << 20;
const FOLDER: u32 = 0x10;
const UNIX: u32 = 0x8000;
const TICKS: i64 = 10_000_000;
const TO_1970: i64 = 11_644_473_600;

impl From<Error> for Fail {
    fn from(e: Error) -> Fail {
        let kind = match e {
            Error::Io(e, _) | Error::FileOpen(e, _) => return e.into(),
            Error::MaybeBadPassword(e) => { let f: Fail = e.into(); return if f.kind == Kind::Damaged { crate::crypt::wrong::<()>().unwrap_err() } else { f }; }
            Error::PasswordRequired => return crate::crypt::wrong::<()>().unwrap_err(),
            Error::UnsupportedCompressionMethod(_) | Error::Unsupported(_) | Error::ExternalUnsupported | Error::UnsupportedVersion { .. } => Kind::Unsupported,
            _ => Kind::Damaged,
        };
        Fail { kind, msg: format!("The 7z file can't be read ({e:?})") }
    }
}
fn back(f: Fail) -> Error { Error::Io(f.into(), "".into()) }

/// Opens the file only when its turn comes, and closes it right after.
struct Later<'a> { item: &'a Item, f: Option<io::Take<Counted>>, done: bool }
impl Read for Later<'_> {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        if self.done { return Ok(0); }
        if let What::Link(to) = &self.item.what { let n = to.len(); b[..n].copy_from_slice(to); self.done = true; return Ok(n); }
        if self.f.is_none() {
            now(&self.item.show());
            self.f = Some(Counted(File::open(&self.item.path).named(self.item.path.display())?).take(self.item.size));
        }
        let n = self.f.as_mut().unwrap().read(b)?;
        if n == 0 { self.f = None; self.done = true; }
        Ok(n)
    }
}

pub fn create(items: &[Item], file: File, level: u32, password: Option<&str>) -> Result<()> {
    let mut w = ArchiveWriter::new(BufWriter::with_capacity(1 << 20, file))?;
    let (dict, mut how) = (lzma_dict(level), Vec::new());
    if let Some(p) = password { how.push(EncoderConfiguration::new(EncoderMethod::AES256_SHA256).with_options(EncoderOptions::Aes(AesEncoderOptions::new(Password::new(p))))); }
    let mut o = Lzma2Options::from_level_mt(level, lzma_threads(dict as u64, PIECE) as u32, PIECE);
    o.set_dictionary_size(dict);
    how.push(EncoderConfiguration::new(EncoderMethod::LZMA2).with_options(EncoderOptions::Lzma2(o)));
    w.set_content_methods(how);
    w.set_encrypt_header(password.is_some());           // so the names are secret too
    let entry = |i: &Item| {
        let mut e = ArchiveEntry::new();
        e.name = i.show();
        e.is_directory = matches!(i.what, What::Dir);
        e.has_stream = !e.is_directory;
        e.has_last_modified_date = true;
        e.last_modified_date = NtTime::new((i.mtime.max(-TO_1970) + TO_1970) as u64 * TICKS as u64);
        e.has_windows_attributes = true;
        e.windows_attributes = i.mode << 16 | UNIX | if e.is_directory { FOLDER } else { 0x20 };
        e
    };
    let mut group: Vec<&Item> = Vec::new();
    let mut size = 0;
    let flush = |g: &mut Vec<&Item>, w: &mut ArchiveWriter<_>| -> Result<()> {
        if g.is_empty() { return Ok(()); }
        w.push_archive_entries(g.iter().map(|i| entry(i)).collect(), g.iter().map(|i| SourceReader::new(Later { item: i, f: None, done: false })).collect())?;
        g.clear();
        Ok(())
    };
    let mut empty = Vec::new();
    for i in items {
        if matches!(i.what, What::Dir) || (matches!(i.what, What::File) && i.size == 0) { empty.push(i); continue; }
        // With a password every block costs a slow key, so make them bigger.
        if size > 0 && size + i.size > if password.is_some() { BLOCK * 8 } else { BLOCK } { flush(&mut group, &mut w)?; size = 0; }
        group.push(i);
        size += i.size.max(1);
    }
    flush(&mut group, &mut w)?;
    for i in empty {
        let mut e = entry(i);
        // sevenz-rust2 0.20 writes this mark the wrong way round: set here means not set in the file.
        e.is_anti_item = true;
        w.push_archive_entry(e, None::<File>)?;
    }
    w.finish()?.flush()?;
    Ok(())
}

fn read_archive(f: &File, password: &Password) -> Result<Archive> {
    let mut r = BufReader::new(f.try_clone()?);
    Archive::read(&mut r, password).map_err(|e| {
        let f: Fail = e.into();
        // A wrong password on hidden names turns them into nonsense.
        if f.kind == Kind::Damaged && !password.is_empty() { crate::crypt::wrong::<()>().unwrap_err() } else { f }
    })
}

/// Puts folders and empty files after everything that has data. sevenz-rust2 0.20 takes the files of a block to be
/// next to each other, and would leave some out when a folder is listed in between (py7zr and 7-Zip do that).
fn line_up(a: &mut Archive) {
    let blocks = std::mem::take(&mut a.stream_map.file_block_index);
    let (full, empty): (Vec<_>, Vec<_>) = std::mem::take(&mut a.files).into_iter().zip(blocks).partition(|(f, b)| f.has_stream && b.is_some());
    let mut seen = vec![false; a.blocks.len()];
    for (n, (_, b)) in full.iter().enumerate() {
        let b = b.unwrap_or(0);
        if !std::mem::replace(&mut seen[b], true) { a.stream_map.block_first_file_index[b] = n; }
    }
    a.stream_map.file_block_index = full.iter().map(|x| x.1).chain(empty.iter().map(|_| None)).collect();
    a.files = full.into_iter().chain(empty).map(|x| x.0).collect();
}

fn locked(a: &Archive) -> bool { a.blocks.iter().any(|b| b.coders.iter().any(|c| c.encoder_method_id() == EncoderMethod::ID_AES256_SHA256)) }

pub fn list(f: &File, password: Option<&str>) -> Result<Vec<Listed>> {
    let a = read_archive(f, &password.map(Password::new).unwrap_or_default())?;
    let l = locked(&a);
    Ok(a.files.iter().filter(|e| !e.is_anti_item).map(|e| Listed { name: e.name.replace('\\', "/").into_bytes(), size: e.size, dir: e.is_directory, locked: l && !e.is_directory }).collect())
}

/// True if this block can be unpacked on many cores in little memory: plain LZMA2 with a fresh start every so
/// often. Only the few bytes in front of each part are read.
fn many_starts(f: &File, a: &Archive, block: usize) -> bool {
    let b = &a.blocks[block];
    if b.coders.len() != 1 || b.coders[0].encoder_method_id() != EncoderMethod::ID_LZMA2 { return false; }
    let Some(&first) = a.stream_map.block_first_pack_stream_index().get(block) else { return false };
    let (Some(&off), Some(&size)) = (a.stream_map.pack_stream_offsets().get(first), a.pack_sizes().get(first)) else { return false };
    let mut p = 32 + a.pack_pos() + off;
    let (end, mut plain, mut starts) = (p + size, 0u64, 0);
    loop {
        let mut h = [0; 5];
        if p >= end || f.read_at(&mut h, p).unwrap_or(0) == 0 { return false; }
        if h[0] == 0 { return starts > 1; }
        if h[0] >= 0xE0 || h[0] == 1 { starts += 1; plain = 0; }
        let two = |a: u8, b: u8| u16::from_be_bytes([a, b]) as u64 + 1;
        if h[0] >= 0x80 {
            plain += ((h[0] as u64 & 31) << 16) + two(h[1], h[2]);
            p += two(h[3], h[4]) + if h[0] >= 0xC0 { 6 } else { 5 };
        } else {
            plain += two(h[1], h[2]);
            p += two(h[1], h[2]) + 3;
        }
        if plain > 32 << 20 { return false; }
    }
}

pub fn extract(f: &File, dest: &Dest, password: Option<&str>, allow_bomb: bool) -> Result<()> {
    let password = password.map(Password::new).unwrap_or_default();
    let mut a = read_archive(f, &password)?;
    line_up(&mut a);
    let a = a;
    if password.is_empty() && locked(&a) { return crate::crypt::wrong(); }
    let mut places: Vec<Option<PathBuf>> = Vec::with_capacity(a.files.len());
    let mut last = HashMap::new();
    for (n, e) in a.files.iter().enumerate() {
        let p = clean(e.name.replace('\\', "/").as_bytes())?;
        if let Some(p) = &p { last.insert(p.clone(), n); }
        places.push(p);
    }
    let total = a.files.iter().fold(0u64, |t, e| t.saturating_add(e.size));
    let packed = f.metadata()?.len();
    if !allow_bomb && is_bomb(total, packed) { return bomb(total, packed, false); }
    dest.room_for(total)?;
    TOTAL.store(total, Relaxed);
    let base = a.files.as_ptr() as usize;
    let seen = AtomicUsize::new(0);
    let one = |e: &ArchiveEntry, r: &mut dyn Read| -> Result<()> {
        seen.fetch_add(1, Relaxed);
        // The package hands out the entry itself; its place in the list tells which one it is.
        let n = (e as *const _ as usize - base) / std::mem::size_of::<ArchiveEntry>();
        let mode = (e.has_windows_attributes && e.windows_attributes & UNIX != 0).then_some(e.windows_attributes >> 16);
        let mtime = e.has_last_modified_date.then(|| (u64::from(e.last_modified_date) as i64).div_euclid(TICKS) - TO_1970);
        let Some(p) = places[n].as_ref().filter(|p| last[*p] == n && !e.is_anti_item) else {
            if e.is_anti_item { dest.note(format!("Left out {}: it only says that this file should be deleted", e.name)); }
            add(io::copy(r, &mut io::sink())?);         // still has to be read: the next file depends on it
            return Ok(());
        };
        now(&e.name);
        if e.is_directory { return dest.dir(p, mode, mtime); }
        if mode.is_some_and(|m| m & 0o170000 == 0o120000) {
            if e.size > 4096 { return Err(damaged("A link is too long")); }
            let mut to = Vec::new();
            r.read_to_end(&mut to)?;
            dest.link(p, to, mtime.unwrap_or(0));
            return Ok(());
        }
        let mut o = dest.file(p)?;
        let (mut b, mut n) = (vec![0; 128 << 10], 0);
        loop {
            crate::report::check_cancel()?;
            let k = r.read(&mut b)?;
            if k == 0 { break; }
            o.file.write_all(&b[..k]).named(p.display())?;
            n += k as u64;
            add(k as u64);
        }
        if n != e.size { return Err(damaged(format!("{}: the contents are damaged", p.display()))); }
        o.finish(mode, mtime)
    };
    let block = |n: usize, threads: u32| -> Result<()> {
        let mut r = BufReader::with_capacity(128 << 10, Whole(Part { f, at: 0, left: packed }, packed));
        BlockDecoder::new(threads, n, &a, &password, &mut r).for_each_entries(&mut |e, r| one(e, r).map(|_| true).map_err(back))?;
        Ok(())
    };
    let (small, big): (Vec<_>, Vec<_>) = (0..a.blocks.len()).partition(|&n| a.blocks[n].get_unpack_size() <= BLOCK * 2);
    each(cores(), small, |n| block(n, 1))?;
    for n in big { block(n, if many_starts(f, &a, n) { cores() as u32 } else { 1 })?; }
    for (n, e) in a.files.iter().enumerate() {
        if a.stream_map.file_block_index[n].is_none() { one(e, &mut io::empty())?; }
    }
    // Never say "done" when something was left out.
    if seen.load(Relaxed) != a.files.len() { return Err(damaged("Not every file in the archive could be read")); }
    Ok(())
}

/// A Part that can seek, because the 7z package jumps to its block. Each core has its own.
struct Whole<'a>(Part<'a>, u64);
impl Read for Whole<'_> { fn read(&mut self, b: &mut [u8]) -> io::Result<usize> { if self.0.left == 0 { Ok(0) } else { self.0.read(b) } } }
impl io::Seek for Whole<'_> {
    fn seek(&mut self, p: io::SeekFrom) -> io::Result<u64> {
        let at = match p {
            io::SeekFrom::Start(n) => Some(n),
            io::SeekFrom::End(n) => self.1.checked_add_signed(n),
            io::SeekFrom::Current(n) => self.0.at.checked_add_signed(n),
        }.ok_or(io::ErrorKind::InvalidInput)?;
        self.0.at = at;
        self.0.left = self.1.saturating_sub(at);
        Ok(at)
    }
}
