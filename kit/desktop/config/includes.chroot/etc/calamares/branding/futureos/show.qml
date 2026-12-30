// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// What is shown while FutureOS New Dawn is being installed.
import QtQuick
import calamares.slideshow 1.0
import io.calamares.core 1.0
import io.calamares.ui 1.0

Presentation {
    id: presentation
    readonly property bool dark: Branding.styleString(Branding.SidebarText) !== "#20262f"
    readonly property color ink: Branding.styleString(Branding.SidebarText)
    // What the partition step really did, not what is usual: the disk with the system on it has a LUKS name, or it hasn't.
    // The list only exists once that step has run; until then nothing is said about it.
    property string disk: "unknown"
    function look() {
        const parts = Global.value("partitions")
        if (!parts || !parts.length)
            return
        for (let i = 0; i < parts.length; ++i)
            if (parts[i].mountPoint === "/")
                disk = parts[i].luksMapperName ? "encrypted" : "open"
    }
    onDiskChanged: console.log("future-os slides: the system disk is", disk)

    Rectangle {                      // the installer gives this picture a plain white ground of its own
        parent: presentation
        anchors.fill: parent
        z: -1
        gradient: Gradient {
            GradientStop { position: 0; color: presentation.dark ? "#3c2a28" : "#fdeee4" }
            GradientStop { position: 0.5; color: presentation.dark ? "#2d2430" : "#fbeef2" }
            GradientStop { position: 1; color: presentation.dark ? "#1c2638" : "#e6eefb" }
        }
    }

    Timer {
        interval: 9000
        running: presentation.activatedInCalamares
        repeat: true
        onTriggered: { presentation.look(); presentation.goToNextSlide() }
    }

    component Page: Slide {
        id: page
        property string head
        property string words
        property string sign
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 40, 600)
            height: Math.min(parent.height - 24, all.implicitHeight + 56)
            radius: 22
            color: presentation.dark ? "#b01a1f28" : "#c8ffffff"
            border.width: 1
            border.color: presentation.dark ? "#38ffffff" : "#ffffff"
            Column {
                id: all
                anchors.centerIn: parent
                width: parent.width - 64
                spacing: 12
                Image {
                    anchors.horizontalCenter: parent.horizontalCenter
                    source: page.sign
                    width: 104
                    height: 104
                    sourceSize: Qt.size(208, 208)
                }
                Text {
                    width: parent.width
                    text: page.head
                    color: presentation.ink
                    font.pixelSize: 25
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }
                Text {
                    width: parent.width
                    text: page.words
                    color: presentation.ink
                    font.pixelSize: 15
                    lineHeight: 1.25
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }
            }
        }
    }

    Page {
        sign: "logo.png"
        head: qsTr("Welcome to FutureOS New Dawn")
        words: qsTr("You can leave the computer to it now. It tells you when everything is ready.")
    }
    Page {
        sign: "/usr/share/icons/hicolor/scalable/apps/future-office.svg"
        head: qsTr("Your office is already here")
        words: qsTr("Write, Sheets, Slides, Mail, Notes and a calculator. They open your Word, Excel and PowerPoint files too.")
    }
    Page {
        sign: presentation.disk === "encrypted" ? "sign-lock.png" : "/usr/share/icons/hicolor/scalable/apps/future-shield.svg"
        head: presentation.disk === "encrypted" ? qsTr("Your disk is encrypted") : qsTr("Protected from day one")
        words: presentation.disk === "encrypted" ? qsTr("The computer asks for your passphrase each time it starts. Keep it somewhere safe: nobody can open your files without it, and nobody can get it back for you.")
                                                 : qsTr("Future Shield checks downloads and USB drives, and locks threats away in the Vault.")
    }
    Page {
        sign: "/usr/share/icons/hicolor/scalable/apps/future-orb.svg"
        head: qsTr("Meet Ultron")
        words: qsTr("Press Meta+Space and ask your assistant, by typing or by voice.")
    }
    Page {
        sign: "/usr/share/icons/hicolor/scalable/apps/future-welcome.svg"
        head: qsTr("Bring your Windows files")
        words: qsTr("After the installation, Future Welcome can copy your files and bookmarks from Windows.")
    }

    function onActivate() { presentation.currentSlide = 0; look() }
    function onLeave() { }
}
