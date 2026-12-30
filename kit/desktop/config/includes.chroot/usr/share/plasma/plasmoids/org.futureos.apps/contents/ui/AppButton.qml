// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// One app or window on the bar.
import QtQuick
import org.kde.kirigami as Kirigami
import org.kde.ksvg as KSvg
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PC
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasmoid
import org.kde.taskmanager as TaskManager

PlasmaCore.ToolTipArea {
    id: button

    required property int index
    required property var model
    required property bool names
    required property var tasks
    required property Item board
    property var media: null
    readonly property var here: tasks.makeModelIndex(index)
    readonly property string title: model.display || ""
    readonly property string app: model.AppName || title
    readonly property bool several: model.IsGroupParent === true
    readonly property bool isWindow: model.IsWindow === true

    // what the app tells the bar
    readonly property var told: counts.item
    readonly property int unread: told && told.countVisible ? told.count : 0
    readonly property int done: told && told.progressVisible ? Math.max(0, Math.min(100, told.progress)) : -1
    // what the app is playing. media.rowCount() makes this look again when a player comes or goes
    readonly property var player: media && (isWindow || several) && playersSeen >= 0 ? media.playerForLauncherUrl(model.LauncherUrlWithoutIcon, model.AppPid || 0) : null
    readonly property bool playing: player !== null && player.playbackStatus === media.playing
    property int playersSeen: 0
    Connections {
        target: button.media
        function onRowsInserted() { button.playersSeen++ }
        function onRowsRemoved() { button.playersSeen++ }
    }
    Loader { id: counts; source: "Counts.qml"; asynchronous: true; onLoaded: item.launcherUrl = Qt.binding(() => button.model.LauncherUrlWithoutIcon) }

    function idOf(list) {            // the desktop's name for a window; only Wayland has pictures
        const id = list && list.length ? String(list[0]) : ""
        return id.indexOf("-") > 0 ? id : ""
    }

    mainText: app
    subText: several ? i18np("%1 window", "%1 windows", model.ChildCount) : isWindow && title !== app ? title : (model.GenericName || "")
    active: !menu.open && !mouse.dragging
    location: Plasmoid.location
    // the preview is made when it is about to be seen, and thrown away when it goes
    interactive: isWindow || several
    mainItem: interactive ? shelf : null
    onAboutToShow: if (interactive) shelf.setSource("Preview.qml", {button: button})
    onToolTipVisibleChanged: seen => { if (!seen) shelf.source = "" }
    Loader { id: shelf; visible: status === Loader.Ready }

    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: app
    readonly property string news: (unread > 0 ? i18np("%1 unread. ", "%1 unread. ", unread) : "") + (done >= 0 ? i18n("%1% done. ", done) : "")
    Accessible.description: news + (model.IsLauncher ? i18n("Pinned, not open") : model.IsActive ? i18n("Open, in front. %1", title)
                          : model.IsMinimized ? i18n("Open, minimised. %1", title) : i18n("Open. %1", title))
    Accessible.onPressAction: use(Qt.NoModifier)
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
            use(event.modifiers)
            event.accepted = true
        } else if (event.key === Qt.Key_Menu) {
            showMenu()
            event.accepted = true
        }
    }

    function use(modifiers) {
        tellPlace()
        if (modifiers & Qt.ShiftModifier)
            tasks.requestNewInstance(here)
        else if (several)
            showWindows()
        else if (isWindow && model.IsActive && model.IsMinimizable)
            tasks.requestToggleMinimized(here)
        else
            tasks.requestActivate(here)
    }
    function tellPlace() {          // windows shrink towards their own button
        const p = mapToGlobal(0, 0)
        tasks.requestPublishDelegateGeometry(here, Qt.rect(p.x, p.y, width, height), button)
    }
    function entry(text, icon, action, options) {
        const item = line.createObject(menu, Object.assign({text: text, icon: icon}, options || {}))
        if (action)
            item.clicked.connect(action)
        menu.addMenuItem(item)
        return item
    }
    function clear() {
        menu.clearMenuItems()
    }
    function openMenu() {
        menu.open = true
        menu.openRelative()
    }
    function showWindows() {
        clear()
        mediaEntries()
        for (let i = 0; i < model.ChildCount; ++i) {
            const w = tasks.makeModelIndex(index, i)
            entry(tasks.data(w, Qt.DisplayRole), model.decoration, () => tasks.requestActivate(w))
        }
        openMenu()
    }
    function mediaEntries() {        // the same buttons as in the preview, for the keyboard and for screen readers
        const p = player
        if (!p)
            return
        entry(playing ? i18n("Pause") : i18n("Play"), playing ? "media-playback-pause" : "media-playback-start", () => p.PlayPause())
        entry(i18n("Next"), "media-skip-forward", () => p.Next(), {enabled: p.canGoNext})
        entry(i18n("Previous"), "media-skip-backward", () => p.Previous(), {enabled: p.canGoPrevious})
        entry("", "", null, {separator: true})
    }
    function showMenu() {
        clear()
        mediaEntries()
        const url = model.LauncherUrlWithoutIcon, pinned = tasks.launcherPosition(url) !== -1
        if (model.CanLaunchNewInstance && !model.IsLauncher)
            entry(i18n("Open new window"), "window-new", () => tasks.requestNewInstance(here))
        if (model.IsLauncher)
            entry(i18n("Open"), model.decoration, () => tasks.requestActivate(here))
        if (String(url) !== "")
            entry(pinned ? i18n("Unpin from the bar") : i18n("Pin to the bar"), pinned ? "window-unpin" : "window-pin",
                  () => pinned ? tasks.requestRemoveLauncher(url) : tasks.requestAddLauncher(url))
        if (isWindow) {
            entry("", "", null, {separator: true})
            if (!several) {
                entry(model.IsMinimized ? i18n("Bring back") : i18n("Minimise"), "window-minimize", () => tasks.requestToggleMinimized(here), {enabled: model.IsMinimizable})
                entry(model.IsMaximized ? i18n("Restore size") : i18n("Maximise"), "window-maximize", () => tasks.requestToggleMaximized(here), {enabled: model.IsMaximizable})
            }
            entry(several ? i18n("Close all windows") : i18n("Close"), "window-close", () => tasks.requestClose(here), {enabled: several || model.IsClosable})
        }
        openMenu()
    }

    Component {
        id: line
        PlasmaExtras.MenuItem {}
    }
    PlasmaExtras.Menu {
        id: menu
        property bool open: false
        visualParent: button
        placement: Plasmoid.location === PlasmaCore.Types.TopEdge ? PlasmaExtras.Menu.BottomPosedLeftAlignedPopup : PlasmaExtras.Menu.TopPosedLeftAlignedPopup
        onStatusChanged: if (status === PlasmaExtras.Menu.Closed) open = false
    }

    KSvg.FrameSvgItem {
        anchors.fill: parent
        anchors.margins: 1
        imagePath: "widgets/tasks"
        prefix: button.model.IsDemandingAttention ? "attention" : button.model.IsActive ? "focus"
              : mouse.containsMouse || button.activeFocus ? "hover" : button.isWindow ? (button.model.IsMinimized ? "minimized" : "normal") : ""
        visible: prefix !== "" && String(prefix) !== ""
    }
    Rectangle {                      // a clear ring for people who use the keyboard
        anchors.fill: parent
        anchors.margins: 2
        visible: button.activeFocus
        color: "transparent"
        radius: 8
        border.width: 2
        border.color: Kirigami.Theme.highlightColor
    }

    Kirigami.Icon {
        id: picture
        readonly property real room: Math.min(button.width, button.height - (button.names ? caption.height + 1 : 0)) - 6
        // never between two sizes: icons stay sharp
        readonly property int size: room >= 48 ? 48 : room >= 32 ? 32 : room >= 28 ? 28 : room >= 22 ? 22 : 16
        anchors.horizontalCenter: parent.horizontalCenter
        y: button.names ? Math.round((button.height - size - caption.height - 1) / 2) : Math.round((button.height - size) / 2)
        width: size
        height: size
        source: button.model.decoration
        active: mouse.containsMouse
        scale: mouse.pressed ? 0.92 : 1
        Behavior on scale { NumberAnimation { duration: Kirigami.Units.shortDuration; easing.type: Easing.OutBack } }
        opacity: button.model.IsStartup ? 0.6 : 1
    }
    Rectangle {                      // how many are unread
        visible: button.unread > 0
        anchors { left: picture.horizontalCenter; leftMargin: Math.round(picture.size * 0.16); top: picture.top; topMargin: -3 }
        height: Math.round(number.implicitHeight + 1)
        width: Math.max(height, Math.round(number.implicitWidth + 8))
        radius: height / 2
        color: "#d92d3f"
        border.width: 1
        border.color: Qt.alpha("#ffffff", 0.75)
        PC.Label {
            id: number
            anchors.centerIn: parent
            text: button.unread > 99 ? i18n("99+") : button.unread
            textFormat: Text.PlainText
            color: "#ffffff"
            font.pointSize: Kirigami.Theme.smallFont.pointSize * 0.9
            font.bold: true
            Accessible.ignored: true
        }
    }
    Rectangle {                      // how far a job is
        visible: button.done >= 0
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 8; rightMargin: 8; bottomMargin: 1 }
        height: 4
        radius: 2
        color: Qt.alpha(Kirigami.Theme.textColor, 0.25)
        Rectangle {
            anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            width: Math.round(parent.width * Math.max(0, button.done) / 100)
            radius: 2
            color: Kirigami.Theme.highlightColor
        }
    }
    PC.Label {
        id: caption
        visible: button.names
        anchors.horizontalCenter: parent.horizontalCenter
        y: picture.y + picture.height + 1
        width: Math.min(implicitWidth, button.width - 6)
        height: Math.ceil(metrics.height)
        text: button.app
        textFormat: Text.PlainText
        elide: Text.ElideRight
        maximumLineCount: 1
        wrapMode: Text.NoWrap
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        font: Kirigami.Theme.smallFont
        color: Kirigami.Theme.textColor
        Accessible.ignored: true
        FontMetrics { id: metrics; font: caption.font }
    }
    Row {                            // one dot for each open window, three at most
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 1
        spacing: 3
        visible: button.several && button.done < 0
        Repeater {
            model: button.several ? Math.min(3, button.model.ChildCount) : 0
            Rectangle { width: 4; height: 3; radius: 1.5; color: Kirigami.Theme.highlightColor }
        }
    }

    MouseArea {
        id: mouse
        property point from
        property bool dragging: false
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
        onPressed: event => {
            from = Qt.point(event.x, event.y)
            dragging = false
            if (event.button === Qt.RightButton)
                button.showMenu()
        }
        onPositionChanged: event => {
            if (!(pressedButtons & Qt.LeftButton))
                return
            if (!dragging && Math.abs(event.x - from.x) + Math.abs(event.y - from.y) > Qt.styleHints.startDragDistance * 2)
                dragging = true
            if (!dragging)
                return
            const at = mapToItem(button.board, event.x, event.y), other = button.board.childAt(at.x, at.y)
            if (other && other !== button && other.index !== undefined)
                button.tasks.move(button.index, other.index)
        }
        onReleased: event => {
            if (dragging)
                button.tasks.syncLaunchers()
        }
        onClicked: event => {
            if (dragging)
                return
            if (event.button === Qt.LeftButton)
                button.use(event.modifiers)
            else if (event.button === Qt.MiddleButton)
                button.tasks.requestNewInstance(button.here)
        }
    }
    DropArea {                       // drop files on an app to open them with it
        anchors.fill: parent
        onEntered: drag => { drag.accepted = drag.hasUrls }
        onDropped: drop => {
            if (!drop.hasUrls)
                return
            const list = drop.urls
            if (list.length === 1 && String(list[0]).endsWith(".desktop"))
                button.tasks.requestAddLauncher(list[0])
            else
                button.tasks.requestOpenUrls(button.here, list)
            drop.accept(Qt.CopyAction)
        }
    }
    Component.onCompleted: Qt.callLater(tellPlace)
}
