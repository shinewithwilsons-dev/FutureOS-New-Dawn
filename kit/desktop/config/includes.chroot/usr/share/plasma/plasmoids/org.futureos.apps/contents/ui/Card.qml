// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// One window in the preview: its name, a close button and a live picture. In a long list only the name and the button.
import QtQuick
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PC

Item {
    id: card
    property string title
    property string windowId
    property var icon
    property bool minimised: false
    property bool closable: true
    property bool front: false
    property bool pictures: true
    signal chosen()
    signal closed()

    readonly property int pad: Kirigami.Units.smallSpacing * 2
    implicitWidth: Kirigami.Units.gridUnit * (pictures ? 13 : 18)
    implicitHeight: pictures ? pad * 2 + top.height + Kirigami.Units.gridUnit * 7.5 : top.height + pad

    Accessible.role: Accessible.Button
    Accessible.name: title
    Accessible.onPressAction: chosen()

    Rectangle {
        anchors.fill: parent
        radius: Kirigami.Units.cornerRadius + 4
        color: Qt.alpha(Kirigami.Theme.highlightColor, over.hovered ? 0.26 : card.front ? 0.14 : 0)
        border.width: over.hovered || card.front ? 1 : 0
        border.color: Qt.alpha(Kirigami.Theme.highlightColor, 0.55)
    }
    HoverHandler { id: over }
    TapHandler {
        acceptedButtons: Qt.LeftButton
        onTapped: card.chosen()
    }
    TapHandler {
        acceptedButtons: Qt.MiddleButton
        onTapped: if (card.closable) card.closed()
    }

    Item {
        id: top
        x: card.pad
        y: card.pictures ? card.pad : Math.round(card.pad / 2)
        width: card.width - card.pad * 2
        height: shut.height
        Kirigami.Icon {
            id: small
            anchors.verticalCenter: parent.verticalCenter
            width: Kirigami.Units.iconSizes.small
            height: width
            source: card.icon
        }
        PC.Label {
            anchors { left: small.right; leftMargin: Kirigami.Units.smallSpacing; right: shut.left; rightMargin: Kirigami.Units.smallSpacing; verticalCenter: parent.verticalCenter }
            text: card.title
            textFormat: Text.PlainText
            elide: Text.ElideRight
            maximumLineCount: 1
            wrapMode: Text.NoWrap
            Accessible.ignored: true
        }
        PC.ToolButton {
            id: shut
            anchors.right: parent.right
            visible: card.closable
            icon.name: "window-close"
            display: PC.AbstractButton.IconOnly
            text: i18n("Close %1", card.title)
            onClicked: card.closed()
        }
    }
    Item {
        id: screen
        visible: card.pictures
        anchors { left: parent.left; right: parent.right; top: top.bottom; bottom: parent.bottom; margins: card.pad; topMargin: Kirigami.Units.smallSpacing }
        Rectangle {
            anchors.fill: parent
            radius: Kirigami.Units.cornerRadius
            color: Qt.alpha(Kirigami.Theme.textColor, 0.07)
            visible: !film.shown
        }
        Kirigami.Icon {              // hidden windows have no picture, and a picture takes a moment to arrive
            anchors.centerIn: parent
            width: Kirigami.Units.iconSizes.huge
            height: width
            source: card.icon
            opacity: card.minimised ? 0.6 : 1
            visible: !film.shown
        }
        Loader {
            id: film
            readonly property bool shown: item !== null && item.ready
            anchors.fill: parent
            Component.onCompleted: wake()
            function wake() {
                if (card.pictures && !card.minimised && card.windowId !== "")
                    setSource("Live.qml", {windowId: card.windowId})
            }
        }
        Connections {
            target: card
            function onMinimisedChanged() { film.source = ""; film.wake() }
            function onWindowIdChanged() { film.source = ""; film.wake() }
        }
    }
}
