// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Zip passwords: AES (WinZip's way, as 7-Zip, WinZip and pyzipper use) and, for reading only, the old weak ZipCrypto.
use crate::report::{fail, Fail, Kind, Result};
use ctr::cipher::{KeyIvInit, StreamCipher};
use hmac::{Hmac, Mac};
use sha1::Sha1;
use std::io::{self, Read};

pub const TAG: u64 = 10;
type Stream<K> = ctr::Ctr128LE<K>;

pub struct Aes { cipher: Box<dyn StreamCipherDyn>, mac: Hmac<Sha1>, pub check: [u8; 2] }

trait StreamCipherDyn: Send { fn run(&mut self, b: &mut [u8]); }
impl<T: StreamCipher + Send> StreamCipherDyn for T { fn run(&mut self, b: &mut [u8]) { self.apply_keystream(b) } }

pub fn salt_len(strength: u8) -> Option<usize> { match strength { 1 => Some(8), 2 => Some(12), 3 => Some(16), _ => None } }

impl Aes {
    pub fn new(password: &[u8], salt: &[u8], strength: u8) -> Aes {
        let n = [16, 24, 32][strength as usize - 1];
        let mut k = [0u8; 66];
        let k = &mut k[..n * 2 + 2];
        pbkdf2::pbkdf2::<Hmac<Sha1>>(password, salt, 1000, k).expect("any key length works");
        let mut iv = [0u8; 16];
        iv[0] = 1;                                          // the counter starts at one, lowest byte first
        let (key, iv) = (&k[..n], &iv.into());
        let cipher: Box<dyn StreamCipherDyn> = match strength {
            1 => Box::new(Stream::<aes::Aes128>::new(key.into(), iv)),
            2 => Box::new(Stream::<aes::Aes192>::new(key.into(), iv)),
            _ => Box::new(Stream::<aes::Aes256>::new(key.into(), iv)),
        };
        Aes { cipher, mac: Hmac::new_from_slice(&k[n..n * 2]).expect("any key length works"), check: [k[n * 2], k[n * 2 + 1]] }
    }
    pub fn seal(&mut self, b: &mut [u8]) { self.cipher.run(b); self.mac.update(b); }
    pub fn open(&mut self, b: &mut [u8]) { self.mac.update(b); self.cipher.run(b); }
    pub fn tag(self) -> [u8; 10] { self.mac.finalize().into_bytes()[..10].try_into().unwrap() }
}

pub fn new_salt() -> Result<[u8; 16]> {
    let mut s = [0u8; 16];
    getrandom::fill(&mut s).map_err(|e| Fail { kind: Kind::Io, msg: format!("No random numbers: {e}") })?;
    Ok(s)
}

pub fn wrong<T>() -> Result<T> { fail(Kind::Password, "Wrong or missing password") }

/// Decrypts while reading. At the end it checks that nothing was changed.
pub struct AesReader<R> { inner: R, aes: Option<Aes>, left: u64 }

impl<R: Read> AesReader<R> {
    pub fn new(mut inner: R, packed: u64, strength: u8, password: Option<&[u8]>) -> Result<Self> {
        let Some(password) = password else { return wrong() };
        let Some(n) = salt_len(strength) else { return fail(Kind::Unsupported, "Unknown kind of encryption") };
        let Some(left) = packed.checked_sub(n as u64 + 2 + TAG) else { return Err(crate::report::damaged("The encrypted data is too short")) };
        let (mut salt, mut check) = (vec![0; n], [0; 2]);
        inner.read_exact(&mut salt)?;
        inner.read_exact(&mut check)?;
        let aes = Aes::new(password, &salt, strength);
        if aes.check != check { return wrong(); }
        Ok(AesReader { inner, aes: Some(aes), left })
    }
}
impl<R: Read> Read for AesReader<R> {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        if self.left == 0 || b.is_empty() {
            if self.left == 0 {
                if let Some(a) = self.aes.take() {
                    let mut tag = [0; TAG as usize];
                    self.inner.read_exact(&mut tag)?;
                    if a.tag() != tag { return Err(wrong::<()>().unwrap_err().into()); }
                }
            }
            return Ok(0);
        }
        let most = b.len().min(self.left.min(1 << 30) as usize);
        let n = self.inner.read(&mut b[..most])?;
        if n == 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }
        if let Some(a) = &mut self.aes { a.open(&mut b[..n]); }
        self.left -= n as u64;
        Ok(n)
    }
}

/// The old zip password. Anyone can break it, so we never write it, but old archives still use it.
pub struct OldReader<R> { inner: R, k: [u32; 3] }

const fn crc_table() -> [u32; 256] {
    let (mut t, mut i) = ([0u32; 256], 0);
    while i < 256 {
        let (mut c, mut j) = (i as u32, 0);
        while j < 8 { c = if c & 1 == 1 { 0xEDB8_8320 ^ (c >> 1) } else { c >> 1 }; j += 1; }
        t[i] = c;
        i += 1;
    }
    t
}
static CRC: [u32; 256] = crc_table();
fn crc(c: u32, b: u8) -> u32 { CRC[((c ^ b as u32) & 255) as usize] ^ (c >> 8) }

impl<R: Read> OldReader<R> {
    pub fn new(mut inner: R, check: u8, password: Option<&[u8]>) -> Result<Self> {
        let Some(password) = password else { return wrong() };
        let mut head = [0u8; 12];
        inner.read_exact(&mut head)?;
        let mut r = OldReader { inner, k: [0x1234_5678, 0x2345_6789, 0x3456_7890] };
        for &b in password { r.mix(b); }
        let mut last = 0;
        for b in head { last = r.open(b); }
        if last != check { return wrong(); }
        Ok(r)
    }
    fn mix(&mut self, b: u8) {
        self.k[0] = crc(self.k[0], b);
        self.k[1] = self.k[1].wrapping_add(self.k[0] & 255).wrapping_mul(134_775_813).wrapping_add(1);
        self.k[2] = crc(self.k[2], (self.k[1] >> 24) as u8);
    }
    fn open(&mut self, b: u8) -> u8 {
        let t = self.k[2] | 2;
        let b = b ^ (t.wrapping_mul(t ^ 1) >> 8) as u8;
        self.mix(b);
        b
    }
}
impl<R: Read> Read for OldReader<R> {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        let n = self.inner.read(b)?;
        for x in &mut b[..n] { *x = self.open(*x); }
        Ok(n)
    }
}
