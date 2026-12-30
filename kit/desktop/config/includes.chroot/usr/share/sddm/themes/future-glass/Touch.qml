// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// The on-screen keyboard, for tablets. If it isn't installed this file doesn't load and nothing else changes.
import QtQuick
import QtQuick.VirtualKeyboard

InputPanel {
    property bool wanted: false
    visible: wanted
    active: wanted
}
