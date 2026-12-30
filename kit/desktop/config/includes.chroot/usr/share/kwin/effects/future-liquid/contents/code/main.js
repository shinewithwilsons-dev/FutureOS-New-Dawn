// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// Future Liquid: the movement of Future Glass. Pop-ups and windows grow the last little bit with a soft
// spring; through pop-ups one faint ripple and one streak of light run as well. It moves nothing when
// animations are switched off in System Settings, and KWin skips it on PCs without a graphics card.
"use strict";

const LEAVE_ALONE = ["ksmserver", "ksplash", "kscreenlocker", "spectacle", "xwaylandvideobridge", "future-orb"];

let ripple = null;
try {
    ripple = effect.addFragmentShader(Effect.MapTexture, "ripple.frag");
} catch (e) {
    print("future-liquid: no ripple on this graphics card (" + e + ")");
}

function kind(w) {
    const name = String(w.windowClass);
    if (w.lockScreen || w.desktopWindow || w.dock || w.fullScreen || LEAVE_ALONE.some(n => name.indexOf(n) !== -1))
        return "";
    if (w.popupWindow || w.appletPopup || w.notification || w.criticalNotification || w.onScreenDisplay || w.tooltip)
        return w.tooltip ? "tip" : "popup";
    if (name.indexOf("plasmashell") !== -1)
        return w.hasDecoration ? "window" : "";
    return w.managed && (w.normalWindow || w.dialog) ? "window" : "";
}

function hold(w, on) {              // keep the blur while the window is moving
    w.setData(Effect.WindowForceBlurRole, on ? true : null);
    w.setData(Effect.WindowForceBackgroundContrastRole, on ? true : null);
}

function stop(w, name) {
    if (w[name]) {
        cancel(w[name]);
        delete w[name];
        hold(w, false);
    }
}

function opened(w) {
    const k = kind(w), time = animationTime(k === "tip" ? 110 : k === "popup" ? 260 : 300);
    if (!k || time < 2 || !w.visible || effects.hasActiveFullScreenEffect)
        return;
    if (k !== "window" ? !effect.grab(w, Effect.WindowAddedGrabRole) : effect.isGrabbed(w, Effect.WindowAddedGrabRole))
        return;
    const parts = [{type: Effect.Opacity, from: 0, to: 1, curve: QEasingCurve.OutCubic, duration: time * 0.55}];
    if (k !== "tip") {
        parts.push({type: Effect.Scale, from: k === "popup" ? 0.94 : 0.92, to: 1, curve: QEasingCurve.OutBack});
        // the ripple is for menus and pop-ups only: KWin takes the picture for it before a window's title bar
        // has been drawn, which shows as torn blocks. Very large pop-ups go without: it costs too much there.
        if (ripple !== null && k === "popup" && w.width * w.height < 2200000)
            parts.push({type: Effect.ShaderUniform, fragmentShader: ripple, uniform: "progress", from: 0, to: 1, curve: QEasingCurve.OutQuad});
    }
    hold(w, true);
    w.futureParts = parts.length;
    w.futureIn = animate({window: w, duration: time, animations: parts});
}

function closed(w) {
    const k = kind(w), time = animationTime(k === "window" ? 170 : 120);
    if (!k || time < 2 || !w.visible || w.skipsCloseAnimation || effects.hasActiveFullScreenEffect)
        return;
    if (k !== "window" ? !effect.grab(w, Effect.WindowClosedGrabRole) : effect.isGrabbed(w, Effect.WindowClosedGrabRole))
        return;
    stop(w, "futureIn");
    hold(w, true);
    const parts = [{type: Effect.Opacity, to: 0, curve: QEasingCurve.InCubic}];
    if (k !== "tip")
        parts.push({type: Effect.Scale, to: 0.95, curve: QEasingCurve.InCubic});
    w.futureParts = parts.length;
    w.futureOut = animate({window: w, duration: time, animations: parts});
}

effects.windowAdded.connect(opened);
effects.windowClosed.connect(closed);
// KWin reports each part (fade, spring, ripple) on its own: let go of the blur only after the last one
effect.animationEnded.connect(w => {
    w.futureParts = (w.futureParts || 1) - 1;
    if (w.futureParts <= 0) {
        hold(w, false);
        delete w.futureIn;
    }
});
effects.windowDataChanged.connect((w, role) => {
    if (role === Effect.WindowAddedGrabRole && effect.isGrabbed(w, role))
        stop(w, "futureIn");
    else if (role === Effect.WindowClosedGrabRole && effect.isGrabbed(w, role))
        stop(w, "futureOut");
});
