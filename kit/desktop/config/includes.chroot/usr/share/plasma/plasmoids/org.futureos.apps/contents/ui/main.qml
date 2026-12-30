// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// Future App Bar: pinned apps and open windows as icons with their names underneath.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid
import org.kde.taskmanager as TaskManager

PlasmoidItem {
    id: root

    readonly property bool upright: Plasmoid.formFactor === PlasmaCore.Types.Vertical
    readonly property real thickness: upright ? width : height
    // names need a bar with room for two rows, and a button wide enough to say something
    readonly property int widest: Math.round(Kirigami.Units.gridUnit * 5.4)
    readonly property int narrowest: Math.round(Kirigami.Units.gridUnit * 3)
    readonly property bool namesWanted: Plasmoid.configuration.showNames && thickness >= Kirigami.Units.gridUnit * 2.6
    readonly property int perButton: buttons.count > 0 && !upright ? Math.floor(width / buttons.count) : widest
    readonly property bool names: namesWanted && (upright ? width >= narrowest : perButton >= narrowest)
    readonly property int buttonLength: upright ? (names ? Math.round(Kirigami.Units.gridUnit * 3.1) : width)
                                                : names ? Math.min(widest, perButton)
                                                        : Math.max(Kirigami.Units.iconSizes.small + 4, Math.min(height, perButton))

    Plasmoid.constraintHints: Plasmoid.CanFillArea
    Layout.fillWidth: !upright
    Layout.fillHeight: upright
    Layout.minimumWidth: upright ? 0 : Kirigami.Units.gridUnit * 4
    Layout.preferredWidth: upright ? -1 : buttons.count * (namesWanted ? widest : height)
    Layout.preferredHeight: upright ? buttons.count * buttonLength : -1

    // Meta+1 to Meta+9 arrive here
    function activateTaskAtIndex(index) {
        const button = buttons.itemAt(index)
        if (button)
            button.use(Qt.NoModifier)
    }

    TaskManager.VirtualDesktopInfo { id: desktops }
    TaskManager.ActivityInfo { id: activities }
    TaskManager.TasksModel {
        id: taskList
        virtualDesktop: desktops.currentDesktop
        activity: activities.currentActivity
        screenGeometry: Plasmoid.containment.screenGeometry
        filterByVirtualDesktop: true
        filterByActivity: true
        filterByScreen: false
        sortMode: TaskManager.TasksModel.SortManual
        groupMode: TaskManager.TasksModel.GroupApplications
        groupInline: false
        launchInPlace: true
        separateLaunchers: false
        hideActivatedLaunchers: true
        onLauncherListChanged: if (root.ready) Plasmoid.configuration.launchers = launcherList
    }
    // both come from KDE and are loaded on their own, so the bar still works if one of them is missing
    Loader { id: players; source: "Players.qml"; asynchronous: true }

    property bool ready: false
    Component.onCompleted: {
        taskList.launcherList = Plasmoid.configuration.launchers
        ready = true
    }
    Connections {
        target: Plasmoid.configuration
        function onLaunchersChanged() {
            if (String(taskList.launcherList) !== String(Plasmoid.configuration.launchers))
                taskList.launcherList = Plasmoid.configuration.launchers
        }
    }

    Grid {
        id: grid
        anchors.fill: parent
        flow: root.upright ? Grid.TopToBottom : Grid.LeftToRight
        columns: root.upright ? 1 : Math.max(1, buttons.count)
        rows: root.upright ? Math.max(1, buttons.count) : 1
        Accessible.role: Accessible.ToolBar
        Accessible.name: i18n("Apps")
        move: Transition {
            NumberAnimation { properties: "x,y"; duration: Kirigami.Units.shortDuration; easing.type: Easing.OutCubic }
        }
        Repeater {
            id: buttons
            model: taskList
            delegate: AppButton {
                width: root.upright ? root.width : root.buttonLength
                height: root.upright ? root.buttonLength : root.height
                names: root.names
                tasks: taskList
                board: grid
                media: players.item
            }
        }
    }
}
