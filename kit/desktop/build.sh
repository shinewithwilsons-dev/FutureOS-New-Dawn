#!/usr/bin/env bash
# SPDX-FileCopyrightText: © 2026 Toparma Ltd
# Build the FutureOS New Dawn live ISO with Debian live-build.
set -euo pipefail
cd "$(dirname "$0")"

if [[ $EUID -ne 0 ]]; then
  echo "Run as root: sudo ./build.sh" >&2; exit 1
fi

if ! command -v lb >/dev/null; then
  apt-get update
  apt-get install -y live-build debootstrap squashfs-tools xorriso \
    isolinux syslinux-common grub-efi-amd64-bin mtools dosfstools
fi

# nothing people can see may carry the system's old name (tools/check_name.py says where it was found)
python3 tools/check_name.py config docs README.md
# and no program may use a name it never made or imported
python3 tools/undefined_names.py config/includes.chroot/opt config/includes.chroot/usr

lb clean --purge || true
./auto-config
lb build 2>&1 | tee build.log
ls -lh ./*.iso
