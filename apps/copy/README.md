# Future Copy

Copies and moves files quickly, checks them, and shows its own small window. Written in Rust.

| Part | What it is |
|---|---|
| `src/engine*`, `src/sys*` | the copying itself, and the undo log (`src/engine/undo.rs`) |
| `src/window/` | the window, the questions, the clipboard, and what screen readers get (`access.rs`) |
| `dolphin/` | the add-on that makes Paste, Ctrl+V and Ctrl+Z in Dolphin use Future Copy |
| `desktop/` | menu entries, icon and `install.sh` |
| `window/` | the older Python window, kept as a fallback; not installed |
| `tools/licences.py` | makes `THIRD-PARTY-LICENSES`; stops if a licence is missing or unknown |

## Putting it into Future OS

1. On the builder: `cargo build --release`, then `dolphin/build.sh futurecopy.so`.
2. `python3 tools/licences.py > THIRD-PARTY-LICENSES` whenever `Cargo.lock` changed.
3. `desktop/install.sh target/release/future-copy futurecopy.so ROOT`
4. Install Control Centre 0.3.6 or later (it has the switch), and add a line to section 19 of the user
   manual, "Licences and credits": Future Copy's third-party parts are listed in
   `/usr/share/doc/future-copy/THIRD-PARTY-LICENSES`.

Build the add-on again when Dolphin or KDE Frameworks changes. It asks Dolphin's own library which folder is
open. If it does not find what it needs, it does nothing and Dolphin copies the normal way.

## Files it keeps

* `~/.config/future-os/files.json`: `{"future_copy": false}` switches it off. No file means on.
* `~/.local/state/future-os/future-copy-undo`: the last copy or move, for Undo.

## What still uses the normal copy

Dragging and dropping, pasting in the Folders panel or on the desktop, "Duplicate Here", copying to the other
half of a split window, file dialogs, and everything that is not a file on this computer.

## Tests

`cargo test` (window and copying) and `tests/real-disks.sh target/release/future-copy` (ext4, FAT, btrfs; needs sudo).
The copy tests write big files: with less than about 1 GB free they fail with "No space left on device".

On a USB stick, USB disk or memory card, the copy waits until everything has really been written before it says "Copied".
Checked in Future OS by pulling a stick (FAT32 and exFAT) out at that moment and comparing every file.
