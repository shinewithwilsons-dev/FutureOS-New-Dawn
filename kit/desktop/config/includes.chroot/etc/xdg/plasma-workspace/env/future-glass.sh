# SPDX-FileCopyrightText: © 2026 Toparma Ltd
# Pick the see-through level before the desktop starts, so it never flashes the wrong one.
# It must never hold up a login: two seconds at most, and any fault is ignored.
[ -x /usr/bin/future-glass ] && timeout 2 /usr/bin/future-glass before >/dev/null 2>&1 || true
