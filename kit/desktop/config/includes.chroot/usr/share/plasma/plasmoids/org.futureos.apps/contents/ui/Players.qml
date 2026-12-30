// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// Everything that is playing on this computer (MPRIS): music, films, web pages.
import QtQuick
import org.kde.plasma.private.mpris as Mpris

Mpris.Mpris2Model {
    readonly property int playing: Mpris.PlaybackStatus.Playing
}
