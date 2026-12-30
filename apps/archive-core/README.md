# future-archive-engine

The part of Future Archive (0.2.0) that does the work: makes, lists and unpacks zip, 7z, tar, tar.gz, tar.bz2, tar.xz
and tar.zst, on every processor core. The window and the command line are in `../future-archive` (Python).

    cargo build --release        # Rust 1.85 or newer, and a C compiler for zstd
    cargo build --profile quick  # the same program, for trying things out

Install it as `bin/future-archive-engine` next to the `future_archive` folder (so `/opt/future-archive/bin/`), or in
`/usr/lib/future-archive/`. Without it, or when it can't do something, Future Archive uses the old Python way.
`FUTURE_ARCHIVE_ENGINE=off` turns it off.

## How it talks

    future-archive-engine list    [--password] ARCHIVE
    future-archive-engine extract [--password] [--allow-bomb] ARCHIVE FOLDER
    future-archive-engine create  [--password] [--level 0-9] [--format F] ARCHIVE FILE...

One line of JSON at a time on standard output: `progress` ten times a second, then one `list`, `done` or `error`.
`error` has a `kind`: password, unsafe, bomb, full, cancelled, damaged, unsupported, notfound or io.
The password is read from standard input. SIGTERM cancels.

## What it promises

- Nothing is written outside the chosen folder. Unsafe names stop the whole archive before or while it is unpacked;
  links that lead outside are left out and reported.
- If anything goes wrong, or on Cancel, everything it made is gone and files that were there are as they were.
- An archive that unpacks to more than 1 GB and 250 times its own size is refused unless `--allow-bomb` is given.
- It does not scan for viruses. Future Archive does that right after, with Future Shield's `filecheck`.

## Where things are

`main` command line · `report` errors, progress, cancel · `pool` threads · `walk` what goes in · `dest` safe unpacking ·
`squeeze` deflate in pieces · `zipw` `zipr` zip · `crypt` zip passwords · `tarx` tar and friends · `sevenz` 7z

The tests are in `../future-archive/tests`. `tools/licences.py` makes THIRD-PARTY-LICENSES.
sha2 stays at 0.11.0 in Cargo.lock: later ones need a newer Rust than the builder has.
