// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// The FutureOS New Dawn login screen: one card of Future Glass over the wallpaper.
import QtQuick
import QtQuick.Controls.Basic

Item {
    id: screen
    width: 1280
    height: 800
    property bool typed: userModel.count === 0          // type the name instead of picking a picture
    property int session: Math.max(0, sessionModel.lastIndex)
    property bool busy: false
    readonly property color ink: "#f0f3f8"
    readonly property color soft: "#c3cbd6"
    readonly property string face: "Inter"
    LayoutMirroring.enabled: Qt.application.layoutDirection === Qt.RightToLeft
    LayoutMirroring.childrenInherit: true

    // KDE's own translations of these words, when they are there
    function say(text) {
        try { return i18nd("plasma-desktop-sddm-theme", text) } catch (e) { return text }
    }
    function enter() {
        const name = typed ? nameBox.text : users.currentItem ? users.currentItem.login : ""
        if (busy || !name)
            return
        busy = true
        wait.restart()
        note.text = ""
        sddm.login(name, password.text, session)
    }

    Connections {
        target: sddm
        function onLoginFailed() {
            screen.busy = false
            note.text = screen.say("Login Failed")
            password.text = ""
            password.forceActiveFocus()
            shake.restart()
        }
        function onLoginSucceeded() { fade.start() }
        function onInformationMessage(message) { note.text = message }
    }
    Timer { id: wait; interval: 20000; onTriggered: screen.busy = false }

    Rectangle { anchors.fill: parent; color: "#0d1022" }
    Image {
        anchors.fill: parent
        source: config.background
        fillMode: Image.Stretch
        asynchronous: true
        sourceSize: Qt.size(screen.width, screen.height)
    }

    Column {
        id: clock
        property date now: new Date()
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.max(16, (card.y - height) * 0.5)
        visible: card.y > 130
        Timer { interval: 5000; running: true; repeat: true; onTriggered: clock.now = new Date() }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: clock.now.toLocaleTimeString(Qt.locale(), Locale.ShortFormat)
            color: screen.ink; font.family: screen.face; font.pixelSize: 64; font.weight: Font.DemiBold
            style: Text.Raised; styleColor: "#66000000"
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: clock.now.toLocaleDateString(Qt.locale(), Locale.LongFormat)
            color: screen.ink; font.family: screen.face; font.pixelSize: 18
            style: Text.Raised; styleColor: "#66000000"
        }
    }

    Glass {
        id: card
        scene: screen
        picture: Qt.resolvedUrl(config.blurred)
        width: Math.min(440, screen.width - 32)
        height: body.height + 56
        x: (screen.width - width) / 2
        y: touch.item && touch.item.wanted ? 24 : Math.max(24, (screen.height - height) * 0.56)
        transform: Translate { id: nudge }
        SequentialAnimation {
            id: shake
            NumberAnimation { target: nudge; property: "x"; to: 10; duration: 60 }
            NumberAnimation { target: nudge; property: "x"; to: -8; duration: 80 }
            NumberAnimation { target: nudge; property: "x"; to: 0; duration: 90; easing.type: Easing.OutBack }
        }

        Column {
            id: body
            width: parent.width - 56
            x: 28
            y: 28
            spacing: 16

            ListView {
                id: users
                visible: !screen.typed
                width: Math.min(parent.width, Math.max(1, count) * 132)
                height: 138
                anchors.horizontalCenter: parent.horizontalCenter
                orientation: ListView.Horizontal
                clip: true
                model: userModel
                currentIndex: Math.max(0, userModel.lastIndex)
                highlightMoveDuration: 150
                activeFocusOnTab: count > 1
                Accessible.role: Accessible.List
                Accessible.name: screen.say("Log in as another user")
                onCurrentIndexChanged: { password.text = ""; note.text = "" }
                delegate: Item {
                    required property int index
                    required property string name
                    required property string realName
                    required property string icon
                    property string login: name
                    readonly property bool picked: ListView.isCurrentItem
                    width: 132
                    height: 138
                    opacity: picked ? 1 : 0.65
                    Accessible.role: Accessible.ListItem
                    Accessible.name: realName || name
                    Rectangle {
                        id: ringed
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 4
                        width: 92; height: 92; radius: 46
                        color: Qt.rgba(1, 1, 1, 0.14)
                        border.width: picked && users.activeFocus ? 3 : 1
                        border.color: picked && users.activeFocus ? "#ffffff" : Qt.rgba(1, 1, 1, 0.45)
                        Canvas {
                            id: portrait
                            property url from: icon
                            anchors.fill: parent
                            anchors.margins: 4
                            onAvailableChanged: loadImage(from)
                            onImageLoaded: requestPaint()
                            onPaint: {
                                const c = getContext("2d")
                                c.reset()
                                c.beginPath()
                                c.ellipse(0, 0, width, height)
                                c.clip()
                                if (isImageLoaded(from))
                                    c.drawImage(from, 0, 0, width, height)
                            }
                        }
                    }
                    Text {
                        anchors.top: ringed.bottom
                        anchors.topMargin: 10
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        elide: Text.ElideRight
                        text: realName || name
                        textFormat: Text.PlainText
                        color: screen.ink; font.family: screen.face; font.pixelSize: 17; font.weight: Font.DemiBold
                    }
                    MouseArea { anchors.fill: parent; onClicked: { users.currentIndex = index; password.forceActiveFocus() } }
                }
            }

            Box {
                id: nameBox
                visible: screen.typed
                width: parent.width
                label: screen.say("Username")
                onAccepted: password.forceActiveFocus()
            }

            Row {
                width: parent.width
                spacing: 10
                Box {
                    id: password
                    width: parent.width - go.width - parent.spacing
                    label: screen.say("Password")
                    echoMode: TextInput.Password
                    enabled: !screen.busy
                    focus: true
                    onAccepted: screen.enter()
                }
                Round {
                    id: go
                    strong: true
                    label: screen.say("Log In")
                    sign: "signs/go.svg"
                    onPressed: screen.enter()
                }
            }

            Text {
                id: note
                width: parent.width
                visible: text !== "" || keyboard.capsLock
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                color: "#ffc9b3"; font.family: screen.face; font.pixelSize: 14
                Accessible.role: Accessible.AlertMessage
                Accessible.name: shown
                readonly property string shown: text
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    visible: note.text === "" && keyboard.capsLock
                    text: screen.say("Caps Lock is on")
                    color: note.color; font: note.font
                }
            }

            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 14
                Round { label: screen.say("Sleep"); sign: "signs/sleep.svg"; visible: sddm.canSuspend; onPressed: sddm.suspend() }
                Round { label: screen.say("Restart"); sign: "signs/restart.svg"; visible: sddm.canReboot; onPressed: sddm.reboot() }
                Round { label: screen.say("Shut Down"); sign: "signs/power.svg"; visible: sddm.canPowerOff; onPressed: sddm.powerOff() }
                Round {
                    label: screen.say("Virtual Keyboard")
                    sign: "signs/keys.svg"
                    visible: touch.status === Loader.Ready
                    onPressed: { touch.item.wanted = !touch.item.wanted; password.forceActiveFocus() }
                }
            }

            Flow {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 18
                Link {
                    visible: userModel.count > 0
                    text: screen.typed ? screen.say("List Users") : screen.say("Other…")
                    onChosen: { screen.typed = !screen.typed; (screen.typed ? nameBox : password).forceActiveFocus() }
                }
                Link {
                    visible: sessions.count > 1
                    text: sessions.count > 0 && sessions.itemAt(screen.session) ? sessions.itemAt(screen.session).title : ""
                    onChosen: screen.session = (screen.session + 1) % sessions.count
                }
                Link {
                    visible: keyboard.layouts.length > 1
                    text: keyboard.layouts.length ? keyboard.layouts[keyboard.currentLayout].longName : ""
                    onChosen: keyboard.currentLayout = (keyboard.currentLayout + 1) % keyboard.layouts.length
                }
            }
        }
    }

    Repeater {                                           // only here to read the names of the sessions
        id: sessions
        model: sessionModel
        Item { required property string name; readonly property string title: name; visible: false }
    }
    Loader {
        id: touch
        source: "Touch.qml"
        width: Math.min(screen.width, 1100)
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
    }
    Rectangle {
        anchors.fill: parent
        color: "#000000"
        opacity: 0
        visible: opacity > 0
        NumberAnimation on opacity { id: fade; running: false; to: 1; duration: 250 }
    }
    Component.onCompleted: (typed ? nameBox : password).forceActiveFocus()
}
