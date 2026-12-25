import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Kirigami.Dialog {
    id: dialog
    preferredWidth: Math.min(28 * Theme.gu, parent ? parent.width * 0.9 : 28 * Theme.gu)
    maximumWidth: preferredWidth
    // Keep centering independent of wrapped body and footer measurements.
    width: preferredWidth
    maximumHeight: parent ? parent.height * 0.9 : Infinity

    Kirigami.Theme.inherit: false
    Kirigami.Theme.backgroundColor: Theme.card
    Kirigami.Theme.alternateBackgroundColor: Theme.track
    Kirigami.Theme.textColor: Theme.text
    Kirigami.Theme.disabledTextColor: Theme.muted
    Kirigami.Theme.highlightColor: Theme.accent
    Kirigami.Theme.highlightedTextColor: Theme.accentText
    Kirigami.Theme.linkColor: Theme.accent

    background: Rectangle {
        objectName: "dialogSurface"
        radius: Theme.cardRadius
        color: Theme.card
        border.color: Theme.line
    }
    title: qsTr("Finish collection")
    padding: Theme.spacing
    Binding {
        target: dialog.header
        property: "leftPadding"
        value: dialog.leftPadding
    }
    standardButtons: Kirigami.Dialog.NoButton
    closePolicy: bridge.finishRunning ? QQC2.Popup.NoAutoClose : QQC2.Popup.CloseOnEscape
    onClosed: if (bridge.hasFinish && !bridge.finishRunning)
        bridge.dismissFinishCollection()
    // A new text keeps the Finish button off for a moment: the second click of a double click
    // must never approve a text nobody has read (the controller ignores such a go too)
    readonly property string shownText: bridge.finishText
    onShownTextChanged: readPause.restart()
    Timer {
        id: readPause
        objectName: "finishReadPause"
        interval: bridge.finishGoPauseMs
    }
    ColumnLayout {
        spacing: Theme.spacing
        QQC2.Label {
            color: Theme.text
            font.pixelSize: Theme.fontBody
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            objectName: "finishCollectionText"
            textFormat: Text.PlainText
            text: bridge.finishText
        }
        QQC2.ProgressBar {
            Layout.fillWidth: true
            visible: bridge.finishRunning || bridge.finishChecking || !bridge.hasFinish
            indeterminate: true
        }
    }
    footer: QQC2.Control {
        id: footer
        padding: Theme.spacing
        contentItem: GridLayout {
            columns: footer.availableWidth >= removeButton.implicitWidth + stopButton.implicitWidth + columnSpacing ? 2 : 1
            columnSpacing: Theme.spacingSmall
            PillButton {
                id: stopButton
                Layout.alignment: Qt.AlignLeft
                flat: true
                objectName: "finishCollectionClose"
                // finishing is not stopped half way: the removal is short and resumes if cut off
                enabled: !bridge.finishRunning
                icon.name: bridge.finishDone ? "dialog-close" : "dialog-cancel"
                text: bridge.finishDone || (bridge.hasFinish && !bridge.finishReady) ? qsTr("Close") : qsTr("Cancel")
                onClicked: dialog.close()
            }
            PillButton {
                id: removeButton
                Layout.alignment: Qt.AlignRight
                objectName: "finishCollectionConfirm"
                visible: bridge.finishReady
                enabled: !readPause.running
                text: qsTr("Finish and remove working scans")
                icon.name: "edit-delete"
                danger: true
                highlighted: true
                onClicked: bridge.confirmFinishCollection()
            }
        }
    }
}
