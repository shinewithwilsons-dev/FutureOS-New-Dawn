// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// The steps of the installation, on glass.
import QtQuick
import io.calamares.ui 1.0
import io.calamares.core 1.0

Item {
    id: side
    width: 212
    height: parent ? parent.height : 660
    readonly property bool dark: Branding.styleString(Branding.SidebarText) !== "#20262f"
    readonly property color ink: Branding.styleString(Branding.SidebarText)
    readonly property color accent: Branding.styleString(Branding.SidebarBackgroundCurrent)

    Rectangle {                      // the same colours as behind the pages (stylesheet.qss), so that both are one window
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: side.dark ? "#4a2c22" : "#fbd9c3" }
            GradientStop { position: 0.5; color: side.dark ? "#33222f" : "#f6d5df" }
            GradientStop { position: 1; color: side.dark ? "#18263f" : "#c5d8f6" }
        }
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: 12
        anchors.rightMargin: 4
        radius: 18
        color: side.dark ? "#a61a1f28" : "#b8ffffff"
        border.width: 1
        border.color: side.dark ? "#38ffffff" : "#e6ffffff"

        Image {
            id: logo
            source: "logo.png"
            anchors { top: parent.top; topMargin: 20; horizontalCenter: parent.horizontalCenter }
            width: 76
            height: 76
            sourceSize: Qt.size(152, 152)
            smooth: true
        }
        Text {
            id: name
            anchors { top: logo.bottom; topMargin: 8; horizontalCenter: parent.horizontalCenter }
            width: parent.width - 20
            text: Branding.string(Branding.ShortProductName) + "\n" + Branding.string(Branding.ShortVersion)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: side.ink
            font.pixelSize: 15
            font.bold: true
        }
        Text {
            anchors { bottom: parent.bottom; bottomMargin: 14; horizontalCenter: parent.horizontalCenter }
            text: qsTr("Designed by Toparma Ltd") + "\n© 2026 Toparma Ltd"
            horizontalAlignment: Text.AlignHCenter
            color: side.ink
            font.pixelSize: 11
            lineHeight: 1.2
        }
        Column {
            anchors { top: name.bottom; topMargin: 22; left: parent.left; right: parent.right; margins: 10 }
            spacing: 4
            Repeater {
                model: ViewManager
                Rectangle {
                    readonly property bool now: index === ViewManager.currentStepIndex
                    readonly property bool past: index < ViewManager.currentStepIndex
                    width: parent.width
                    height: Math.max(36, words.implicitHeight + 14)
                    radius: 12
                    color: now ? (side.dark ? "#3dff8a5c" : "#2ec2410c") : "transparent"
                    border.width: now ? 1 : 0
                    border.color: side.accent
                    Rectangle {
                        id: dot
                        anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter }
                        width: 18
                        height: 18
                        radius: 9
                        color: parent.now || parent.past ? side.accent : "transparent"
                        border.width: 1.5
                        border.color: parent.now || parent.past ? side.accent : Qt.alpha(side.ink, 0.45)
                        Text {
                            anchors.centerIn: parent
                            text: parent.parent.past ? "✓" : index + 1
                            color: parent.parent.now || parent.parent.past ? (side.dark ? "#16130f" : "#ffffff") : side.ink
                            font.pixelSize: 10
                            font.bold: true
                        }
                    }
                    Text {
                        id: words
                        anchors { left: dot.right; leftMargin: 8; right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                        text: display
                        color: side.ink
                        font.pixelSize: 13
                        font.bold: parent.now
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }
}
