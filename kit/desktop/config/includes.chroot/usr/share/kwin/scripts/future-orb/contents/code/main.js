// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// On Wayland an app can't choose where its window goes, so KWin put the Orb in the middle of the screen.
// This puts it near the bottom right corner, above the taskbar, keeps it where it is dragged to until logout,
// and opens the chat panel beside it. It also decides who gets the keyboard: the chat panel and the command
// screen when they are asked for (the rule in /etc/xdg/kwinrulesrc would put them behind the window in use),
// and never the Orb. An app opened from the command screen comes up in front of it.
const GAP = 24;
const UP = 110;                                     // clear of the bar of buttons along the bottom of a maximised app
let kept = null;                                    // where the user dragged the Orb
let last = null;                                    // the window in use before the Orb took over

function kind(w) {
    if (!w || (String(w.resourceClass) !== "future-orb" && String(w.desktopFileName) !== "future-orb")) {
        return "";
    }
    const name = String(w.caption);
    return name === "Future Orb" ? "orb" : name.indexOf("Ask Ultron") === 0 ? "panel"
         : name.indexOf("Ultron") === 0 && w.normalWindow && !w.transient ? "screen" : "";
}

function theOrb() {
    return workspace.windowList().filter(function (w) { return kind(w) === "orb"; })[0];
}

function within(area, x, y, g) {
    return {
        x: Math.round(Math.max(area.x, Math.min(x, area.x + area.width - g.width))),
        y: Math.round(Math.max(area.y, Math.min(y, area.y + area.height - g.height))),
        width: g.width, height: g.height
    };
}

function placeOrb() {
    const w = theOrb();
    if (!w || w.move) {
        return;
    }
    const area = workspace.clientArea(KWin.PlacementArea, w), g = w.frameGeometry;
    w.frameGeometry = within(area, kept ? kept.x : area.x + area.width - g.width - GAP,
                             kept ? kept.y : area.y + area.height - g.height - UP, g);
}

function placePanel(w) {
    const orb = theOrb();
    if (orb) {
        const area = workspace.clientArea(KWin.PlacementArea, w), g = w.frameGeometry, o = orb.frameGeometry;
        const above = o.y - g.height - 8;
        w.frameGeometry = within(area, o.x + o.width - g.width, above >= area.y ? above : o.y + o.height + 8, g);
    }
}

// At login the Orb is there before the taskbar, and the screen's size can change: place it again once things settle.
const settle = new QTimer();
settle.singleShot = true;
settle.interval = 700;
settle.timeout.connect(placeOrb);

function opening(w) {
    return kind(w) === "screen" && String(w.caption).indexOf("Ultron is opening") === 0;
}

function fromScreen(w) {
    if (w.normalWindow && kind(w) === "" && opening(workspace.activeWindow)) {
        w.minimized = false;
        workspace.activeWindow = w;
    }
}

function added(w) {
    const what = kind(w);
    if (what === "orb") {
        w.keepAbove = true;                         // Wayland ignores the app asking for this itself
        placeOrb();
        w.interactiveMoveResizeFinished.connect(function () {
            kept = { x: w.frameGeometry.x, y: w.frameGeometry.y };
        });
    } else if (what === "panel" || what === "screen") {
        if (what === "panel") {
            w.keepAbove = true;
            placePanel(w);
        }
        workspace.activeWindow = w;
        if (what === "screen") {
            w.captionChanged.connect(function () {
                if (opening(w)) {                           // forget older requests, so that a new one is noticed
                    workspace.windowList().forEach(function (o) { o.demandsAttention = false; });
                }
            });
        }
        // asked for again while it is behind other windows: KWin only marks it, so bring it forward
        w.demandsAttentionChanged.connect(function () {
            if (w.demandsAttention) {
                workspace.activeWindow = w;
            }
        });
    } else if (w.dock) {
        settle.start();
        w.frameGeometryChanged.connect(function () { settle.start(); });
    } else if (w.normalWindow) {
        fromScreen(w);
        w.demandsAttentionChanged.connect(function () {      // it was open already and asks to come forward
            if (w.demandsAttention) {
                fromScreen(w);
            }
        });
    }
}

// KWin gives a new window the keyboard. When the PC was locked with the command screen open, the Orb appeared,
// took over, and left the command screen behind the taskbar after unlocking.
function activated(w) {
    if (kind(w) !== "orb") {
        last = w || last;
    } else if (last && !last.minimized && workspace.windowList().indexOf(last) >= 0) {
        workspace.activeWindow = last;
    }
}

workspace.windowAdded.connect(added);
workspace.windowRemoved.connect(function (w) {
    if (w === last) {
        last = null;
    }
    if (w.dock) {
        settle.start();
    }
});
workspace.windowActivated.connect(activated);
workspace.virtualScreenSizeChanged.connect(function () { settle.start(); });
last = kind(workspace.activeWindow) === "orb" ? null : workspace.activeWindow;
workspace.windowList().forEach(added);
