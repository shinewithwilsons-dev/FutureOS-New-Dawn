// SPDX-FileCopyrightText: © 2026 Toparma Ltd
//! Work on many threads, results in the original order, and never more than a window's worth in memory.
use crate::report::{check_cancel, Fail, Result};
use std::collections::BTreeMap;
use std::io::{self, Write};
use std::sync::mpsc::{sync_channel, SyncSender};
use std::sync::{Condvar, Mutex};

pub fn cores() -> usize { std::thread::available_parallelism().map_or(1, |n| n.get()).min(64) }

struct Gate { next_out: usize, stop: bool }

/// `work` runs on `threads` threads; `sink` gets the results here, one by one, in order.
pub fn ordered<J: Send, R: Send>(threads: usize, jobs: impl Iterator<Item = Result<J>> + Send,
        work: impl Fn(J) -> Result<R> + Sync, mut sink: impl FnMut(R) -> Result<()>) -> Result<()> {
    let window = threads * 2 + 2;
    let jobs = Mutex::new((0usize, jobs.fuse()));
    let gate = (Mutex::new(Gate { next_out: 0, stop: false }), Condvar::new());
    let (tx, rx) = sync_channel::<(usize, Result<R>)>(window);
    std::thread::scope(|s| {
        for _ in 0..threads {
            let (tx, jobs, gate, work) = (tx.clone(), &jobs, &gate, &work);
            s.spawn(move || loop {
                let (n, job) = {
                    let mut j = jobs.lock().unwrap();
                    let n = j.0;
                    let mut g = gate.0.lock().unwrap();
                    while !g.stop && n >= g.next_out + window { g = gate.1.wait(g).unwrap(); }
                    if g.stop { return; }
                    drop(g);
                    let Some(job) = j.1.next() else { return };
                    j.0 += 1;
                    (n, job)
                };
                let r = check_cancel().and(job).and_then(work);
                if tx.send((n, r)).is_err() { return; }
            });
        }
        drop(tx);
        let mut early = BTreeMap::new();
        let mut next = 0;
        let mut answer = Ok(());
        'all: for (n, r) in rx.iter() {
            early.insert(n, r);
            while let Some(r) = early.remove(&next) {
                if let Err(e) = r.and_then(&mut sink) { answer = Err(e); break 'all; }
                next += 1;
                gate.0.lock().unwrap().next_out = next;
                gate.1.notify_all();
            }
        }
        gate.0.lock().unwrap().stop = true;
        gate.1.notify_all();
        drop(rx);
        answer
    })
}

/// The same work for every job, in any order. Stops at the first error.
pub fn each<J: Send>(threads: usize, jobs: Vec<J>, work: impl Fn(J) -> Result<()> + Sync) -> Result<()> {
    let threads = threads.min(jobs.len()).max(1);
    let jobs = Mutex::new(jobs.into_iter());
    let bad: Mutex<Option<Fail>> = Mutex::new(None);
    std::thread::scope(|s| {
        for _ in 0..threads {
            s.spawn(|| loop {
                if bad.lock().unwrap().is_some() { return; }
                let Some(j) = jobs.lock().unwrap().next() else { return };
                if let Err(e) = check_cancel().and_then(|_| work(j)) { bad.lock().unwrap().get_or_insert(e); return; }
            });
        }
    });
    bad.into_inner().unwrap().map_or(Ok(()), Err)
}

/// A place to write that hands over equal pieces, to be packed by `ordered`.
pub struct Pieces { tx: SyncSender<Result<(Vec<u8>, bool)>>, buf: Vec<u8>, size: usize }

impl Pieces {
    pub fn new(tx: SyncSender<Result<(Vec<u8>, bool)>>, size: usize) -> Pieces { Pieces { tx, buf: Vec::with_capacity(size), size } }
    fn send(&mut self, last: bool) -> io::Result<()> {
        let b = std::mem::replace(&mut self.buf, if last { Vec::new() } else { Vec::with_capacity(self.size) });
        // It only fails when the other side has stopped, and that side knows the real reason.
        self.tx.send(Ok((b, last))).map_err(|_| io::ErrorKind::BrokenPipe.into())
    }
    pub fn finish(mut self) -> io::Result<()> { self.send(true) }
}
impl Write for Pieces {
    fn write(&mut self, b: &[u8]) -> io::Result<usize> {
        if self.buf.len() == self.size { self.send(false)?; }
        let n = b.len().min(self.size - self.buf.len());
        self.buf.extend_from_slice(&b[..n]);
        Ok(n)
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}
