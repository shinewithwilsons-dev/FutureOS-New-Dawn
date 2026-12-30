// SPDX-FileCopyrightText: © 2026 Toparma Ltd
// A piece of Future Glass: the blurred wallpaper seen through a tinted, light-edged sheet.
import QtQuick

Canvas {
    id: glass
    property url picture
    property Item scene
    property real radius: 26
    property real tint: 0.62

    function repaint() { if (available) requestPaint() }
    onPictureChanged: loadImage(picture)
    onImageLoaded: repaint()
    onAvailableChanged: loadImage(picture)
    onWidthChanged: repaint()
    onHeightChanged: repaint()
    onXChanged: repaint()
    onYChanged: repaint()

    onPaint: {
        const c = getContext("2d"), r = Math.min(radius, height / 2), w = width, h = height
        const at = mapToItem(scene, 0, 0)
        function shape(i) {
            c.beginPath()
            c.roundedRect(i, i, w - 2 * i, h - 2 * i, r - i, r - i)
        }
        c.reset()
        c.save()
        shape(0)
        c.clip()
        if (isImageLoaded(picture))
            c.drawImage(picture, -at.x, -at.y, scene.width, scene.height)
        c.fillStyle = Qt.rgba(0.086, 0.102, 0.133, tint)
        c.fillRect(0, 0, w, h)
        const top = c.createLinearGradient(0, 0, 0, Math.min(h, 60))
        top.addColorStop(0, "rgba(255,255,255,0.12)")
        top.addColorStop(1, "rgba(255,255,255,0)")
        c.fillStyle = top
        c.fillRect(0, 0, w, h)
        c.restore()
        const edge = c.createLinearGradient(0, 0, 0, h)
        edge.addColorStop(0, "rgba(255,255,255,0.50)")
        edge.addColorStop(0.5, "rgba(255,255,255,0.14)")
        edge.addColorStop(1, "rgba(255,255,255,0.22)")
        shape(0.75)
        c.lineWidth = 1.2
        c.strokeStyle = edge
        c.stroke()
    }
}
