import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

// One holder slot's default orientation on the new-batch form.
RowLayout {
    id: row

    required property int position
    // What the row starts with; the owner's changes replace it
    // The orientation carried over from the previous batch for this slot, if any
    property var carry: ({ rotation: 0, mirror: false })
    property int initialRotation: carry.rotation
    property bool initialMirror: carry.mirror
    readonly property int rotation: parseInt(rotationBox.currentText)
    readonly property bool mirrored: mirrorBox.checked

    objectName: "slotOrientation" + position
    Kirigami.FormData.label: qsTr("Holder slot %1:").arg(position)

    QQC2.ComboBox {
        id: rotationBox

        objectName: "slotRotation" + row.position
        model: bridge.rotationChoices
        displayText: qsTr("%1° more").arg(currentText)
        Component.onCompleted: currentIndex = Math.max(0, bridge.rotationChoices.indexOf(row.initialRotation))
    }
    QQC2.CheckBox {
        id: mirrorBox

        objectName: "slotMirror" + row.position
        text: qsTr("Mirror")
        Component.onCompleted: checked = row.initialMirror
    }
}
