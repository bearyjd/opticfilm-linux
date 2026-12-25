import QtQuick

// The two rounded bars under the picture in the app icon. Decoration only: never put it near a photo.
Column {
    id: bars
    property real barHeight: Math.max(3, Math.round(Theme.gu / 6))
    spacing: Math.max(2, Math.round(barHeight * 0.75))
    Accessible.ignored: true

    Rectangle {
        width: bars.width
        height: bars.barHeight
        radius: height / 2
        color: Theme.sunsetPink
    }
    Rectangle {
        width: Math.round(bars.width * 0.73)
        height: bars.barHeight
        radius: height / 2
        color: Theme.sunsetOrange
    }
}
