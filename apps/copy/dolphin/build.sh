#!/bin/sh
# Builds the Dolphin add-on. Needs: g++ pkgconf libkf6kio-dev libkf6xmlgui-dev. Usage: dolphin/build.sh OUTPUT.so
set -e; cd "$(dirname "$0")"; O=$(realpath -m "${1:-futurecopy.so}"); T=$(mktemp -d); trap 'rm -r "$T"' EXIT
I=/usr/include/KF6; F="-fPIC $(pkg-config --cflags Qt6Widgets Qt6DBus)"
for d in KIO KIOCore KIOGui KConfigGui KConfigWidgets KIOWidgets KCoreAddons KService KConfig KConfigCore KJobWidgets KWidgetsAddons Solid KBookmarks KCompletion KXmlGui KItemViews; do [ -d $I/$d ] && F="$F -I$I/$d"; done
"$(pkg-config --variable=libexecdir Qt6Core)/moc" $(echo "$F" | tr ' ' '\n' | grep '^-I') futurecopy.cpp -o "$T/futurecopy.moc"
g++ -std=c++20 -O2 -Wall -Wextra -shared -s $F -I"$T" futurecopy.cpp -o "$O" -lKF6KIOWidgets -lKF6KIOGui -lKF6KIOCore -lKF6CoreAddons -lKF6XmlGui $(pkg-config --libs Qt6Widgets) -ldl -Wl,-z,defs
