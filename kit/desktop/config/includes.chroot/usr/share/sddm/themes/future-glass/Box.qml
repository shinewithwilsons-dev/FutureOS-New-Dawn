// SPDX-FileCopyrightText: © 2026 Toparma Ltd
import QtQuick
import QtQuick.Controls.Basic

TextField {
    property string label
    height: 46
    leftPadding: 18
    rightPadding: 18
    color: "#f0f3f8"
    placeholderText: label
    placeholderTextColor: "#c3cbd6"
    selectionColor: "#b8431a"
    selectedTextColor: "#ffffff"
    font.family: "Inter"
    font.pixelSize: 16
    selectByMouse: true
    Accessible.name: label
    background: Rectangle {
        radius: height / 2
        color: Qt.rgba(0, 0, 0, 0.34)
        border.width: parent.activeFocus ? 2 : 1
        border.color: parent.activeFocus ? "#ffffff" : Qt.rgba(1, 1, 1, 0.35)
    }
}
