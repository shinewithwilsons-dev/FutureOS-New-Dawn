// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// The live picture of one window. The desktop only films a window while this exists, so it costs nothing when no preview is open.
import QtQuick
import org.kde.pipewire as PipeWire
import org.kde.taskmanager as TaskManager

PipeWire.PipeWireSourceItem {
    required property string windowId
    allowDmaBuf: false          // without a graphics driver the shared pictures arrive slanted unless the width divides by 16
    nodeId: film.nodeId
    TaskManager.ScreencastingRequest { id: film; uuid: windowId }
}
