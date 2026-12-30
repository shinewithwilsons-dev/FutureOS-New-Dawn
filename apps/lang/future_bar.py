# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A number or a progress line on this app's button on the bar at the bottom of the screen.

    from future_bar import badge
    badge("future-mail", count=3);  badge("future-mail", count=0);  badge("future-cut", progress=0.4);  badge("future-cut", progress=None)

It is a signal on the desktop's message bus (com.canonical.Unity.LauncherEntry) that KDE and other desktops know as well.
The bar forgets it when the app ends. Without a message bus nothing happens."""
from __future__ import annotations

_last: dict[str, dict] = {}


def badge(app: str, **what) -> bool:
    """app is the name of the .desktop file. Says nothing twice."""
    new = {**_last.get(app, {}), **what}
    if "progress" in what and what["progress"] is not None:
        new["progress"] = round(min(1.0, max(0.0, what["progress"])), 2)
    if new == _last.get(app):
        return False
    try:
        from PySide6.QtDBus import QDBusConnection, QDBusMessage
    except ImportError:
        return False
    say = {}
    if "count" in new:
        say |= {"count": int(new["count"]), "count-visible": new["count"] > 0}
    if "progress" in new:
        say |= {"progress": float(new["progress"] or 0), "progress-visible": new["progress"] is not None}
    m = QDBusMessage.createSignal(f"/com/futureos/{app.replace('-', '_').replace('.', '_')}", "com.canonical.Unity.LauncherEntry", "Update")
    m.setArguments([f"application://{app}.desktop", say])
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected() or not bus.send(m):
        return False
    _last[app] = new
    return True
