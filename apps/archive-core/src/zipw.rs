// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Makes zip files. Small files are read and packed many at a time; a big file is packed in pieces.
use crate::crypt::{new_salt, Aes, TAG};
use crate::pool::{cores, ordered};
use crate::report::{add, now, Named, Result};
use crate::squeeze::{deflate, PIECE};
use crate::sys::local_time;
use crate::walk::{Item, What};
use std::fs::File;
use std::io::{BufWriter, Seek, SeekFrom, Write};
use std::os::unix::fs::FileExt;
use std::sync::Arc;

pub const BIG: u64 = 0xFFFF_FFFF;

enum Job { Whole(usize), Piece { at: usize, file: Arc<File>, off: u64, len: usize, first: bool, last: bool } }
struct Packed { at: usize, first: bool, last: bool, whole: bool, method: u16, crc: crc32fast::Hasher, size: u64, data: Vec<u8> }

struct Entry { item: usize, method: u16, crc: u32, packed: u64, size: u64, offset: u64 }

fn dos(t: i64) -> (u16, u16) {
    let (y, mo, d, h, mi, s) = local_time(t);
    if y < 1980 { return (0, 0x21); }
    if y > 2107 { return (0xBF7D, 0xFF9F); }
    ((h << 11 | mi << 5 | (s / 2).min(29)) as u16, (((y - 1980) as u32) << 9 | mo << 5 | d) as u16)
}

fn name_of(i: &Item) -> Vec<u8> {
    let mut n = String::from_utf8_lossy(&i.name).into_owned().into_bytes();
    if matches!(i.what, What::Dir) { n.push(b'/'); }
    n
}

struct Head<'a> { e: &'a Entry, i: &'a Item, aes: bool, wide: bool }

impl Head<'_> {
    /// The part that the header before the data and the one in the list at the end share.
    fn middle(&self) -> Vec<u8> {
        let (e, i) = (self.e, self.i);
        let need: u16 = if self.aes { 51 } else if self.wide { 45 } else { 20 };
        let flags = if i.name.is_ascii() { 0 } else { 0x800 } | self.aes as u16;
        let (t, d) = dos(i.mtime);
        let mut v = Vec::with_capacity(64);
        for x in [need, flags, if self.aes { 99 } else { e.method }, t, d] { v.extend_from_slice(&x.to_le_bytes()); }
        // With AES the checksum would tell something about the contents; AES has its own check.
        for x in [if self.aes { 0 } else { e.crc }, if self.wide { BIG as u32 } else { e.packed as u32 }, if self.wide { BIG as u32 } else { e.size as u32 }] { v.extend_from_slice(&x.to_le_bytes()); }
        v
    }
    fn extra(&self, offset: Option<u64>) -> Vec<u8> {
        let mut v = Vec::new();
        let mut put = |id: u16, d: &[u8]| { v.extend_from_slice(&id.to_le_bytes()); v.extend_from_slice(&(d.len() as u16).to_le_bytes()); v.extend_from_slice(d); };
        let far = offset.filter(|&o| o >= BIG);
        let mut z = Vec::new();
        if self.wide { z.extend_from_slice(&self.e.size.to_le_bytes()); z.extend_from_slice(&self.e.packed.to_le_bytes()); }
        if let Some(o) = far { z.extend_from_slice(&o.to_le_bytes()); }
        if !z.is_empty() { put(1, &z); }
        if let Ok(t) = i32::try_from(self.i.mtime) { let mut d = vec![1u8]; d.extend_from_slice(&t.to_le_bytes()); put(0x5455, &d); }
        if self.aes { let m = self.e.method.to_le_bytes(); put(0x9901, &[2, 0, b'A', b'E', 3, m[0], m[1]]); }
        v
    }
    fn local(&self) -> Vec<u8> {
        let (name, extra) = (name_of(self.i), self.extra(None));
        let mut v = b"PK\x03\x04".to_vec();
        v.extend(self.middle());
        v.extend_from_slice(&(name.len() as u16).to_le_bytes());
        v.extend_from_slice(&(extra.len() as u16).to_le_bytes());
        v.extend(name);
        v.extend(extra);
        v
    }
    fn listed(&self) -> Vec<u8> {
        let (name, extra) = (name_of(self.i), self.extra(Some(self.e.offset)));
        let mut v = b"PK\x01\x02\x3f\x03".to_vec();           // made on Unix, so permissions count
        v.extend(self.middle());
        for x in [name.len() as u16, extra.len() as u16, 0, 0, 0] { v.extend_from_slice(&x.to_le_bytes()); }
        let attr = self.i.mode << 16 | if matches!(self.i.what, What::Dir) { 0x10 } else { 0 };
        v.extend_from_slice(&attr.to_le_bytes());
        v.extend_from_slice(&(self.e.offset.min(BIG) as u32).to_le_bytes());
        v.extend(name);
        v.extend(extra);
        v
    }
}

fn has_password(i: &Item, password: Option<&[u8]>) -> bool { password.is_some() && !matches!(i.what, What::Dir) }
/// Whether the sizes may not fit in the old 4 GB fields. Decided before packing, so a little early.
fn wide(size: u64) -> bool { size > BIG - (BIG >> 6) }

pub fn create(items: &[Item], file: File, level: u32, password: Option<&[u8]>) -> Result<()> {
    for i in items { if i.name.len() > 65000 { return crate::report::fail(crate::report::Kind::Io, format!("The name is too long: {}", i.show())); } }
    let mut out = BufWriter::with_capacity(1 << 20, file);
    let mut at = 0u64;                                                // where we are in the new file
    let mut list: Vec<Entry> = Vec::with_capacity(items.len());
    let mut aes: Option<Aes> = None;

    let jobs = (0..items.len()).flat_map(|n| -> Box<dyn Iterator<Item = Result<Job>> + Send> {
        let i = &items[n];
        if i.size <= PIECE as u64 { return Box::new(std::iter::once(Ok(Job::Whole(n)))); }
        let file = match File::open(&i.path).named(i.path.display()) { Ok(f) => Arc::new(f), Err(e) => return Box::new(std::iter::once(Err(e))) };
        let count = i.size.div_ceil(PIECE as u64);
        Box::new((0..count).map(move |k| {
            let off = k * PIECE as u64;
            Ok(Job::Piece { at: n, file: file.clone(), off, len: (i.size - off).min(PIECE as u64) as usize, first: k == 0, last: k + 1 == count })
        }))
    });

    let work = |j: Job| -> Result<Packed> {
        let (at, whole, first, last, data) = match j {
            Job::Whole(n) => {
                let i = &items[n];
                let data = match &i.what { What::Dir => Vec::new(), What::Link(to) => to.clone(), What::File => read_small(i)? };
                (n, true, true, true, data)
            }
            Job::Piece { at, file, off, len, first, last } => {
                let mut b = vec![0; len];
                let n = read_at(&file, &mut b, off).named(items[at].path.display())?;
                b.truncate(n);
                (at, false, first, last, b)
            }
        };
        now(&items[at].show());
        let mut crc = crc32fast::Hasher::new();
        crc.update(&data);
        let size = data.len() as u64;
        let (method, mut data) = if whole {
            let small = if level == 0 || data.is_empty() { None } else { Some(deflate(&data, true, level)?).filter(|d| d.len() < data.len()) };
            match small { Some(d) => (8, d), None => (0, data) }
        } else { (8, deflate(&data, last, level)?) };
        if whole && has_password(&items[at], password) {
            let salt = new_salt()?;
            let mut a = Aes::new(password.unwrap(), &salt, 3);
            let mut v = Vec::with_capacity(data.len() + 28);
            v.extend_from_slice(&salt);
            v.extend_from_slice(&a.check);
            a.seal(&mut data);
            v.append(&mut data);
            v.extend_from_slice(&a.tag());
            data = v;
        }
        add(size);
        Ok(Packed { at, first, last, whole, method, crc, size, data })
    };

    let mut sum = crc32fast::Hasher::new();
    let sink = |p: Packed| -> Result<()> {
        let i = &items[p.at];
        let locked = has_password(i, password);
        if p.whole {
            let e = Entry { item: p.at, method: p.method, crc: p.crc.finalize(), packed: p.data.len() as u64, size: p.size, offset: at };
            let h = Head { e: &e, i, aes: locked, wide: false }.local();
            out.write_all(&h)?;
            out.write_all(&p.data)?;
            at += h.len() as u64 + e.packed;
            list.push(e);
            return Ok(());
        }
        if p.first {
            let mut e = Entry { item: p.at, method: 8, crc: 0, packed: 0, size: 0, offset: at };
            let h = Head { e: &e, i, aes: locked, wide: wide(i.size) }.local();
            out.write_all(&h)?;
            at += h.len() as u64;
            sum = crc32fast::Hasher::new();
            if locked {
                let salt = new_salt()?;
                let a = Aes::new(password.unwrap(), &salt, 3);
                out.write_all(&salt)?;
                out.write_all(&a.check)?;
                e.packed = 18;
                at += 18;
                aes = Some(a);
            }
            list.push(e);
        }
        let e = list.last_mut().expect("the first piece made it");
        let mut data = p.data;
        if let Some(a) = &mut aes { a.seal(&mut data); }
        out.write_all(&data)?;
        sum.combine(&p.crc);
        e.packed += data.len() as u64;
        e.size += p.size;
        at += data.len() as u64;
        if p.last {
            if let Some(a) = aes.take() { out.write_all(&a.tag())?; e.packed += TAG; at += TAG; }
            e.crc = std::mem::take(&mut sum).finalize();
            // Now the sizes are known: go back and fill them in.
            let h = Head { e, i, aes: locked, wide: wide(i.size) }.local();
            out.seek(SeekFrom::Start(e.offset))?;
            out.write_all(&h)?;
            out.seek(SeekFrom::Start(at))?;
        }
        Ok(())
    };
    ordered(cores(), jobs, work, sink)?;

    let start = at;
    for e in &list {
        let i = &items[e.item];
        let h = Head { e, i, aes: has_password(i, password), wide: i.size > PIECE as u64 && wide(i.size) }.listed();
        out.write_all(&h)?;
        at += h.len() as u64;
    }
    let (count, size) = (list.len() as u64, at - start);
    if count >= 0xFFFF || size >= BIG || start >= BIG {
        let mut v = b"PK\x06\x06".to_vec();
        v.extend_from_slice(&44u64.to_le_bytes());
        v.extend_from_slice(&[63, 3, 45, 0]);
        v.extend_from_slice(&[0; 8]);
        for x in [count, count, size, start] { v.extend_from_slice(&x.to_le_bytes()); }
        v.extend_from_slice(b"PK\x06\x07\0\0\0\0");
        v.extend_from_slice(&at.to_le_bytes());
        v.extend_from_slice(&1u32.to_le_bytes());
        out.write_all(&v)?;
    }
    let mut v = b"PK\x05\x06\0\0\0\0".to_vec();
    for _ in 0..2 { v.extend_from_slice(&(count.min(0xFFFF) as u16).to_le_bytes()); }
    for x in [size, start] { v.extend_from_slice(&(x.min(BIG) as u32).to_le_bytes()); }
    v.extend_from_slice(&[0, 0]);
    out.write_all(&v)?;
    out.flush()?;
    Ok(())
}

/// A small file, but no more of it than it had when we looked, in case it is still growing.
pub fn read_small(i: &Item) -> Result<Vec<u8>> {
    let f = File::open(&i.path).named(i.path.display())?;
    let mut b = vec![0; i.size as usize];
    let n = read_at(&f, &mut b, 0).named(i.path.display())?;
    b.truncate(n);
    Ok(b)
}

fn read_at(f: &File, b: &mut [u8], off: u64) -> std::io::Result<usize> {
    let mut n = 0;
    while n < b.len() {
        match f.read_at(&mut b[n..], off + n as u64) {
            Ok(0) => break,
            Ok(k) => n += k,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
    Ok(n)
}
