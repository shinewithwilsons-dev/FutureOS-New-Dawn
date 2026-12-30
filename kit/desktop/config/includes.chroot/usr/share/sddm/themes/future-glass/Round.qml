// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// A round glass button with one of our signs. Works with the mouse, touch, Tab, Space and Enter.
import QtQuick

Item {
    id: button
    property url sign
    property string label
    property bool strong: false
    signal pressed()
    implicitWidth: 46
    implicitHeight: 46
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: label
    Accessible.onPressAction: pressed()
    Keys.onSpacePressed: pressed()
    Keys.onReturnPressed: pressed()
    Keys.onEnterPressed: pressed()

    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: button.strong ? "#b8431a" : Qt.rgba(1, 1, 1, area.pressed ? 0.30 : area.containsMouse ? 0.22 : 0.12)
        border.width: button.activeFocus ? 3 : 1
        border.color: button.activeFocus ? "#ffffff" : Qt.rgba(1, 1, 1, 0.35)
    }
    Image {
        anchors.centerIn: parent
        width: parent.width * 0.52
        height: width
        source: button.sign
        sourceSize: Qt.size(48, 48)
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: button.pressed()
    }
}
