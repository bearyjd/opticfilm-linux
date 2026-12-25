import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

// The start page's title: the app icon, the name over the icon's two bars, and one plain sentence.
RowLayout {
    objectName: "startHeader"
    spacing: Theme.spacing

    Image {
        objectName: "startHeaderIcon"
        source: Theme.appIcon
        sourceSize: Qt.size(3 * Theme.gu, 3 * Theme.gu)
        Layout.preferredWidth: 3 * Theme.gu
        Layout.preferredHeight: 3 * Theme.gu
        Accessible.ignored: true
    }
    ColumnLayout {
        Layout.fillWidth: true
        spacing: Math.round(Theme.spacingSmall / 3)
        Kirigami.Heading {
            id: title
            objectName: "startHeaderTitle"
            text: qsTr("OpticFilm Linux")
            level: 1
            font.family: Theme.displayFont
            font.pixelSize: Theme.fontHeading
            font.weight: Theme.displayWeight
        }
        SunsetBars {
            Layout.preferredWidth: title.implicitWidth
        }
        QQC2.Label {
            Layout.fillWidth: true
            font.pixelSize: Theme.fontBody
            text: qsTr("Scan four-slide trays, review the results and export finished slides.")
            color: Theme.muted
            wrapMode: Text.WordWrap
        }
    }
}
