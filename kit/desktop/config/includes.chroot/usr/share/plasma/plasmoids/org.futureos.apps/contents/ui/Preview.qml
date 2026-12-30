// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// What appears over a button on the bar: every window of the app, and the buttons for what it is playing.
import QtQuick
import QtQuick.Layouts
import QtQml.Models
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PC
import org.kde.taskmanager as TaskManager

ColumnLayout {
    id: preview
    required property Item button
    readonly property var tasks: button.tasks
    readonly property int windows: button.several ? button.model.ChildCount : button.isWindow ? 1 : 0
    // as many pictures as fit next to each other; more windows than that become a list of names
    readonly property int most: Math.max(1, Math.floor(button.Screen.width * 0.92 / (Kirigami.Units.gridUnit * 13.4)))
    readonly property bool pictures: windows <= most
    readonly property var player: button.player
    spacing: Kirigami.Units.smallSpacing

    component Window: Card {
        required property var at
        icon: preview.button.model.decoration
        pictures: preview.pictures
        onChosen: {
            preview.tasks.requestActivate(at)
            preview.button.hideImmediately()
        }
        onClosed: preview.tasks.requestClose(at)
    }

    Loader {
        active: !preview.button.several && preview.button.isWindow
        visible: active
        Layout.alignment: Qt.AlignHCenter
        sourceComponent: Window {
            readonly property var m: preview.button.model
            at: preview.button.here
            title: m.display || preview.button.app
            windowId: preview.button.idOf(m.WinIdList)
            minimised: m.IsMinimized === true
            closable: m.IsClosable === true
            front: m.IsActive === true
        }
    }
    PC.ScrollView {
        id: list
        visible: preview.button.several
        Layout.alignment: Qt.AlignHCenter
        Layout.preferredWidth: all.implicitWidth + (preview.pictures ? 0 : Kirigami.Units.gridUnit)
        Layout.preferredHeight: Math.min(all.implicitHeight, preview.button.Screen.height * 0.6)
        contentWidth: all.implicitWidth
        contentHeight: all.implicitHeight
        Grid {
            id: all
            columns: preview.pictures ? preview.most : 1
            spacing: Kirigami.Units.smallSpacing
            Repeater {
                model: DelegateModel {
                    model: preview.button.several ? preview.tasks : null
                    rootIndex: preview.tasks.makeModelIndex(preview.button.index)
                    delegate: Window {
                        required property int index
                        required property var model
                        at: preview.tasks.makeModelIndex(preview.button.index, index)
                        title: model.display || preview.button.app
                        windowId: preview.button.idOf(model.WinIdList)
                        minimised: model.IsMinimized === true
                        closable: model.IsClosable === true
                        front: model.IsActive === true
                    }
                }
            }
        }
    }

    RowLayout {                      // previous, play or pause, next
        visible: preview.player !== null
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.smallSpacing
        spacing: Kirigami.Units.smallSpacing
        Image {
            Layout.preferredWidth: Kirigami.Units.iconSizes.medium
            Layout.preferredHeight: Kirigami.Units.iconSizes.medium
            visible: status === Image.Ready
            source: preview.player ? preview.player.artUrl : ""
            sourceSize: Qt.size(96, 96)
            asynchronous: true
            fillMode: Image.PreserveAspectCrop
        }
        ColumnLayout {
            spacing: 0
            Layout.fillWidth: true
            Layout.minimumWidth: Kirigami.Units.gridUnit * 5
            Layout.maximumWidth: Kirigami.Units.gridUnit * 14
            PC.Label {
                Layout.fillWidth: true
                text: preview.player ? preview.player.track || preview.button.app : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            PC.Label {
                Layout.fillWidth: true
                visible: text !== ""
                text: preview.player ? preview.player.artist : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                font: Kirigami.Theme.smallFont
                opacity: 0.8
            }
        }
        component Key: PC.ToolButton { display: PC.AbstractButton.IconOnly }
        Key {
            icon.name: preview.LayoutMirroring.enabled ? "media-skip-forward" : "media-skip-backward"
            text: i18n("Previous")
            enabled: preview.player !== null && preview.player.canGoPrevious
            onClicked: preview.player.Previous()
        }
        Key {
            icon.name: preview.button.playing ? "media-playback-pause" : "media-playback-start"
            text: preview.button.playing ? i18n("Pause") : i18n("Play")
            enabled: preview.player !== null && (preview.button.playing ? preview.player.canPause : preview.player.canPlay)
            onClicked: preview.player.PlayPause()
        }
        Key {
            icon.name: preview.LayoutMirroring.enabled ? "media-skip-backward" : "media-skip-forward"
            text: i18n("Next")
            enabled: preview.player !== null && preview.player.canGoNext
            onClicked: preview.player.Next()
        }
    }
}
