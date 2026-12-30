#!/bin/sh
# The older window, written in Python. Only needed if the one inside future-copy ever has to be replaced.
# Run after install.sh, as root, from this folder's parent: desktop/install-fallback.sh [ROOT] [NAME]
set -e; R=${1:-}; N=${2:-future-copy-window}; A=$R/opt/future-apps/venv; D=$(dirname "$0")
cp -r "$D/../window/future_copy_window" "$A"/lib/python3.*/site-packages/
printf '#!/opt/future-apps/venv/bin/python3\nimport sys\nfrom future_copy_window.app import main\nsys.exit(main())\n' > "$A/bin/future-copy-window"
chmod 755 "$A/bin/future-copy-window"; ln -sf /opt/future-apps/venv/bin/future-copy-window "$R/usr/local/bin/$N"
# Compiled once here, because users cannot write to this folder: opens faster.
python3 -m compileall -q "$A"/lib/python3.*/site-packages/future_copy_window
