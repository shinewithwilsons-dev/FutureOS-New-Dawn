# FutureOS New Dawn

FutureOS New Dawn is a desktop operating system built on Debian 13, with its own
office suite, creative suite, security tools and an offline AI assistant.

![The FutureOS New Dawn desktop](docs/screenshots/desktop.webp)

| | |
|---|---|
| ![The installer, light](docs/screenshots/installer-light.webp) **Installer, light look** | ![The installer, dark](docs/screenshots/installer-dark.webp) **Installer, dark look** |
| ![Window previews on the bar](docs/screenshots/bar-previews.webp) **Window previews on the bar** | ![Future Calculator](docs/screenshots/calculator.webp) **Future Calculator** |
| ![Templates in Future Office](docs/screenshots/office-templates.webp) **Templates in Future Office** | ![Ultron Chat](docs/screenshots/ultron-chat.webp) **Ultron Chat** |
| ![Control Centre](docs/screenshots/control-centre.webp) **Control Centre** | ![The desktop, dark](docs/screenshots/desktop-dark.webp) **The desktop, dark look** |

The pictures show version 0.7.1. Its code is in the branch
[release-0.7.1](https://github.com/shinewithwilsons-dev/FutureOS-New-Dawn/tree/release-0.7.1).
Finished versions to download are under
[Releases](https://github.com/shinewithwilsons-dev/FutureOS-New-Dawn/releases).

The user manual is in [docs/user-manual.md](docs/user-manual.md).

## What is in this repository

| Folder | What it is |
|---|---|
| `apps/office` | Future Office: Write, Sheets, Slides, Draw, Notes, Calendar, Mail and the Office hub |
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
| `kit/desktop` | The live-build kit that turns all of this into the desktop ISO |
| `kit/server` | The Server edition profile, made from the desktop kit |
| `docs` | User manual |

## Building the ISO

You need a Debian 13 machine or virtual machine with about 25 GB free.
See [kit/desktop/README.md](kit/desktop/README.md). Run `kit/sync-apps.sh` first to copy the
apps into the kit. A desktop build downloads several
gigabytes and takes one to two hours.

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
