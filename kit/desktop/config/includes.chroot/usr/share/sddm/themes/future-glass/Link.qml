// SPDX-FileCopyrightText: © 2026 Toparma Ltd
import QtQuick

Text {
    id: link
    signal chosen()
    color: "#dfe5ee"
    font.family: "Inter"
    font.pixelSize: 14
    font.underline: activeFocus || area.containsMouse
    textFormat: Text.PlainText
    activeFocusOnTab: visible
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: chosen()
    Keys.onSpacePressed: chosen()
    Keys.onReturnPressed: chosen()
    MouseArea { id: area; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: link.chosen() }
}
