# FutureOS New Dawn

FutureOS New Dawn is a desktop operating system built on Debian 13, with its own
office suite, creative suite, security tools and an offline AI assistant.

This branch holds the code of version 0.7.1.

The user manual is in [docs/user-manual.md](docs/user-manual.md).

## What is in this repository

| Folder | What it is |
|---|---|
| `apps/office` | Future Office: Write, Sheets, Slides, Draw, Notes, Calendar, Mail, Data, Calculator and the Office hub |
| `apps/studio` | Future Studio: Photo, Vector, Cut, PDF, Layout, Sound, Motion and Design |
| `apps/control` | Control Centre: settings, apps, hardware, snapshots, backup and the assistant |
| `apps/welcome` | First-run setup and the shared FutureOS New Dawn look |
| `apps/orb` | The Ultron assistant button (runs Goose with an offline model through Ollama) |
| `apps/pilot` | Screen control for Ultron, with approval for every action |
| `apps/link` | Phone link (KDE Connect) with Ultron shortcuts |
| `apps/archive` | Future Archive: zip and 7z tool |
| `apps/browser-shield` | Browser extension that blocks trackers and dangerous sites for Future Shield |
| `apps/server-panel` | FutureOS New Dawn page for the Cockpit web console (Server edition) |
| `apps/shield` | Future Shield: antivirus, firewall, vault and scan history |
| `apps/music` | Future Music |
| `apps/chat` | Ultron Chat |
| `apps/lang` | Languages: the translations and the tools around them |
| `apps/copy` | Future Copy: fast file copying (Rust) |
| `apps/scan`, `apps/watch` | Scanner and file watcher for Future Shield (Rust) |
| `apps/archive-core` | The engine of Future Archive (Rust) |
| `apps/fan` | Fan control service for Control Centre (Rust) |
| `kit/desktop` | The live-build kit that turns all of this into the desktop ISO |
| `kit/server` | The Server edition profile, made from the desktop kit. Not updated since 0.6.4 |
| `docs` | User manual |

## Building the ISO

You need a Debian 13 machine or virtual machine with about 25 GB free.
See [kit/desktop/README.md](kit/desktop/README.md). Run `kit/sync-apps.sh` first to copy the
apps into the kit. A desktop build downloads several
gigabytes and takes one to two hours.

The Rust tools are in the kit ready built, and their source is in `apps`. The
Broadcom Wi-Fi driver files are not in this repository; the build downloads them.

## Running the tests

Each Python app has its own tests:

    cd apps/office && python3 -m pytest

The apps need Python 3.11 or newer and PySide6.

## Licence

FutureOS New Dawn's own code is released under the GNU General Public License,
version 3 or later (see [LICENSE](LICENSE)). Future PDF in `apps/studio`
uses PyMuPDF, which is AGPL-3.0, so that app as a whole is AGPL-3.0.
Debian, KDE Plasma, Goose, Ollama and the other parts that the ISO
installs keep their own licences.

© 2026 Toparma Ltd. Designed by Toparma Ltd.
