// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Deflate in pieces: each piece is packed on its own core, and together they are one ordinary deflate stream.
use crate::report::{damaged, Result};
use flate2::{Compress, Compression, FlushCompress, Status};

pub const PIECE: usize = 1 << 20;

/// Photos, music and video are packed already. Trying again costs a lot of time and saves nothing.
fn pays(data: &[u8]) -> bool {
    if data.len() < 32 << 10 { return true; }
    let mut out = Vec::with_capacity(8 << 10);
    [data.len() / 8, data.len() / 2, data.len() * 7 / 8].iter().any(|&at| {
        let at = at.min(data.len() - 4096);
        out.clear();
        let mut c = Compress::new(Compression::fast(), false);
        // It has to save at least 3 % of the sample
        !matches!(c.compress_vec(&data[at..at + 4096], &mut out, FlushCompress::Finish), Ok(Status::StreamEnd)) || out.len() < 3970
    })
}

fn store(data: &[u8], last: bool, out: &mut Vec<u8>) {
    let mut left = data.chunks(65535).peekable();
    if left.peek().is_none() { out.extend_from_slice(&[last as u8, 0, 0, 255, 255]); return; }
    while let Some(c) = left.next() {
        let n = c.len() as u16;
        out.push((last && left.peek().is_none()) as u8);
        out.extend_from_slice(&n.to_le_bytes());
        out.extend_from_slice(&(!n).to_le_bytes());
        out.extend_from_slice(c);
    }
}

/// One piece of a deflate stream. It ends on a whole byte, so the next piece can simply follow.
pub fn deflate(data: &[u8], last: bool, level: u32) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(data.len() / 2 + 1024);
    if level == 0 || !pays(data) { store(data, last, &mut out); return Ok(out); }
    let mut c = Compress::new(Compression::new(level), false);
    let how = if last { FlushCompress::Finish } else { FlushCompress::Sync };
    loop {
        if out.capacity() - out.len() < 64 { out.reserve(data.len() / 4 + 4096); }
        let at = c.total_in() as usize;
        let s = c.compress_vec(&data[at..], &mut out, how).map_err(|e| damaged(e.to_string()))?;
        let done = if last { s == Status::StreamEnd } else { c.total_in() as usize == data.len() && out.len() < out.capacity() };
        if done { return Ok(out); }
    }
}
