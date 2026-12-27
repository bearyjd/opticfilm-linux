import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import QtQuick.Dialogs
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page
    objectName: "startPage"
    property url parentFolder: ""
    property url exportFolder: ""
    // Switch collection: the batch just closed, held by the bridge while this form is open, so it
    // never changes under the form. Empty for an ordinary new batch.
    readonly property var carry: bridge.switchCarry
    readonly property bool switching: carry.path !== undefined
    // Fixed for the form's life: the start page has no scanner session to ask again
    readonly property bool showsScan: switching && carry.scanReady === true
    // Demo mode keeps its fake scans away from real batches: no carried folder, the demo resolution
    readonly property bool carriesFolder: switching && bridge.demoDpi === 0
    readonly property int startDpi: carriesFolder ? carry.dpi : bridge.defaultDpi
    // A resolution the five choices do not hold is added, not lost
    readonly property var dpiOptions: bridge.dpiChoices.indexOf(startDpi) < 0 ? bridge.dpiChoices.concat([startDpi]) : bridge.dpiChoices
    // The turn and mirror a holder slot row starts with
    function slotCarry(position) {
        const entry = switching ? carry.slots.find(slot => slot.position === position) : undefined;
        return entry !== undefined ? entry : {
            rotation: 0,
            mirror: false
        };
    }
    readonly property string automaticExportProblem: autoExportSwitch.checked ? bridge.automaticExportProblem : ""
    readonly property var automaticExportInputs: [autoExportSwitch.checked, parentFolder.toString(), nameField.text, exportFolder.toString()]
    readonly property string dateText: dateField.dateText
    // Create stays disabled while the date is invalid
    readonly property string dateProblem: dateField.dateProblem
    readonly property bool showDateProblem: dateField.showDateProblem
    readonly property string dateHelp: qsTr("A guess is fine. Saved as approximate.")
    // What the bridge proposes for the text in "What do you know"; asking it changes nothing
    readonly property var guess: bridge.guessBatch(knowField.text)
    // The date Use suggestion would apply: the default, or the chip the owner picked
    property string pendingDate: ""
    // The date of the previous guess: editing the text keeps a picked chip while the parsed date is unchanged
    // and the chip is still offered (a rewrite can keep the date but drop its alternatives)
    property string guessDate: ""
    onGuessChanged: {
        fillName();
        if (guess.date !== guessDate || (pendingDate !== "" && pendingDate !== guess.date && guess.alternatives.indexOf(pendingDate) < 0)) {
            guessDate = guess.date;
            pendingDate = guess.date;
        }
    }
    // The default (when it is not already one of the alternatives) followed by the alternatives
    readonly property var guessChoices: guess.date === "" || guess.alternatives.indexOf(guess.date) >= 0 ? guess.alternatives : [guess.date].concat(guess.alternatives)
    readonly property var monthNames: [qsTr("Jan"), qsTr("Feb"), qsTr("Mar"), qsTr("Apr"), qsTr("May"), qsTr("Jun"), qsTr("Jul"), qsTr("Aug"), qsTr("Sep"), qsTr("Oct"), qsTr("Nov"), qsTr("Dec")]

    function choiceLabel(text) {
        const parts = text.split("-");
        return parts.length > 1 ? monthNames[parseInt(parts[1], 10) - 1] + " " + parts[0] : parts[0];
    }
    function pickGuess(value) {
        pendingDate = value;
    }
    // Fills only the fields the owner left empty; typed values stay as they are
    function applyGuess() {
        if (descriptionField.text === "")
            descriptionField.text = guess.description;
        if (pendingDate !== "" && dateField.dateText === "")
            dateField.setDate(pendingDate);
        fillName();
    }
    // The Name this page last filled in itself; a Name that still equals it is a guess, not typed
    property string guessedName: ""
    // Set once the form's fields exist; property handlers can fire while the page is still loading
    property bool formReady: false
    // True once the page has filled something in itself; shows the hint under the form
    property bool prefilled: false
    // Fills the Name only while it is empty or still our own earlier guess
    function fillName() {
        if (!formReady || (nameField.text !== "" && nameField.text !== guessedName))
            return;
        const parts = decodeURIComponent(parentFolder.toString()).split("/").filter(part => part !== "");
        // Switching: the Name follows the Collection; nothing is guessed from notes or folders
        guessedName = switching ? collectionField.text : bridge.guessBatchName(knowField.text, parts.length > 0 ? parts[parts.length - 1] : "");
        nameField.text = guessedName;
        if (guessedName !== "")
            prefilled = true;
    }
    onParentFolderChanged: fillName()
    // Asks whether the export folder already holds another batch; the folder Switch collection
    // carries is the closed batch's own on purpose, so it is not asked about
    function checkExportFolder() {
        const carried = switching && exportFolder.toString() === carry.exportFolder;
        bridge.checkExportFolder(carried ? "" : exportFolder.toString());
    }
    onExportFolderChanged: checkExportFolder()
    onAutomaticExportInputsChanged: bridge.checkAutomaticExport(...automaticExportInputs)
    readonly property var batchNameInputs: [parentFolder.toString(), nameField.text]
    onBatchNameInputsChanged: bridge.checkBatchName(...batchNameInputs)
    Component.onCompleted: {
        // A new batch never starts with the previous batch's collection, filing fields or export
        // folder: they filed a new batch's pictures into the old collection (owner's session,
        // 2026-12-25). Switch collection carries what it needs on purpose.
        exportFolder = switching ? carry.exportFolder : "";
        if (carriesFolder)
            parentFolder = carry.parent;
        formReady = true;
        checkExportFolder(); // drops the answer about an earlier form
        bridge.checkBatchName(...batchNameInputs); // drops the answer about an earlier form
        if (!switching)
            bridge.requestParentPrefill();
    }
    Connections {
        target: bridge
        // An empty answer is the reset before a new one; a chosen folder is never replaced
        function onPrefillParentChanged() {
            if (bridge.prefillParent !== "" && page.parentFolder.toString() === "")
                page.parentFolder = bridge.prefillParent;
        }
    }
    background: Rectangle {
        color: Theme.window
    }
    padding: Theme.spacing
    verticalScrollBarPolicy: QQC2.ScrollBar.AlwaysOn

    title: qsTr("OpticFilm Linux")
    FolderDialog {
        id: folderDialog
        title: qsTr("Choose where the new batch folder goes")
        onAccepted: page.parentFolder = selectedFolder
    }
    FolderDialog {
        id: exportFolderDialog
        title: qsTr("Export to folder")
        onAccepted: page.exportFolder = selectedFolder
    }
    ColumnLayout {
        spacing: Theme.spacing
        ErrorBanner {
            Layout.fillWidth: true
        }
        StartHeader {
            Layout.fillWidth: true
        }
        Kirigami.Heading {
            text: page.switching ? qsTr("Switch collection") : qsTr("New batch")
            level: 2
            font.family: Theme.displayFont
            font.weight: Theme.displayWeight
        }
        Card {
            objectName: "newBatchCard"
            Layout.fillWidth: true
            contentItem: Kirigami.FormLayout {
                Layout.fillWidth: true
                RowLayout {
                    Kirigami.FormData.label: qsTr("Folder:")
                    QQC2.Label {
                        color: Theme.text
                        font.pixelSize: Theme.fontBody
                        text: page.parentFolder.toString() === "" ? qsTr("(none chosen)") : decodeURIComponent(page.parentFolder.toString().replace("file://", ""))
                        elide: Text.ElideMiddle
                        Layout.maximumWidth: Theme.gu * 24
                    }
                    PillButton {
                        text: qsTr("Browse…")
                        icon.name: "folder-open"
                        onClicked: folderDialog.open()
                    }
                }
                QQC2.TextArea {
                    id: knowField
                    objectName: "newBatchKnow"
                    Kirigami.FormData.label: qsTr("What do you know about this batch?")
                    Kirigami.FormData.labelAlignment: Qt.AlignTop
                    placeholderText: qsTr("e.g. Maine trip, summer 1974, Kodachrome, Grandma's camera")
                    wrapMode: TextEdit.Wrap
                    Layout.fillWidth: true
                    Layout.maximumWidth: Theme.gu * 28
                    // Kirigami.FormLayout sizes rows from implicitHeight and ignores Layout.preferredHeight
                    implicitHeight: Theme.gu * 6
                    // a huge paste would make every keystroke slow
                    readonly property int maximumTextLength: 20000
                    onTextChanged: if (length > maximumTextLength) remove(maximumTextLength, length)
                    Accessible.name: qsTr("What do you know about this batch?")
                    Accessible.description: qsTr("Type what you know; a description and an estimated date are suggested below. Ctrl+Enter uses the suggestion.")
                    // Tab moves on instead of typing a tab character
                    Keys.onTabPressed: nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
                    Keys.onBacktabPressed: nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
                    Keys.onPressed: event => {
                        if ((event.modifiers & Qt.ControlModifier) && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
                            page.applyGuess();
                            event.accepted = true;
                        }
                    }
                }
                ColumnLayout {
                    objectName: "newBatchGuess"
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
                            model: page.guessChoices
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
                        model: page.guess.notes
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
                            onClicked: descriptionField.text = page.guess.description
                        }
                        PillButton {
                            objectName: "newBatchGuessReplaceDate"
                            visible: page.pendingDate !== "" && dateField.dateText !== "" && dateField.dateText !== page.pendingDate
                            text: qsTr("Replace my date")
                            onClicked: dateField.setDate(page.pendingDate)
                        }
                    }
                }
                QQC2.Label {
                    objectName: "newBatchPrefillHint"
                    visible: page.prefilled
                    font.pixelSize: Theme.fontBody
                    text: qsTr("Filled from your last batch and your notes; edit anything.")
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.TextField {
                    id: nameField
                    objectName: "newBatchName"
                    Kirigami.FormData.label: qsTr("Name:")
                    placeholderText: qsTr("Family trips")
                }
                QQC2.Label {
                    objectName: "newBatchNameTaken"
                    visible: bridge.nameTakenProblem !== ""
                    text: bridge.nameTakenProblem
                    textFormat: Text.PlainText
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: text
                    color: Kirigami.Theme.negativeTextColor
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.TextField {
                    id: descriptionField
                    objectName: "newBatchDescription"
                    Kirigami.FormData.label: qsTr("Description:")
                    placeholderText: qsTr("e.g. Lake trip, Grandpa's 70th")
                    maximumLength: 500
                    Accessible.name: qsTr("Description")
                }
                EstimatedDateField {
                    id: dateField
                    Kirigami.FormData.label: qsTr("Date (estimate):")
                    namePrefix: "newBatch"
                    help: page.dateHelp
                }
                QQC2.Label {
                    objectName: "newBatchDateError"
                    visible: page.showDateProblem
                    text: page.dateProblem
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: page.dateProblem
                    color: Kirigami.Theme.negativeTextColor
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.Label {
                    font.pixelSize: Theme.fontBody
                    text: page.dateHelp
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.TextField {
                    id: collectionField
                    objectName: "newBatchCollection"
                    Kirigami.FormData.label: qsTr("Collection:")
                    placeholderText: qsTr("Optional folder name")
                    onTextChanged: if (page.switching) page.fillName()
                    Component.onCompleted: if (page.switching) forceActiveFocus()
                }
                QQC2.SpinBox {
                    id: boxField
                    objectName: "newBatchBox"
                    Kirigami.FormData.label: qsTr("Box:")
                    from: 1
                    to: 999999
                    value: 1
                    editable: true
                }
                QQC2.TextField {
                    id: sectionField
                    objectName: "newBatchSection"
                    Kirigami.FormData.label: qsTr("Section:")
                    text: "a"
                    validator: RegularExpressionValidator {
                        regularExpression: /[a-f]|0[1-9]|[1-9][0-9]/
                    }
                }
                QQC2.SpinBox {
                    id: sectionSizeField
                    objectName: "newBatchSectionSize"
                    Kirigami.FormData.label: qsTr("Slides per section:")
                    from: 1
                    to: 999
                    value: 140
                    editable: true
                    Component.onCompleted: if (page.switching) value = page.carry.sectionSize
                }
                QQC2.TextField {
                    id: albumField
                    objectName: "newBatchAlbum"
                    Kirigami.FormData.label: qsTr("Album:")
                    placeholderText: qsTr("Optional")
                }
                QQC2.ComboBox {
                    id: dpiBox
                    objectName: "newBatchDpi"
                    Kirigami.FormData.label: qsTr("Resolution (dpi):")
                    model: page.dpiOptions.map(dpi => ({
                                value: dpi
                            }))
                    textRole: "value"
                    valueRole: "value"
                    enabled: bridge.demoDpi === 0
                    Component.onCompleted: currentIndex = Math.max(0, page.dpiOptions.indexOf(page.startDpi))
                }
                RowLayout {
                    Kirigami.FormData.label: qsTr("Export folder:")
                    QQC2.Label {
                        color: Theme.text
                        font.pixelSize: Theme.fontBody
                        text: page.exportFolder.toString() === "" ? qsTr("(choose later)") : decodeURIComponent(page.exportFolder.toString().replace("file://", ""))
                        elide: Text.ElideMiddle
                        Layout.maximumWidth: Theme.gu * 24
                    }
                    PillButton {
                        text: qsTr("Browse…")
                        icon.name: "folder-open"
                        onClicked: exportFolderDialog.open()
                    }
                }
                QQC2.Label {
                    objectName: "exportFolderNote"
                    color: Theme.warn
                    font.pixelSize: Theme.fontBody
                    visible: text !== ""
                    text: bridge.exportFolderNote
                    wrapMode: Text.Wrap
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.ComboBox {
                    id: exportFormatBox
                    objectName: "newBatchExportFormat"
                    Kirigami.FormData.label: qsTr("Export format:")
                    model: [
                        {
                            key: "jpeg",
                            label: qsTr("JPEG")
                        },
                        {
                            key: "png8",
                            label: qsTr("8-bit PNG")
                        },
                        {
                            key: "tiff16",
                            label: qsTr("16-bit TIFF (best quality)")
                        }
                    ]
                    textRole: "label"
                    valueRole: "key"
                    Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.switching ? page.carry.exportFormat : bridge.lastExportFormat))
                }
                QQC2.ComboBox {
                    id: jpegSizeBox
                    objectName: "newBatchJpegSize"
                    Kirigami.FormData.label: qsTr("JPEG size:")
                    model: [
                        {
                            key: "full",
                            label: qsTr("Full size")
                        },
                        {
                            key: "3600",
                            label: qsTr("3600 dpi size")
                        }
                    ]
                    textRole: "label"
                    valueRole: "key"
                    enabled: exportFormatBox.currentValue === "jpeg"
                    Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.switching ? page.carry.jpegSize : bridge.lastExportJpegSize))
                }
                QQC2.Switch {
                    id: autoExportSwitch
                    objectName: "newBatchAutoExport"
                    Kirigami.FormData.label: qsTr("Automatic export:")
                    text: qsTr("Export JPEGs after each tray")
                    checked: bridge.autoExportDefault
                    Component.onCompleted: if (page.switching) checked = page.carry.autoExport
                }
                QQC2.Label {
                    color: Theme.text
                    font.pixelSize: Theme.fontBody
                    visible: autoExportSwitch.checked
                    text: keepRawBox.checked ? qsTr("Raw scans are kept after automatic export.") : qsTr("Raw data is kept until you check and free the first tray. Later trays are freed after verification.")
                    wrapMode: Text.Wrap
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.CheckBox {
                    id: keepRawBox
                    objectName: "newBatchKeepRaw"
                    text: qsTr("Keep raw scans after export")
                    checked: bridge.defaultKeepRaw
                    Component.onCompleted: if (page.switching) checked = page.carry.keepRaw
                }
                QQC2.Label {
                    color: Theme.text
                    font.pixelSize: Theme.fontBody
                    objectName: "automaticExportProblem"
                    visible: page.automaticExportProblem !== ""
                    text: page.automaticExportProblem
                    wrapMode: Text.Wrap
                    Layout.maximumWidth: Theme.gu * 28
                }
                RowLayout {
                    Kirigami.FormData.label: qsTr("Slide orientation:")
                    QQC2.ComboBox {
                        id: rotationBox
                        objectName: "newBatchRotation"
                        model: bridge.rotationChoices
                        displayText: qsTr("%1° clockwise").arg(currentText)
                        Component.onCompleted: if (page.switching) currentIndex = Math.max(0, bridge.rotationChoices.indexOf(page.carry.rotation))
                    }
                    QQC2.CheckBox {
                        id: mirrorBox
                        objectName: "newBatchMirror"
                        text: qsTr("Mirror")
                        Component.onCompleted: if (page.switching) checked = page.carry.mirror
                    }
                }
                QQC2.Label {
                    font.pixelSize: Theme.fontBody
                    text: qsTr("Scan one tray first and check; you can change it later.")
                    color: Theme.muted
                }
                QQC2.CheckBox {
                    id: slotsBox
                    objectName: "slotOrientationsToggle"
                    text: qsTr("Some holder slots are always loaded differently")
                    // Slots above the fourth have no row; they are kept whatever the owner does here
                    Component.onCompleted: if (page.switching) checked = page.carry.slots.some(slot => slot.position <= 4)
                }
                SlotRow {
                    id: slot1
                    position: 1
                    initialRotation: page.slotCarry(1).rotation
                    initialMirror: page.slotCarry(1).mirror
                    visible: slotsBox.checked
                }
                SlotRow {
                    id: slot2
                    position: 2
                    initialRotation: page.slotCarry(2).rotation
                    initialMirror: page.slotCarry(2).mirror
                    visible: slotsBox.checked
                }
                SlotRow {
                    id: slot3
                    position: 3
                    initialRotation: page.slotCarry(3).rotation
                    initialMirror: page.slotCarry(3).mirror
                    visible: slotsBox.checked
                }
                SlotRow {
                    id: slot4
                    position: 4
                    initialRotation: page.slotCarry(4).rotation
                    initialMirror: page.slotCarry(4).mirror
                    visible: slotsBox.checked
                }
                QQC2.Label {
                    font.pixelSize: Theme.fontBody
                    visible: slotsBox.checked
                    text: qsTr("Applied to that slot in every tray, on top of the slide orientation above. Your own changes to a slide still apply on top.")
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.Label {
                    objectName: "switchNotReady"
                    visible: page.switching && !page.showsScan
                    font.pixelSize: Theme.fontBody
                    text: page.carry.readonly === true ? qsTr("Creates the batch.") : qsTr("Creates the batch. The scanner is not ready, so nothing is scanned.")
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                PillButton {
                    objectName: "createBatch"
                    text: page.showsScan ? qsTr("Scan") : qsTr("Create batch")
                    icon.name: page.showsScan ? "scanner" : "document-new"
                    highlighted: true
                    // Enter never carries a scan: while the button reads Scan it does nothing (Space and a
                    // click still work); when it only creates, Enter clicks it as before.
                    enterInstead: page.showsScan ? () => {} : null
                    enabled: !bridge.creating && page.parentFolder.toString() !== "" && nameField.text.trim() !== "" && page.dateProblem === "" && page.automaticExportProblem === "" && bridge.nameTakenProblem === ""
                    onClicked: {
                        // Only a click on a button that says Scan may carry a scan
                        if (page.showsScan)
                            bridge.armSwitchScan();
                        // hidden slot rows do not count: the owner said all slots are loaded alike
                        const slots = slotsBox.checked ? [slot1, slot2, slot3, slot4] : [];
                        bridge.newBatch(page.parentFolder.toString(), nameField.text, albumField.text, page.dateText, dpiBox.currentValue, parseInt(rotationBox.currentText), mirrorBox.checked, slots.map(s => s.rotation), slots.map(s => s.mirrored), page.exportFolder.toString(), exportFormatBox.currentValue, jpegSizeBox.currentValue, collectionField.text, boxField.value, sectionField.text, sectionSizeField.value, autoExportSwitch.checked, keepRawBox.checked, descriptionField.text);
                    }
                }
                PillButton {
                    objectName: "switchCollectionCancel"
                    visible: page.switching
                    enabled: !bridge.creating
                    text: qsTr("Back to %1").arg(page.carry.name)
                    icon.name: "go-previous"
                    onClicked: bridge.cancelSwitchCollection()
                }
            }
        }

        Kirigami.Heading {
            text: qsTr("Recent batches")
            level: 2
            font.family: Theme.displayFont
            font.weight: Theme.displayWeight
        }
        QQC2.Label {
            font.pixelSize: Theme.fontBody
            visible: bridge.recentBatches.length === 0
            text: qsTr("Batches you open or create will be listed here.")
            color: Theme.muted
        }
        Repeater {
            model: bridge.recentBatches
            delegate: Card {
                objectName: "recentBatchCard"
                required property var modelData
                Layout.fillWidth: true
                contentItem: RowLayout {
                    spacing: Theme.spacingSmall
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        QQC2.Label {
                            color: modelData.exists ? Theme.text : Theme.muted
                            font.pixelSize: Theme.fontBody
                            text: modelData.name
                            font.bold: true
                        }
                        QQC2.Label {
                            font.pixelSize: Theme.fontBody
                            text: modelData.exists ? modelData.path : qsTr("%1 — not found").arg(modelData.path)
                            elide: Text.ElideMiddle
                            Layout.fillWidth: true
                            color: Theme.muted
                        }
                    }
                    PillButton {
                        text: qsTr("Open")
                        enabled: modelData.exists
                        onClicked: bridge.openBatch(modelData.path, false)
                    }
                    PillButton {
                        text: qsTr("Open read-only")
                        enabled: modelData.exists
                        onClicked: bridge.openBatch(modelData.path, true)
                    }
                    QQC2.ToolButton {
                        icon.name: "list-remove"
                        QQC2.ToolTip.text: qsTr("Remove from this list")
                        QQC2.ToolTip.visible: hovered
                        onClicked: bridge.forgetBatch(modelData.path)
                    }
                }
            }
        }
    }
}
