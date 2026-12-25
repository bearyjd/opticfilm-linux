import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2

// The suggestion under "What do you know" on the new-batch form: the description and date the
// text suggests, the date choices and the buttons that apply them. A field it fills counts as the
// app's and keeps following the text (N6).
ColumnLayout {
    // The new-batch page and the two fields the suggestion fills
    required property Item page
    required property Item descriptionField
    required property Item dateField

    objectName: "newBatchGuess"
    // Hidden while nothing is suggested; then its Repeaters have no delegates either
    visible: page.guess.description !== ""
    spacing: Theme.spacingSmall
    Layout.maximumWidth: Theme.gu * 28
    QQC2.Label {
        objectName: "newBatchGuessText"
        Layout.fillWidth: true
        font.pixelSize: Theme.fontBody
        color: Theme.text
        wrapMode: Text.WordWrap
        text: page.pendingDate === "" ? qsTr("Suggestion: use what you typed as the description. No date yet.") : qsTr("Suggestion: use what you typed as the description, date %1.").arg(page.choiceLabel(page.pendingDate))
    }
    Flow {
        objectName: "newBatchGuessChips"
        visible: page.guessChoices.length > 1
        Layout.fillWidth: true
        spacing: Theme.spacingSmall
        Repeater {
            objectName: "newBatchGuessRepeater"
            // no delegates while the row is hidden: a hidden layout must not keep live Repeaters
            model: page.guess.description !== "" && page.guessChoices.length > 1 ? page.guessChoices : []
            delegate: QQC2.Button {
                required property string modelData
                objectName: "newBatchGuessChip"
                property string value: modelData
                text: page.choiceLabel(modelData)
                checkable: true
                checked: modelData === page.pendingDate
                highlighted: checked
                Accessible.name: qsTr("Use the date %1").arg(text)
                onClicked: page.pickGuess(modelData)
            }
        }
    }
    Repeater {
        model: page.guess.description !== "" ? page.guess.notes : []
        delegate: QQC2.Label {
            required property string modelData
            objectName: "newBatchGuessNote"
            Layout.fillWidth: true
            font.pixelSize: Theme.fontBody
            color: Theme.muted
            wrapMode: Text.WordWrap
            text: modelData
        }
    }
    Flow {
        Layout.fillWidth: true
        spacing: Theme.spacingSmall
        PillButton {
            objectName: "newBatchGuessApply"
            text: qsTr("Use suggestion")
            icon.name: "dialog-ok-apply"
            QQC2.ToolTip.text: qsTr("Fills the empty description and date. Never changes what you typed.")
            onClicked: page.applyGuess()
        }
        PillButton {
            objectName: "newBatchGuessReplaceDescription"
            visible: descriptionField.text !== "" && descriptionField.text !== page.guess.description
            text: qsTr("Replace my description")
            onClicked: {
                page.autoDescription = page.guess.description;
                descriptionField.text = page.autoDescription;
                page.followsSuggestion = true;
            }
        }
        PillButton {
            objectName: "newBatchGuessReplaceDate"
            visible: page.pendingDate !== "" && dateField.dateText !== "" && dateField.dateText !== page.pendingDate
            text: qsTr("Replace my date")
            onClicked: {
                page.autoDate = page.pendingDate;
                dateField.setDate(page.autoDate);
                page.followsSuggestion = true;
            }
        }
    }
}
