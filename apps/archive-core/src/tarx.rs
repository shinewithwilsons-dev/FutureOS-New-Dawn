// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! tar, tar.gz, tar.bz2, tar.xz and tar.zst.
use crate::dest::{bomb, clean, is_bomb, Dest};
use crate::pool::{cores, ordered, Pieces};
use crate::report::{add, check_cancel, damaged, fail, now, Kind, Named, Result, DONE, TOTAL};
use crate::squeeze::{deflate, PIECE};
use crate::walk::{Counted, Item, What};
use crate::zipw::read_small;
use crate::{Fmt, Listed};
use lzma_rust2::{XzOptions, XzReader, XzReaderMt, XzWriterMt};
use std::collections::HashMap;
use std::ffi::OsStr;
use std::fs::File;
use std::hash::{DefaultHasher, Hash, Hasher};
use std::io::{self, BufReader, BufWriter, Read, Seek, Write};
use std::num::NonZeroU64;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::FileExt;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::sync::mpsc::{sync_channel, Receiver};
use std::sync::Arc;

/// Packing with xz and 7z takes much memory for every core, so use fewer when there is little free.
pub fn lzma_threads(dict: u64, piece: u64) -> usize {
    let one = dict * 11 + piece * 3;
    cores().min((crate::sys::free_memory() / 2 / one) as usize).max(1)
}
pub fn lzma_dict(level: u32) -> u32 { if level >= 7 { 8 << 20 } else { lzma_rust2::LzmaOptions::with_preset(level).dict_size.min(4 << 20) } }

// ---------------------------------------------------------------------------------------- making

fn build(items: &[Item], out: impl Write) -> Result<()> {
    let mut tar = tar::Builder::new(out);
    let mut seen: HashMap<(u64, u64), usize> = HashMap::new();
    let read = |n: usize| -> Result<(usize, Option<Vec<u8>>)> {
        let i = &items[n];
        Ok((n, if matches!(i.what, What::File) && i.size <= PIECE as u64 { Some(read_small(i)?) } else { None }))
    };
    ordered(cores().min(4), (0..items.len()).map(Ok), read, |(n, small)| {
        let i = &items[n];
        now(&i.show());
        let mut h = tar::Header::new_gnu();
        h.set_mode(i.mode & 0o7777);
        h.set_mtime(i.mtime.max(0) as u64);
        h.set_size(0);
        use std::os::unix::fs::MetadataExt;
        if let Ok(m) = i.path.symlink_metadata() { h.set_uid(m.uid() as u64); h.set_gid(m.gid() as u64); }
        let name = |b: &[u8]| PathBuf::from(OsStr::from_bytes(b));
        match &i.what {
            What::Dir => { let mut d = i.name.clone(); d.push(b'/'); h.set_entry_type(tar::EntryType::Directory); tar.append_data(&mut h, name(&d), io::empty())?; }
            What::Link(to) => { h.set_entry_type(tar::EntryType::Symlink); tar.append_link(&mut h, name(&i.name), name(to))?; }
            What::File => {
                if i.links > 1 {
                    if let Some(&first) = seen.get(&i.id) {
                        h.set_entry_type(tar::EntryType::Link);
                        tar.append_link(&mut h, name(&i.name), name(&items[first].name))?;
                        add(i.size);
                        return Ok(());
                    }
                    seen.insert(i.id, n);
                }
                h.set_entry_type(tar::EntryType::Regular);
                match small {
                    Some(b) => { h.set_size(b.len() as u64); tar.append_data(&mut h, name(&i.name), &b[..])?; add(b.len() as u64); }
                    None => {
                        h.set_size(i.size);
                        let f = File::open(&i.path).named(i.path.display())?;
                        // tar needs exactly the size it was told: fill up a file that got shorter in the meantime.
                        let mut r = Counted(f).chain(io::repeat(0)).take(i.size);
                        tar.append_data(&mut h, name(&i.name), &mut r)?;
                    }
                }
            }
        }
        Ok(())
    })?;
    tar.into_inner()?;
    Ok(())
}

/// Packs equal pieces on all cores and writes them one after the other.
fn in_pieces(items: &[Item], out: &mut (impl Write + Send), piece: usize,
        pack: impl Fn((Vec<u8>, bool)) -> Result<Vec<u8>> + Sync + Send) -> Result<()> {
    let (tx, rx) = sync_channel(2);
    std::thread::scope(|s| {
        let packer = s.spawn(move || ordered(cores(), rx.into_iter(), pack, |d| Ok(out.write_all(&d)?)));
        let mut p = Pieces::new(tx, piece);
        let made = build(items, &mut p).and_then(|_| Ok(p.finish()?));
        // If packing stopped, that is the reason; the other one only noticed.
        packer.join().expect("the packer never panics").and(made)
    })
}

pub fn create(items: &[Item], file: File, fmt: Fmt, level: u32) -> Result<()> {
    let mut out = BufWriter::with_capacity(1 << 20, file);
    match fmt {
        Fmt::Gz => {
            out.write_all(&[0x1f, 0x8b, 8, 0, 0, 0, 0, 0, 0, 3])?;
            let sum = std::sync::Mutex::new((crc32fast::Hasher::new(), 0u32));
            let (tx, rx) = sync_channel(2);
            let o = &mut out;
            std::thread::scope(|s| {
                let sum = &sum;
                let packer = s.spawn(move || ordered(cores(), rx.into_iter(), |(b, last): (Vec<u8>, bool)| {
                    let mut c = crc32fast::Hasher::new();
                    c.update(&b);
                    Ok((deflate(&b, last, level)?, c, b.len() as u32))
                }, |(d, c, n)| {
                    let mut s = sum.lock().unwrap();
                    s.0.combine(&c);
                    s.1 = s.1.wrapping_add(n);
                    Ok(o.write_all(&d)?)
                }));
                let mut p = Pieces::new(tx, PIECE);
                let made = build(items, &mut p).and_then(|_| Ok(p.finish()?));
                packer.join().expect("the packer never panics").and(made)
            })?;
            let (c, n) = sum.into_inner().unwrap();
            out.write_all(&c.finalize().to_le_bytes())?;
            out.write_all(&n.to_le_bytes())?;
        }
        // Several bzip2 files after each other are one bzip2 file.
        Fmt::Bz2 => in_pieces(items, &mut out, 900_000, |(b, _)| {
            if b.is_empty() { return Ok(Vec::new()); }
            let mut e = bzip2::write::BzEncoder::new(Vec::with_capacity(b.len() / 2), bzip2::Compression::new(level.max(1)));
            e.write_all(&b)?;
            Ok(e.finish()?)
        })?,
        Fmt::Xz => {
            let (mut o, dict, piece) = (XzOptions::with_preset(level), lzma_dict(level), 8u64 << 20);
            o.lzma_options.dict_size = dict;
            o.set_block_size(NonZeroU64::new(piece));
            let mut w = XzWriterMt::new(&mut out, o, lzma_threads(dict as u64, piece) as u32)?;
            build(items, &mut w)?;
            w.finish()?;
        }
        Fmt::Zst => {
            let mut w = zstd::Encoder::new(&mut out, [1, 1, 2, 3, 3, 5, 6, 9, 12, 16][level.min(9) as usize])?;
            w.multithread(cores() as u32)?;
            w.include_checksum(true)?;
            build(items, &mut w)?;
            w.finish()?;
        }
        _ => build(items, &mut out)?,
    }
    out.flush()?;
    Ok(())
}

// --------------------------------------------------------------------------------------- reading

/// Counts what was read of the packed file.
struct Eaten<R> { inner: R, n: Arc<AtomicU64> }
impl<R: Read> Read for Eaten<R> {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        check_cancel()?;
        let n = self.inner.read(b)?;
        self.n.fetch_add(n as u64, Relaxed);
        Ok(n)
    }
}
impl<R: Seek> Seek for Eaten<R> { fn seek(&mut self, p: io::SeekFrom) -> io::Result<u64> { self.inner.seek(p) } }

/// The biggest block in an .xz file, from the lists at the end of each stream. None if there is anything odd.
/// Many blocks can be unpacked at the same time, but each must fit in memory.
fn xz_biggest_block(f: &File) -> Option<(usize, u64)> {
    let (mut end, mut count, mut most) = (f.metadata().ok()?.len(), 0, 0);
    while end > 0 {
        let mut foot = [0; 12];
        f.read_exact_at(&mut foot, end.checked_sub(12)?).ok()?;
        if foot == [0; 12] || &foot[10..] != b"YZ" { return None; }
        let size = (u32::from_le_bytes(foot[4..8].try_into().ok()?) as u64 + 1) * 4;
        if size > 16 << 20 { return None; }
        let mut ix = vec![0; size as usize];
        let start = end.checked_sub(12 + size)?;
        f.read_exact_at(&mut ix, start).ok()?;
        let mut at = 1;
        let mut num = || -> Option<u64> {
            let (mut v, mut s) = (0u64, 0);
            loop {
                let b = *ix.get(at)?;
                at += 1;
                v |= ((b & 127) as u64) << s;
                if b < 128 { return Some(v); }
                s += 7;
                if s > 56 { return None; }
            }
        };
        let mut blocks = 0u64;
        for _ in 0..num()? {
            let (packed, plain) = (num()?, num()?);
            blocks = blocks.checked_add(packed.checked_next_multiple_of(4)?)?;
            most = most.max(packed).max(plain);
            count += 1;
        }
        end = start.checked_sub(blocks)?.checked_sub(12)?;
    }
    Some((count, most))
}

fn open(f: &File, fmt: Fmt, eaten: &Arc<AtomicU64>) -> Result<Box<dyn Read + Send>> {
    let own = || -> Result<_> { let mut g = f.try_clone()?; g.rewind()?; Ok(Eaten { inner: g, n: eaten.clone() }) };
    let raw = || -> Result<_> { Ok(BufReader::with_capacity(256 << 10, own()?)) };
    Ok(match fmt {
        Fmt::Gz => Box::new(flate2::bufread::MultiGzDecoder::new(raw()?)),
        Fmt::Bz2 => Box::new(bzip2::bufread::MultiBzDecoder::new(raw()?)),
        Fmt::Zst => Box::new(zstd::Decoder::with_buffer(raw()?)?),
        Fmt::Xz => match xz_biggest_block(f) {
            Some((n, most)) if n > 1 && most <= 32 << 20 => {
                let threads = cores().min((crate::sys::free_memory() / 2 / (most * 3).max(1)) as usize).max(1);
                // It opens with a look at the end; that is no progress yet.
                let r = XzReaderMt::new(own()?, true, threads as u32)?;
                eaten.store(0, Relaxed);
                Box::new(r)
            }
            _ => Box::new(XzReader::new(raw()?, true)),
        },
        _ => Box::new(raw()?),
    })
}

/// Unpacks on a thread of its own, so that the disk is written meanwhile.
struct Ahead { rx: Receiver<io::Result<Vec<u8>>>, now: Vec<u8>, at: usize }
impl Ahead {
    fn new(mut r: Box<dyn Read + Send>) -> Ahead {
        let (tx, rx) = sync_channel(8);
        std::thread::spawn(move || loop {
            let mut b = vec![0; 256 << 10];
            let mut n = 0;
            let end = loop {
                match r.read(&mut b[n..]) {
                    Ok(0) => break Some(None),
                    Ok(k) => { n += k; if n == b.len() { break None; } }
                    Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
                    Err(e) => break Some(Some(e)),
                }
            };
            b.truncate(n);
            if n > 0 && tx.send(Ok(b)).is_err() { return; }
            match end { None => {} Some(None) => return, Some(Some(e)) => { let _ = tx.send(Err(e)); return; } }
        });
        Ahead { rx, now: Vec::new(), at: 0 }
    }
}
impl Read for Ahead {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        if self.at == self.now.len() {
            match self.rx.recv() { Ok(r) => { self.now = r?; self.at = 0; } Err(_) => return Ok(0) }
        }
        let n = b.len().min(self.now.len() - self.at);
        b[..n].copy_from_slice(&self.now[self.at..self.at + n]);
        self.at += n;
        Ok(n)
    }
}

/// Newer ways to say "this file has holes" that the tar package does not read. Python does, so leave it to Python.
fn odd<R: Read>(e: &mut tar::Entry<R>) -> Result<bool> {
    Ok(match e.pax_extensions()? { Some(x) => x.flatten().any(|x| x.key_bytes().starts_with(b"GNU.sparse.")), None => false })
}

pub fn list(f: &File, fmt: Fmt) -> Result<Vec<Listed>> {
    let eaten = Arc::new(AtomicU64::new(0));
    TOTAL.store(f.metadata()?.len(), Relaxed);
    let mut tar = tar::Archive::new(Ahead::new(open(f, fmt, &eaten)?));
    let mut v = Vec::new();
    for e in tar.entries()? {
        let mut e = e?;
        check_cancel()?;
        DONE.store(eaten.load(Relaxed), Relaxed);
        if odd(&mut e)? { return fail(Kind::Unsupported, "This tar has files with holes in a newer way"); }
        v.push(Listed { name: e.path_bytes().into_owned(), size: e.size(), dir: e.header().entry_type().is_dir(), locked: false });
    }
    Ok(v)
}

type Small = (PathBuf, Vec<u8>, Option<u32>, Option<i64>);

pub fn extract(f: &File, fmt: Fmt, dest: &Dest, allow_bomb: bool) -> Result<()> {
    let packed = f.metadata()?.len();
    TOTAL.store(packed, Relaxed);
    let eaten = Arc::new(AtomicU64::new(0));
    let mut tar = tar::Archive::new(Ahead::new(open(f, fmt, &eaten)?));
    let hands = cores().min(4);
    std::thread::scope(|s| {
        let mut to = Vec::new();
        let mut writers = Vec::new();
        for _ in 0..hands {
            let (tx, rx) = sync_channel::<Small>(8);
            to.push(tx);
            writers.push(s.spawn(move || -> Result<()> {
                for (p, b, mode, mtime) in rx {
                    let mut o = dest.file(&p)?;
                    o.file.write_all(&b).named(p.display())?;
                    o.finish(mode, mtime)?;
                }
                Ok(())
            }));
        }
        // A file that comes twice always goes to the same writer, so the last one wins.
        let hand = |p: &PathBuf| { let mut h = DefaultHasher::new(); p.hash(&mut h); h.finish() as usize % hands };
        let mut run = || -> Result<()> {
            let mut out = 0u64;
            for e in tar.entries()? {
                check_cancel()?;
                let mut e = e?;
                let at = eaten.load(Relaxed);
                DONE.store(at, Relaxed);
                let Some(p) = clean(&e.path_bytes())? else { continue };
                if odd(&mut e)? { return fail(Kind::Unsupported, "This tar has files with holes in a newer way"); }
                now(&p.to_string_lossy());
                let t = e.header().entry_type();
                let (mode, mtime) = (e.header().mode().ok(), e.header().mtime().ok().map(|t| t as i64));
                let size = e.size();
                if t.is_dir() { dest.dir(&p, mode, mtime)?; }
                else if t.is_symlink() { dest.link(&p, e.link_name_bytes().map(|b| b.into_owned()).unwrap_or_default(), mtime.unwrap_or(0)); }
                else if t.is_hard_link() {
                    let Some(l) = clean(&e.link_name_bytes().unwrap_or_default())? else { return Err(damaged("A copy of nothing")) };
                    dest.hard_link(&p, l);
                }
                else if t.is_block_special() || t.is_character_special() || t.is_fifo() { dest.note(format!("Left out {}: it is a device, not a file", p.display())); }
                else if t.is_file() || t.is_contiguous() || t.is_gnu_sparse() {
                    out = out.saturating_add(size);
                    if size <= 256 << 10 {
                        let mut b = Vec::with_capacity(size as usize);
                        e.read_to_end(&mut b).named(p.display())?;
                        if b.len() as u64 != size { return Err(damaged("The archive ends too early")); }
                        let h = hand(&p);
                        if to[h].send((p, b, mode, mtime)).is_err() { return Ok(()); }       // that writer has the reason
                    } else {
                        // Wait for earlier small files of this name; there are none in an honest archive.
                        let mut o = dest.file(&p)?;
                        let (mut b, mut n) = (vec![0; 256 << 10], 0u64);
                        loop {
                            check_cancel()?;
                            let k = e.read(&mut b).named(p.display())?;
                            if k == 0 { break; }
                            o.file.write_all(&b[..k]).named(p.display())?;
                            n += k as u64;
                            let at = eaten.load(Relaxed);
                            DONE.store(at, Relaxed);
                            if !allow_bomb && is_bomb(out - size + n, at) { return bomb(out - size + n, at, true); }
                        }
                        if n != size { return Err(damaged("The archive ends too early")); }
                        o.finish(mode, mtime)?;
                    }
                    if !allow_bomb && is_bomb(out, at) { return bomb(out, at, true); }
                }
                // Anything else is a note from another program, not a file.
            }
            Ok(())
        };
        let read = run();
        drop(to);
        let mut wrote: Result<()> = Ok(());
        for w in writers { let r = w.join().expect("a writer never panics"); if wrote.is_ok() { wrote = r; } }
        wrote.and(read)
    })?;
    DONE.store(packed, Relaxed);
    Ok(())
}

