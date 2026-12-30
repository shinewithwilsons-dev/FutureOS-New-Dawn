#!/bin/sh
# Puts Future Copy into a Future OS system. Run as root from this folder's parent:
#   desktop/install.sh PROGRAM DOLPHIN-ADD-ON [ROOT]
# DOLPHIN-ADD-ON is what dolphin/build.sh made.
set -e; R=${3:-}; D=$(dirname "$0")
install -Dm755 "$1" "$R/usr/local/bin/future-copy"
ln -sf future-copy "$R/usr/local/bin/future-copy-window"        # one program: under this name it shows its window
# Dolphin loads everything in this folder. The add-on does nothing while the switch in Control Centre is off.
install -Dm644 "$2" "$R/usr/lib/x86_64-linux-gnu/qt6/plugins/kf6/overlayicon/futurecopy.so"
install -Dm644 "$D/future-copy.svg" "$R/usr/share/icons/hicolor/scalable/apps/future-copy.svg"
install -Dm644 "$D/future-copy.desktop" "$R/usr/share/applications/future-copy.desktop"
for f in files paste; do install -Dm644 "$D/future-copy-$f.desktop" "$R/usr/share/kio/servicemenus/future-copy-$f.desktop"; done
install -Dm644 "$D/../THIRD-PARTY-LICENSES" "$R/usr/share/doc/future-copy/THIRD-PARTY-LICENSES"
