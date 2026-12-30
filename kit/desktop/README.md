# FutureOS New Dawn: build kit

Builds a bootable FutureOS New Dawn live ISO (Debian 13 base, KDE Plasma desktop,
office, imaging and security apps preinstalled) that you can try in a
virtual machine or from a USB stick.

## What you need
- A Linux machine or VM running Debian 13 or Ubuntu 24.04+ (WSL2 on Windows
  does not work well for this; use a VM such as VirtualBox).
- About 25 GB free disk space and a good connection (downloads ~2-3 GB).

## Build
    sudo ./build.sh

The ISO appears as `futureos-new-dawn-amd64.hybrid.iso`.

## Test
- VM: boot the ISO in VirtualBox, GNOME Boxes or QEMU with 4 GB RAM.
- USB: write it with balenaEtcher or `dd`, then boot from USB.

## What is inside
- Desktop: KDE Plasma (Wayland) with FutureOS New Dawn name and settings
- Future Office: our own Write, Sheets, Slides, Draw, Notes, Calendar, Mail, Data and Calculator
- Future Studio: our own photo, drawing, video, sound, page, motion and PDF apps, with GIMP, Krita and darktable
- Future Shield: ClamAV with on-access scanning, UFW firewall, AppArmor
- Flatpak with Flathub for more apps

© 2026 Toparma Ltd. Designed by Toparma Ltd.
