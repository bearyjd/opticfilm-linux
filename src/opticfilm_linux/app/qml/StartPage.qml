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
    // Quick path: a base directory picked once, one description, one click (app/quick_batch.py).
    // Without a base directory, which includes demo mode, the form is the full one as before.
    readonly property url libraryFolder: bridge.libraryFolder
    readonly property bool quick: libraryFolder.toString() !== ""
    readonly property bool showAll: !quick || moreOptionsBox.checked
    // box, section and slots per section are shown, and so sent, on the full form or with box folders
    readonly property bool filingShown: !quick || boxFoldersBox.checked
    // Where a create would put things; pure, the bridge reads no disk for it. Always a full map:
    // without a base directory every path is "" and the problem says so
    readonly property var plan: bridge.planBatch(libraryFolder.toString(), bridge.workFolder, nameField.text, boxFoldersBox.checked)
    // The batch folder's parent and the export folder a create uses, on either path
    readonly property string batchParent: quick ? plan.batchParentUrl : parentFolder.toString()
    readonly property string exportTarget: quick ? plan.exportUrl : exportFolder.toString()
    // The base directory and folder name an existing folder was confirmed for; either changing
    // asks again
    readonly property string folderKey: libraryFolder.toString() + "\n" + plan.folder
    property string confirmedFolder: ""
    readonly property bool folderExists: quick && bridge.collectionFolderNote.startsWith("This folder already exists")
    readonly property bool quickReady: !quick || (plan.problem === "" && !bridge.collectionFolderBlocks && (!folderExists || confirmedFolder === folderKey))
    // A click may start one scan: on the switch form when the closed batch could scan, and always on
    // the quick path, where the scan follows only once the scanner is ready with a holder loaded
    readonly property bool scanOnCreate: switching ? showsScan : quick
    // the trimmed name the plan uses, so the check looks where the create will write
    readonly property var folderInputs: [libraryFolder.toString(), bridge.workFolder, plan.folder]
    onFolderInputsChanged: if (quick) bridge.checkCollectionFolder(...folderInputs)
    function shownPath(url) {
        return decodeURIComponent(url.toString().replace("file://", ""));
    }
    // The description and date the quick path filled in itself; a field still equal to one follows
    // the description, a field the owner typed in is kept
    property string autoDescription: ""
    property string autoDate: ""
    function followGuess() {
        if (!quick || !formReady)
            return;
        if (descriptionField.text === autoDescription) {
            autoDescription = guess.description;
            descriptionField.text = autoDescription;
        }
        if (dateField.dateText === autoDate) {
            autoDate = pendingDate;
            dateField.setDate(autoDate);
        }
    }
    onPendingDateChanged: followGuess()
    readonly property string automaticExportProblem: autoExportSwitch.checked ? bridge.automaticExportProblem : ""
    readonly property var automaticExportInputs: [autoExportSwitch.checked, batchParent, nameField.text, exportTarget]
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
        followGuess();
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
        // Quick: the folder name made from the description. Switching: the Name follows the
        // Collection; nothing is guessed from notes or folders
        guessedName = quick ? bridge.folderName(knowField.text) : switching ? collectionField.text : bridge.guessBatchName(knowField.text, parts.length > 0 ? parts[parts.length - 1] : "");
        nameField.text = guessedName;
        if (guessedName !== "")
            prefilled = true;
    }
    onParentFolderChanged: fillName()
    // Described first, base directory chosen second: name, description and date follow now, and
    // the keys stay in the description
    onQuickChanged: if (formReady && quick) {
        fillName();
        followGuess();
        knowField.forceActiveFocus();
    }
    // Starts from the previous batch's filing fields, only where a field is still at its default
    function prefillFromLastBatch() {
        if (collectionField.text === "")
            collectionField.text = bridge.lastCollection;
        if (albumField.text === "")
            albumField.text = bridge.lastAlbum;
        if (sectionField.text === "a" && bridge.lastSection !== "")
            sectionField.text = bridge.lastSection;
        if (sectionSizeField.value === 140 && bridge.lastSectionSize > 0)
            sectionSizeField.value = bridge.lastSectionSize;
        if (boxField.value === 1)
            boxField.value = bridge.nextBox;
        if (bridge.nextBox > 1)
            prefilled = true;
    }
    onAutomaticExportInputsChanged: bridge.checkAutomaticExport(...automaticExportInputs)
    readonly property var batchNameInputs: [batchParent, nameField.text]
    onBatchNameInputsChanged: bridge.checkBatchName(...batchNameInputs)
    Component.onCompleted: {
        exportFolder = switching ? carry.exportFolder : bridge.lastExportFolder;
        if (carriesFolder)
            parentFolder = carry.parent;
        else if (!switching)
            prefillFromLastBatch();
        formReady = true;
        bridge.checkBatchName(...batchNameInputs); // drops the answer about an earlier form
        if (quick)
            bridge.checkCollectionFolder(...folderInputs);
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
        id: libraryDialog
        title: qsTr("Choose the base directory your collections go in")
        onAccepted: {
            bridge.rememberPlaces(selectedFolder.toString(), bridge.chosenWorkFolder, boxFoldersBox.checked);
            knowField.forceActiveFocus();
        }
    }
    FolderDialog {
        id: workDialog
        title: qsTr("Choose where working scans go")
        onAccepted: bridge.rememberPlaces(page.libraryFolder.toString(), selectedFolder.toString(), boxFoldersBox.checked)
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
        Kirigami.Heading {
            text: qsTr("OpticFilm Linux")
            level: 1
        }
        QQC2.Label {
            font.pixelSize: Theme.fontBody
            text: qsTr("Scan four-slide trays, review the results and export finished slides.")
            color: Theme.muted
        }
        Kirigami.Heading {
            text: page.switching ? qsTr("Switch collection") : qsTr("New batch")
            level: 2
        }
        Card {
            objectName: "newBatchCard"
            Layout.fillWidth: true
            contentItem: Kirigami.FormLayout {
                Layout.fillWidth: true
                RowLayout {
                    objectName: "newBatchLibrary"
                    // Demo mode never offers one: its fake scans stay out of the owner's library
                    visible: bridge.demoDpi === 0
                    Kirigami.FormData.label: qsTr("Base directory:")
                    QQC2.Label {
                        objectName: "newBatchLibraryPath"
                        color: page.quick ? Theme.text : Theme.muted
                        font.pixelSize: Theme.fontBody
                        text: page.quick ? page.shownPath(page.libraryFolder) : qsTr("(none: choose one to name each collection's folder from its description)")
                        elide: Text.ElideMiddle
                        wrapMode: page.quick ? Text.NoWrap : Text.WordWrap
                        Layout.maximumWidth: Theme.gu * 24
                    }
                    PillButton {
                        objectName: "newBatchLibraryChange"
                        text: page.quick ? qsTr("Change…") : qsTr("Choose…")
                        icon.name: "folder-open"
                        onClicked: libraryDialog.open()
                    }
                }
                RowLayout {
                    visible: !page.quick
                    Kirigami.FormData.label: qsTr("Folder:")
                    QQC2.Label {
                        color: Theme.text
                        font.pixelSize: Theme.fontBody
                        text: page.parentFolder.toString() === "" ? qsTr("(none chosen)") : page.shownPath(page.parentFolder)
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
                    Kirigami.FormData.label: page.quick ? qsTr("Describe the collection:") : qsTr("What do you know about this batch?")
                    Kirigami.FormData.labelAlignment: Qt.AlignTop
                    placeholderText: page.quick ? qsTr("e.g. Summer 1974, Lake Como, Anna and Peter") : qsTr("e.g. Maine trip, summer 1974, Kodachrome, Grandma's camera")
                    wrapMode: TextEdit.Wrap
                    Layout.fillWidth: true
                    Layout.maximumWidth: Theme.gu * 28
                    // Kirigami.FormLayout sizes rows from implicitHeight and ignores Layout.preferredHeight
                    implicitHeight: Theme.gu * 6
                    // a huge paste would make every keystroke slow
                    readonly property int maximumTextLength: 20000
                    onTextChanged: if (length > maximumTextLength) remove(maximumTextLength, length)
                    Accessible.name: page.quick ? qsTr("Describe the collection") : qsTr("What do you know about this batch?")
                    Accessible.description: qsTr("Type what you know; a description and an estimated date are suggested below. Ctrl+Enter uses the suggestion.")
                    // Tab moves on instead of typing a tab character
                    Component.onCompleted: if (page.quick) forceActiveFocus()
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
                    visible: !page.quick && page.guess.description !== ""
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
                    visible: page.prefilled && !page.quick
                    font.pixelSize: Theme.fontBody
                    text: qsTr("Filled from your last batch and your notes; edit anything.")
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.TextField {
                    id: nameField
                    objectName: "newBatchName"
                    Kirigami.FormData.label: page.quick ? qsTr("Folder name:") : qsTr("Name:")
                    placeholderText: page.quick ? qsTr("summer-74-lake-como+anna+peter") : qsTr("Family trips")
                    Accessible.description: page.quick ? qsTr("Made from the description until you edit it; kept exactly as you type it.") : ""
                }
                QQC2.Label {
                    objectName: "newBatchExportPath"
                    visible: page.quick && page.plan.exportPath !== ""
                    Kirigami.FormData.label: qsTr("JPEGs go to:")
                    // with box and section folders, the folders of the first tray
                    text: boxFoldersBox.checked ? page.plan.exportPath + "/box-" + boxField.value + "/" + sectionField.text : page.plan.exportPath
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WrapAnywhere
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.Label {
                    objectName: "newBatchFolderNote"
                    visible: page.quick && text !== ""
                    text: bridge.collectionFolderNote
                    textFormat: Text.PlainText
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: text
                    color: bridge.collectionFolderBlocks && !text.startsWith(qsTr("Checking")) ? Kirigami.Theme.negativeTextColor : Theme.muted
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.CheckBox {
                    objectName: "newBatchUseExisting"
                    visible: page.folderExists
                    text: qsTr("Use this folder")
                    checked: page.confirmedFolder === page.folderKey
                    onToggled: {
                        page.confirmedFolder = checked ? page.folderKey : "";
                        // a click replaces the binding; the tick must keep showing what is confirmed
                        checked = Qt.binding(() => page.confirmedFolder === page.folderKey);
                    }
                    QQC2.ToolTip.text: qsTr("Or type a different folder name above.")
                }
                QQC2.Label {
                    objectName: "newBatchPlanProblem"
                    visible: page.quick && text !== ""
                    // an empty folder name is shown by the disabled button alone
                    text: page.quick && nameField.text !== "" ? page.plan.problem : ""
                    textFormat: Text.PlainText
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: text
                    color: Kirigami.Theme.negativeTextColor
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.Label {
                    objectName: "newBatchWorkPath"
                    visible: page.quick && page.plan.batchPath !== ""
                    Kirigami.FormData.label: qsTr("Working scans:")
                    text: page.plan.batchPath
                    textFormat: Text.PlainText
                    color: Theme.muted
                    font.pixelSize: Theme.fontBody
                    wrapMode: Text.WrapAnywhere
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.CheckBox {
                    id: moreOptionsBox
                    objectName: "newBatchMoreOptions"
                    visible: page.quick
                    text: qsTr("More options")
                }
                RowLayout {
                    objectName: "newBatchWorkFolder"
                    visible: page.quick && moreOptionsBox.checked
                    Kirigami.FormData.label: qsTr("Working scans in:")
                    QQC2.Label {
                        color: Theme.text
                        font.pixelSize: Theme.fontBody
                        text: page.shownPath(bridge.workFolder)
                        elide: Text.ElideMiddle
                        Layout.maximumWidth: Theme.gu * 24
                    }
                    PillButton {
                        text: qsTr("Change…")
                        icon.name: "folder-open"
                        onClicked: workDialog.open()
                    }
                }
                QQC2.CheckBox {
                    id: boxFoldersBox
                    objectName: "newBatchBoxFolders"
                    visible: page.quick && moreOptionsBox.checked
                    text: qsTr("Box and section folders inside the collection folder")
                    checked: bridge.boxFoldersDefault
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
                    visible: page.showAll
                    Kirigami.FormData.label: qsTr("Description:")
                    placeholderText: qsTr("e.g. Lake trip, Grandpa's 70th")
                    maximumLength: 500
                    Accessible.name: qsTr("Description")
                }
                EstimatedDateField {
                    id: dateField
                    visible: page.showAll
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
                    visible: page.showAll
                    font.pixelSize: Theme.fontBody
                    text: page.dateHelp
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                QQC2.TextField {
                    id: collectionField
                    objectName: "newBatchCollection"
                    // quick: the collection is the folder name, with box and section folders on
                    visible: !page.quick
                    Kirigami.FormData.label: qsTr("Collection:")
                    placeholderText: qsTr("Optional folder name")
                    onTextChanged: if (page.switching) page.fillName()
                    // quick: the field is hidden; the description box takes the keys
                    Component.onCompleted: if (page.switching && !page.quick) forceActiveFocus()
                }
                QQC2.SpinBox {
                    id: boxField
                    objectName: "newBatchBox"
                    visible: page.filingShown
                    Kirigami.FormData.label: qsTr("Box:")
                    from: 1
                    to: 999999
                    value: 1
                    editable: true
                }
                QQC2.TextField {
                    id: sectionField
                    objectName: "newBatchSection"
                    visible: page.filingShown
                    Kirigami.FormData.label: qsTr("Section:")
                    text: "a"
                    validator: RegularExpressionValidator {
                        regularExpression: /[a-f]|0[1-9]|[1-9][0-9]/
                    }
                }
                QQC2.SpinBox {
                    id: sectionSizeField
                    objectName: "newBatchSectionSize"
                    visible: page.filingShown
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
                    visible: page.showAll
                    Kirigami.FormData.label: qsTr("Album:")
                    placeholderText: qsTr("Optional")
                }
                QQC2.ComboBox {
                    id: dpiBox
                    objectName: "newBatchDpi"
                    visible: page.showAll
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
                    visible: !page.quick
                    Kirigami.FormData.label: qsTr("Export folder:")
                    QQC2.Label {
                        color: Theme.text
                        font.pixelSize: Theme.fontBody
                        text: page.exportFolder.toString() === "" ? qsTr("(choose later)") : page.shownPath(page.exportFolder)
                        elide: Text.ElideMiddle
                        Layout.maximumWidth: Theme.gu * 24
                    }
                    PillButton {
                        text: qsTr("Browse…")
                        icon.name: "folder-open"
                        onClicked: exportFolderDialog.open()
                    }
                }
                QQC2.ComboBox {
                    id: exportFormatBox
                    objectName: "newBatchExportFormat"
                    visible: page.showAll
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
                    visible: page.showAll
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
                    visible: page.showAll
                    Kirigami.FormData.label: qsTr("Automatic export:")
                    text: qsTr("Export JPEGs after each tray")
                    checked: bridge.autoExportDefault
                    Component.onCompleted: if (page.switching) checked = page.carry.autoExport
                }
                QQC2.Label {
                    color: Theme.text
                    font.pixelSize: Theme.fontBody
                    visible: page.showAll && autoExportSwitch.checked
                    text: keepRawBox.checked ? qsTr("Raw scans are kept after automatic export.") : qsTr("Raw data is kept until you check and free the first tray. Later trays are freed after verification.")
                    wrapMode: Text.Wrap
                    Layout.maximumWidth: Theme.gu * 28
                }
                QQC2.CheckBox {
                    id: keepRawBox
                    objectName: "newBatchKeepRaw"
                    visible: page.showAll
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
                    visible: page.showAll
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
                    visible: page.showAll
                    font.pixelSize: Theme.fontBody
                    text: qsTr("Scan one tray first and check; you can change it later.")
                    color: Theme.muted
                }
                QQC2.CheckBox {
                    id: slotsBox
                    objectName: "slotOrientationsToggle"
                    visible: page.showAll
                    text: qsTr("Some holder slots are always loaded differently")
                    // Slots above the fourth have no row; they are kept whatever the owner does here
                    Component.onCompleted: if (page.switching) checked = page.carry.slots.some(slot => slot.position <= 4)
                }
                SlotRow {
                    id: slot1
                    position: 1
                    initialRotation: page.slotCarry(1).rotation
                    initialMirror: page.slotCarry(1).mirror
                    visible: page.showAll && slotsBox.checked
                }
                SlotRow {
                    id: slot2
                    position: 2
                    initialRotation: page.slotCarry(2).rotation
                    initialMirror: page.slotCarry(2).mirror
                    visible: page.showAll && slotsBox.checked
                }
                SlotRow {
                    id: slot3
                    position: 3
                    initialRotation: page.slotCarry(3).rotation
                    initialMirror: page.slotCarry(3).mirror
                    visible: page.showAll && slotsBox.checked
                }
                SlotRow {
                    id: slot4
                    position: 4
                    initialRotation: page.slotCarry(4).rotation
                    initialMirror: page.slotCarry(4).mirror
                    visible: page.showAll && slotsBox.checked
                }
                QQC2.Label {
                    font.pixelSize: Theme.fontBody
                    visible: page.showAll && slotsBox.checked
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
                QQC2.Label {
                    objectName: "quickScanNote"
                    visible: page.quick && !page.switching
                    font.pixelSize: Theme.fontBody
                    text: qsTr("Creates the folders and the batch, then scans one tray if the scanner is ready with a holder loaded.")
                    color: Theme.muted
                    wrapMode: Text.WordWrap
                    Layout.maximumWidth: Theme.gu * 24
                }
                PillButton {
                    objectName: "createBatch"
                    text: page.scanOnCreate ? (page.quick ? qsTr("Create and scan") : qsTr("Scan")) : qsTr("Create batch")
                    icon.name: page.scanOnCreate ? "scanner" : "document-new"
                    highlighted: true
                    // Enter never carries a scan: while the button may scan it does nothing (Space and a
                    // click still work); when it only creates, Enter clicks it as before.
                    enterInstead: page.scanOnCreate ? () => {} : null
                    enabled: !bridge.creating && page.batchParent !== "" && nameField.text.trim() !== "" && page.quickReady && page.dateProblem === "" && page.automaticExportProblem === "" && bridge.nameTakenProblem === ""
                    onClicked: {
                        // Only a click on a button that says it scans may carry a scan
                        if (page.scanOnCreate)
                            bridge.armSwitchScan();
                        if (page.quick)
                            bridge.rememberPlaces(page.libraryFolder.toString(), bridge.chosenWorkFolder, boxFoldersBox.checked);
                        // a hidden field sends its default, never a value left from an earlier batch
                        // hidden slot rows do not count: the owner said all slots are loaded alike
                        const slots = slotsBox.checked ? [slot1, slot2, slot3, slot4] : [];
                        const collection = page.quick ? page.plan.collection : collectionField.text;
                        bridge.newBatch(page.batchParent, nameField.text, page.showAll ? albumField.text : "", page.dateText, dpiBox.currentValue, parseInt(rotationBox.currentText), mirrorBox.checked, slots.map(s => s.rotation), slots.map(s => s.mirrored), page.exportTarget, exportFormatBox.currentValue, jpegSizeBox.currentValue, collection, page.filingShown ? boxField.value : 1, page.filingShown ? sectionField.text : "a", page.filingShown ? sectionSizeField.value : 140, autoExportSwitch.checked, keepRawBox.checked, descriptionField.text, page.quick ? page.plan.batchFolder : "");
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
