// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// Shown for a moment after login: the wallpaper, and the FutureOS New Dawn sun coming up.
import QtQuick

Rectangle {
    id: root
    property int stage
    color: "#141a45"
    onStageChanged: if (stage === 1) arrive.running = true

    Image {
        anchors.fill: parent
        source: "file:///usr/share/wallpapers/FutureGlass/contents/images_dark/2560x1440.jpg"
        sourceSize: Qt.size(root.width, root.height)
        fillMode: Image.PreserveAspectCrop
    }
    Image {
        id: logo
        anchors.centerIn: parent
        source: "sunrise.svg"
        width: 128
        height: 128
        sourceSize: Qt.size(256, 256)
        fillMode: Image.PreserveAspectFit
        opacity: 0
    }
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: logo.bottom
        anchors.topMargin: 36
        width: 180; height: 6; radius: 3
        color: "#59000000"
        Rectangle {
            height: parent.height; radius: 3
            width: parent.width * Math.min(1, root.stage / 6)
            color: "#ffffff"
            Behavior on width { NumberAnimation { duration: 250; easing.type: Easing.OutCubic } }
        }
    }
    NumberAnimation { id: arrive; target: logo; property: "opacity"; to: 1; duration: 300 }
}
