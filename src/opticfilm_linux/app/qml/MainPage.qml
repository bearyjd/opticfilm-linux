import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Kirigami.Page {
    id: page

    objectName: "mainPage"
    padding: 0
    bottomPadding: shortWindow || !page.Window.window ? 0 : page.Window.window.themeFooterHeight
    title: bridge.collection !== "" ? qsTr("%1 — Box %2, section %3").arg(bridge.batchName).arg(bridge.box).arg(bridge.section) : bridge.batchName
    focus: true
    readonly property bool shortWindow: height < Theme.shortMax
    readonly property real reviewMinimum: shortWindow ? 0.4 * (page.Window.window ? page.Window.window.height : page.height) : Theme.reviewMin(height)
    // A short window gives the status area (safety rows) and one tray row priority over the
    // metadata strip; asking for it (Next tray: Edit) still shows it.
    readonly property bool metaStripFits: !shortWindow || statusArea.implicitHeight + metaStrip.rowHeight + Math.max(reviewMinimum, Theme.shortReviewFloor) <= reviewColumn.height
    readonly property real metaStripHeight: metaStrip.visible ? metaStrip.implicitHeight : 0
    readonly property bool compact: width < Theme.compactMax
    readonly property bool expanded: width >= Theme.expandedMin
    readonly property string widthClass: compact ? "compact" : expanded ? "expanded" : "medium"
    readonly property real trayWidth: Math.max(Theme.paneMin, Math.min(width * Theme.paneFraction, Theme.paneMax))
    readonly property real inspectorWidth: Math.max(Theme.inspectorMin, Math.min(width * Theme.inspectorFraction, Theme.inspectorMax))
    onCompactChanged: if (!compact) trayDrawer.close()
    onExpandedChanged: if (expanded) inspectorDrawer.close()
    // Re-parenting a pane across width classes drops the focus it held; put it back on the review.
    onWidthClassChanged: {
        const active = page.Window.window ? page.Window.window.activeFocusItem : null;
        if (!active || holdsFocus(trayPane, active) || holdsFocus(inspector, active))
            Qt.callLater(() => page.focusReview());
    }

    function holdsFocus(pane, active) {
        for (let item = active; item; item = item.parent) {
            if (item === pane)
                return true;
        }
        return false;
    }

    // A modal drawer hides the page, so a blocking safety entry must pull the user back to it.
    function closeDrawers() {
        const wasOpen = trayDrawer.opened || inspectorDrawer.opened;
        trayDrawer.close();
        inspectorDrawer.close();
        if (wasOpen)
            page.focusReview();
    }
    // One control's width: the least the toolbar must keep for its overflow button,
    // and the least any fixed toolbar item may shrink to (they fill up to their natural width, so
    // they give way before the toolbar is starved).
    readonly property real toolbarFloor: Theme.controlHeight
    // Every text the primary button can carry: the header is sized for the longest, so it does
    // not reflow when the scanner state changes.
    readonly property var primaryLabels: ({
        loading: qsTr("Loading the holder…"), waiting: qsTr("Waiting for the scanner…"),
        scanning: qsTr("Scanning…"), scan: qsTr("Scan"),
        loadAndScan: qsTr("Holder latched – Load & scan"), loadNext: qsTr("Load next holder"),
        firstLoad: qsTr("First load…"), restart: qsTr("Restart scanner…")
    })
    readonly property real usualInset: width < 7 * toolbarFloor ? Theme.spacingSmall / 2 : Theme.spacing
    // Narrower gaps and edges, only when they are what makes the header fit one row, or the buttons
    // keep their width on one line.
    readonly property bool tightHeader: {
        const usual = Theme.spacingSmall;
        const tight = usual / 2;
        const gains = need => need(usual) > width - 2 * usualInset && need(tight) <= width - 2 * tight;
        return gains(oneRow) || gains(buttonLine);
    }
    readonly property real headerInset: tightHeader ? Theme.spacingSmall / 2 : usualInset
    readonly property real buttonGap: tightHeader ? Theme.spacingSmall / 2 : Theme.spacingSmall
    // The width the whole header needs on one row, the batch name at its narrowest.
    function oneRow(gap) {
        return narrowest(identityGrid) + gap + buttonLine(gap);
    }
    // The width one line of header buttons needs: the primary at its longest text, Next section and
    // Finish box in full, the rest at their narrowest. It never reads an actual width.
    function buttonLine(gap) {
        let total = 0;
        let shown = 0;
        for (let i = 0; i < buttonGrid.children.length; i++) {
            const item = buttonGrid.children[i];
            if (!item.visible)
                continue;
            if (item === primaryButton)
                total += buttonGrid.longestPrimary;
            else if (item === nextSectionButton || item === finishBoxButton || item === switchCollectionButton)
                total += Math.ceil(item.implicitWidth);
            else
                total += item.Layout.minimumWidth;
            shown += 1;
        }
        return total + Math.max(0, shown - 1) * gap;
    }
    // The width a header grid needs to hold all its visible items, at their narrowest, on one line.
    function narrowest(grid) {
        let total = 0;
        let shown = 0;
        for (let i = 0; i < grid.children.length; i++) {
            const item = grid.children[i];
            if (item.visible) {
                total += item.Layout.minimumWidth;
                shown += 1;
            }
        }
        return total + Math.max(0, shown - 1) * grid.columnSpacing;
    }
    // The width the other columns of a header grid take from its first item at their narrowest,
    // gaps included. It never reads the first column, so that item's own minimum may use it.
    function besideFirst(grid, columns) {
        const widest = [];
        let place = 0;
        for (let i = 0; i < grid.children.length; i++) {
            const item = grid.children[i];
            if (!item.visible)
                continue;
            const column = place++ % columns;
            if (column > 0)
                widest[column] = Math.max(widest[column] || 0, item.Layout.minimumWidth);
        }
        return widest.reduce((total, width) => total + width + grid.columnSpacing, 0);
    }

    readonly property string shortcutText: qsTr("Ctrl+A select all · Shift+click range · Space accept toggle · A accept · R reject · N needs look · [ ] rotate · M mirror · Ctrl+Z undo (outside text fields) · S scan · E eject · L load next holder · X export · F finish box · Enter scan (or load & scan when switched on)")

    function focusReview() {
        const active = page.Window.window ? page.Window.window.activeFocusItem : null;
        if (active && active !== page)
            active.focus = false;
        page.forceActiveFocus();
    }

    function primaryAction() {
        // a description or date still being typed is stored (or refused) before anything starts
        if (textHasFocus())
            focusReview();
        if (bridge.canScan)
            bridge.scan();
        else if (bridge.canLoadAndScan)
            bridge.loadAndScan();
        else if (bridge.canLoadNext)
            bridge.loadNextHolder();
        else if (bridge.canFirstLoad)
            bridge.firstLoad();
        else if (bridge.canConfirmScanner)
            confirmScannerDialog.open();
    }

    // S, E, L, X, F, Enter: the same gates as the buttons; a held key must not repeat a motor move.
    // Enter presses Scan when Scan is the main button, else Load & scan when switched on (never a
    // plain load or first load); a focused button and an open dialog take it first.
    function handleTrayKey(event) {
        const keys = [Qt.Key_S, Qt.Key_E, Qt.Key_L, Qt.Key_X, Qt.Key_F, Qt.Key_Return, Qt.Key_Enter];
        const modified = event.modifiers & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier);
        if (modified || keys.indexOf(event.key) < 0) return false;
        const letter = String.fromCharCode(event.key);
        const repeat = event.isAutoRepeat;
        const typing = page.textHasFocus();
        if (repeat && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) return true;
        // the strip's Enter just saved and gave the focus back: a double press must not also scan
        if (enterQuiet.running && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) return true;
        if (event.key === Qt.Key_S) { if (bridge.keyAllowed(letter, repeat, typing)) bridge.scan(); }
        else if (event.key === Qt.Key_E) { if (bridge.keyAllowed(letter, repeat, typing)) bridge.ejectHolder(); }
        else if (event.key === Qt.Key_L) { if (bridge.keyAllowed(letter, repeat, typing)) bridge.loadNextHolder(); }
        else if (event.key === Qt.Key_X) { if (bridge.keyAllowed(letter, repeat, typing)) exportDialog.open(); }
        else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            // Enter never presses a focused button other than Scan (Eject reached by Tab), nor a slider
            const active = page.Window.window ? page.Window.window.activeFocusItem : null;
            if (active && active !== primaryButton && ((active.autoExclusive !== undefined && typeof active.toggle === "function")
                    || typeof active.increase === "function"))
                return page.refuseEnter(active);  // an AbstractButton (autoExclusive, toggle()) or a slider
            if (bridge.canScan) { if (bridge.keyAllowed("S", repeat, typing)) bridge.scan(); }
            else if (bridge.loadAndScanEnabled && bridge.canLoadAndScan) bridge.loadAndScan();
            else bridge.keyAllowed("S", repeat, typing);  // nothing to start: the banner says why
        }
        else if (bridge.keyAllowed(letter, repeat, typing)) finishBoxDialog.open();
        return true;
    }

    // Enter on a focused button or slider: say why nothing happened and give the focus back to
    // the page, so the next Enter scans (or says why not)
    function refuseEnter(item) {
        const name = item.text ? "“" + item.text + "”" : qsTr("this control");
        bridge.refuseKey(qsTr("Enter does not press %1: click it or press Space. Enter again scans.").arg(name));
        item.focus = false;  // else the page, a focus scope, hands the focus straight back to it
        page.forceActiveFocus();
        enterQuiet.restart();  // the second press of a quick double press must not scan
        return true;
    }

    function textHasFocus() {
        const active = page.Window.window ? page.Window.window.activeFocusItem : null;
        return !!active && (typeof active.cursorPosition === "number" || holdsFocus(metaStrip, active));
    }

    function overflowMenuOpen() {
        // Kirigami keeps the menu on its overflow button, a child of the toolbar's layout
        const items = overflowBar.contentItem.children;
        for (let i = 0; i < items.length; i++) {
            if (items[i].menu && items[i].menu.visible)
                return true;
        }
        return false;
    }

    // The view does not move by itself while the owner is typing or has an editor open.
    readonly property bool ownerEditing: textHasFocus() || metaStrip.descriptionDirty || metaStrip.dateDirty
        || reexportDialog.visible || recoverDialog.visible || rescanDialog.visible || heldReleaseDialog.visible
        || confirmScannerDialog.visible || finishBoxDialog.visible || exportDialog.visible || emptyFramesDialog.visible
        || freeSpaceDialog.visible || finishCollectionDialog.visible || orientationDialog.visible || loadHelpDialog.visible
        || workflowSettingsDialog.visible || trayMetaDialog.visible || sheet.menuOpen || overflowMenuOpen()
        || statusArea.firstLoadCancelOpen
        || (!!page.Window.window && page.Window.window.windowDialogOpen === true)
    onOwnerEditingChanged: {
        bridge.setEditing(ownerEditing);
        // a dialog, menu or field that took Enter has just closed and given the focus back: a second
        // Enter of the same double press must not reach the page
        if (!ownerEditing)
            enterQuiet.restart();
    }
    Component.onCompleted: {
        bridge.setEditing(ownerEditing);
        // a page swap (create, Back, open) took an Enter: its second press must not scan here
        enterQuiet.restart();
    }

    function handleKey(event) {
        if (page.textHasFocus()) return;  // keys typed into a text field or the strip
        const ctrl = (event.modifiers & Qt.ControlModifier) !== 0;
        const shift = (event.modifiers & Qt.ShiftModifier) !== 0;
        if (ctrl && event.key === Qt.Key_A) bridge.selectAll();
        else if (ctrl && event.key === Qt.Key_Z) bridge.undo();
        else if (ctrl || (event.modifiers & Qt.AltModifier)) return;
        else if (event.key === Qt.Key_Left) bridge.moveSelectionFocus(-1, shift);
        else if (event.key === Qt.Key_Right) bridge.moveSelectionFocus(1, shift);
        else if (event.key === Qt.Key_Up) bridge.moveSelectionFocus(-4, shift);
        else if (event.key === Qt.Key_Down) bridge.moveSelectionFocus(4, shift);
        else if (event.key === Qt.Key_Escape) bridge.clearSelection();
        else if (bridge.readonly) return;
        else if (handleTrayKey(event)) { event.accepted = true; return; }
        else if (event.key === Qt.Key_Space) bridge.toggleSelectionAccepted();
        else if (event.key === Qt.Key_A) bridge.setSelectionStatus("accepted");
        else if (event.key === Qt.Key_R) bridge.setSelectionStatus("rejected");
        else if (event.key === Qt.Key_N) bridge.setSelectionStatus("needs_look");
        else if (event.key === Qt.Key_BracketLeft) bridge.rotateSelection(-1);
        else if (event.key === Qt.Key_BracketRight) bridge.rotateSelection(1);
        else if (event.key === Qt.Key_M) bridge.mirrorSelection();
        else return;
        event.accepted = true;
        sheet.scrollToFocus();
    }

    Keys.priority: Keys.AfterItem
    Keys.onPressed: event => handleKey(event)

    Timer {
        id: enterQuiet
        interval: Qt.styleHints.mouseDoubleClickInterval
    }

    ConfirmDialog {
        id: reexportDialog
        objectName: "reexportSelectionDialog"
        title: qsTr("Re-export selected slides?")
        subtitle: qsTr("This writes new numbered files for the accepted slides in the selection. Existing files are kept. Writing files cannot be undone.")
        onConfirmed: bridge.reexportSelection()
    }
    ConfirmDialog {
        id: recoverDialog
        objectName: "recoverDialog"
        property int tray: 0
        title: qsTr("Recover raw scans of tray %1?").arg(recoverDialog.tray)
        subtitle: qsTr("Recovery verifies the current raw scans, restores this tray to review and resets its export marks. Incomplete older sweeps are kept and do not need verification for recovery. Review the frames, export them again, and approve raw removal again. Missing or damaged current raw scans require restoring the original folders or rescanning.")
        onConfirmed: bridge.recoverInterruptedCleanup(recoverDialog.tray)
    }

    ConfirmDialog {
        id: rescanDialog
        objectName: "rescanSelectionDialog"
        title: qsTr("Re-scan tray %1?").arg(inspector.singleTray)
        subtitle: qsTr("The old scan is kept until you approve the new one and remove the raw scans. This tray's slide settings and choices are reset and it is enhanced again. If the re-scan fails, the tray goes back to the old scan. Slide numbers and labels stay. Files already exported stay where they are; exporting again writes new files beside them.")
        onConfirmed: bridge.rescan(inspector.singleTray)
    }
    ConfirmDialog {
        id: heldReleaseDialog
        objectName: "heldReleaseDialog"
        destructive: true
        property int tray: 0
        property string rawBytes: "0"
        title: qsTr("Release raw cleanup for tray %1?").arg(tray)
        subtitle: qsTr("This will remove approximately %1 bytes of raw scans from tray %2. If it was scanned again, its earlier scans are removed too. Later trays will be freed automatically after verification. Raw scans can no longer be adjusted or exported again. Choosing Yes confirms that you have opened the delivered JPEGs for this tray and checked the results and settings.").arg(rawBytes).arg(tray)
        onConfirmed: {
            if (tray === bridge.heldTray && !bridge.readonly)
                bridge.confirmFreeHeld(tray);
        }
    }
    Connections {
        target: bridge
        function onHeldReleaseReady(number, size) {
            heldReleaseDialog.tray = number;
            heldReleaseDialog.rawBytes = size;
            heldReleaseDialog.open();
        }
        function onBatchReplaced() {
            heldReleaseDialog.close();
            reexportDialog.close();
            recoverDialog.close();
            bridge.setEditing(page.ownerEditing);  // an attach forgets what the window said
        }
        function onChanged() {
            if (heldReleaseDialog.tray !== bridge.heldTray)
                heldReleaseDialog.close();
        }
    }
    ConfirmDialog {
        id: confirmScannerDialog

        objectName: "confirmScannerDialog"
        title: qsTr("Confirm the scanner was reset?")
        subtitle: qsTr("A scan or holder move was cut off, so the scanner's state is unknown. Only confirm after you have switched the scanner off until its lights went out, switched it on, and loaded the holder again. Then rescan the interrupted tray.")
        onConfirmed: bridge.confirmScannerReset()
    }
    ConfirmDialog {
        id: finishBoxDialog
        objectName: "finishBoxDialog"
        defaultReject: true
        title: qsTr("Finish this box?")
        subtitle: qsTr("The batch moves on to the next box. Check that every tray of this box is scanned and reviewed.")
        onConfirmed: if (bridge.canFinishBox) bridge.finishBox(true)
    }
    ExportDialog {
        id: exportDialog
    }
    EmptyFramesDialog {
        id: emptyFramesDialog
    }
    FreeSpaceDialog {
        id: freeSpaceDialog
    }
    FinishCollectionDialog {
        id: finishCollectionDialog
    }
    OrientationDialog {
        id: orientationDialog
    }
    LoadHelpDialog {
        id: loadHelpDialog
    }
    WorkflowSettingsDialog {
        id: workflowSettingsDialog
    }
    TrayMetaDialog {
        id: trayMetaDialog
        onClosed: page.focusReview()
    }
    property bool nextTrayEditPending: false
    property bool metaEditPending: false
    // Inspector: Edit description / date shows the strip for the selection, even in a crowded
    // short window, without changing the selection
    function editSelectionMeta() {
        if (inspectorDrawer.opened) {
            metaEditPending = true;
            inspectorDrawer.close();
        } else {
            metaStrip.focusSelection();
        }
    }
    function editNextTray() {
        if (trayDrawer.opened) {
            nextTrayEditPending = true;  // after the drawer hands focus back to the review
            trayDrawer.close();
        } else {
            metaStrip.focusBatch();
        }
    }

    QQC2.Popup {
        id: shortcutsPopup
        objectName: "shortcutsPopup"
        parent: QQC2.Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(Theme.popupMax, parent.width * Theme.overlayFraction)
        modal: true
        focus: true
        closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
        onClosed: page.focusReview()
        contentItem: QQC2.Label {
            text: page.shortcutText
            wrapMode: Text.Wrap
        }
    }

    header: QQC2.ToolBar {
        // The batch and box sit beside Scan only where one line holds them at their narrowest, the
        // motor buttons in full and the rest at their narrowest; else they go above. A group too
        // wide even for its own line wraps. The primary button names motor actions: it is cut only
        // when its own line cannot hold it, and the batch name grows only into what is left over.
        GridLayout {
            id: headerGrid
            anchors.fill: parent
            anchors.leftMargin: page.headerInset
            anchors.rightMargin: page.headerInset
            columnSpacing: page.buttonGap
            rowSpacing: Theme.spacingSmall / 2
            columns: page.oneRow(page.buttonGap) <= width ? 2 : 1

            // Where the next scan goes. The name gives way first; the box is never cut.
            GridLayout {
                id: identityGrid
                columnSpacing: Theme.spacingSmall
                rowSpacing: 0
                columns: page.narrowest(identityGrid) <= headerGrid.width ? 2 : 1

                QQC2.Label {
                    objectName: "batchIdentity"
                    text: bridge.collection !== "" ? bridge.collection : bridge.batchName
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: Theme.fontBody
                    font.bold: true
                    color: Theme.text
                    Layout.fillWidth: true
                    Layout.minimumWidth: Theme.gu * 6
                    Layout.preferredWidth: Theme.gu * 6
                    // Rounded up: a layout that rounds a fraction down would elide the whole name.
                    Layout.maximumWidth: Math.max(Math.ceil(implicitWidth), Theme.gu * 6)
                }
                QQC2.Label {
                    objectName: "batchBox"
                    text: qsTr("Box %1").arg(bridge.box) + (bridge.collection !== "" ? qsTr(" · section %1").arg(bridge.section) : "")
                    font.pixelSize: Theme.fontBody
                    color: Theme.text
                    Layout.minimumWidth: implicitWidth
                }
            }
            GridLayout {
                id: buttonGrid
                // False where even their own line is too narrow: Next section and Finish box then
                // give way, and the primary button gets what is left.
                readonly property bool holdsAll: page.buttonLine(page.buttonGap) <= headerGrid.width
                readonly property real longestPrimary: {
                    let widest = 0;
                    for (let i = 0; i < primaryProbes.count; i++) {
                        const probe = primaryProbes.itemAt(i);
                        if (probe)
                            widest = Math.max(widest, probe.implicitWidth);
                    }
                    return Math.ceil(widest);
                }
                columnSpacing: page.buttonGap
                rowSpacing: Theme.spacingSmall / 2
                columns: page.toolbarFloor + page.besideFirst(buttonGrid, children.length) <= headerGrid.width ? children.length : 3

                PillButton {
                    id: primaryButton
                    objectName: "primaryActionButton"
                    readonly property var labels: page.primaryLabels
                    text: bridge.scanPending ? (bridge.loadScanPhase === "loading" ? labels.loading : bridge.loadScanPhase === "waiting_ready" ? labels.waiting : labels.scanning) : bridge.canScan ? labels.scan : bridge.canLoadAndScan ? labels.loadAndScan : bridge.canLoadNext ? labels.loadNext : bridge.canFirstLoad ? labels.firstLoad : bridge.canConfirmScanner ? labels.restart : labels.scan
                    // The same button, hidden, once per text: their widest is what the header reserves.
                    Repeater {
                        id: primaryProbes
                        model: Object.values(page.primaryLabels)
                        PillButton {
                            required property string modelData
                            visible: false
                            text: modelData
                            font: primaryButton.font
                            icon.name: primaryButton.icon.name
                            highlighted: true
                        }
                    }
                    icon.name: "scanner"
                    highlighted: true
                    // Space or a click acts on it; Enter goes to the page, which only scans or runs
                    // Load & scan, whatever the button reads. A click must not leave Enter on it.
                    focusPolicy: Qt.TabFocus
                    // so a press moves the focus to the page itself: a field being typed in is left,
                    // and stores its text, before the click starts a scan. Only then: Space on the
                    // focused button must keep the focus until its release clicks it.
                    onPressed: if (page.textHasFocus()) page.focusReview()
                    enterInstead: event => page.handleKey(event)
                    Layout.fillWidth: true
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    Layout.minimumWidth: Math.max(page.toolbarFloor, Math.min(Math.ceil(implicitWidth), headerGrid.width - page.besideFirst(buttonGrid, buttonGrid.columns)))
                    enabled: bridge.canScan || bridge.canLoadAndScan || bridge.canLoadNext || bridge.canFirstLoad || bridge.canConfirmScanner
                    QQC2.ToolTip.visible: hovered && QQC2.ToolTip.text !== ""
                    QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
                    QQC2.ToolTip.text: bridge.canScan ? qsTr("Scan (S or Enter)") : bridge.canLoadAndScan ? qsTr("Only when the holder is seated and latched: load it, then scan it (Enter)") : bridge.canLoadNext ? qsTr("Load next holder (L)") : ""
                    onClicked: page.primaryAction()
                }
                QQC2.Button {
                    id: nextSectionButton
                    objectName: "nextSectionButton"
                    Layout.fillWidth: true
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    Layout.minimumWidth: buttonGrid.holdsAll ? Math.ceil(implicitWidth) : page.toolbarFloor
                    clip: true
                    text: qsTr("Next section")
                    visible: bridge.collection !== ""
                    enabled: bridge.canFinishBox
                    onClicked: bridge.finishBox(false)
                }
                QQC2.Button {
                    id: finishBoxButton
                    objectName: "finishBoxButton"
                    Layout.fillWidth: true
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    Layout.minimumWidth: buttonGrid.holdsAll ? Math.ceil(implicitWidth) : page.toolbarFloor
                    clip: true
                    text: qsTr("Finish box")
                    visible: bridge.collection !== ""
                    enabled: bridge.canFinishBox
                    QQC2.ToolTip.visible: hovered
                    QQC2.ToolTip.delay: Kirigami.Units.toolTipDelay
                    QQC2.ToolTip.text: qsTr("Finish box (F)")
                    onClicked: bridge.finishBox(true)
                }
                QQC2.Button {
                    id: switchCollectionButton
                    objectName: "switchCollectionButton"
                    Layout.fillWidth: true
                    Layout.maximumWidth: Math.ceil(implicitWidth)
                    Layout.minimumWidth: buttonGrid.holdsAll ? Math.ceil(implicitWidth) : page.toolbarFloor
                    clip: true
                    text: qsTr("Switch collection…")
                    // Where the header has the room; the action in the overflow menu is always there
                    visible: bridge.collection !== "" && page.expanded
                    onClicked: {
                        page.focusReview();  // a description still being typed is stored first
                        bridge.switchCollection();
                    }
                }
                QQC2.Button {
                    id: trayToggle
                    objectName: "trayDrawerToggle"
                    Layout.fillWidth: true
                    // Below its full width it shrinks to the icon alone so it cannot starve the overflow button.
                    readonly property real fullWidth: traysProbe.implicitWidth
                    Layout.maximumWidth: fullWidth
                    Layout.minimumWidth: Math.max(page.toolbarFloor, Math.ceil(leftPadding + rightPadding + Math.max(icon.width, Theme.iconMedium)))
                    display: width < fullWidth ? QQC2.AbstractButton.IconOnly : QQC2.AbstractButton.TextBesideIcon
                    clip: true
                    text: qsTr("Trays")
                    // Same button in text mode, hidden: its implicit width is the width the label needs.
                    QQC2.Button { id: traysProbe; visible: false; font: trayToggle.font; text: trayToggle.text; icon.name: trayToggle.icon.name }
                    icon.name: "view-list-details"
                    visible: page.compact
                    onClicked: trayDrawer.open()
                }
                QQC2.Button {
                    id: inspectorToggle
                    objectName: "inspectorDrawerToggle"
                    text: qsTr("Inspector (%1)").arg(inspector.count)
                    // Sized for a two-digit count so the toolbar does not jitter as the selection changes.
                    readonly property real stableWidth: inspectorProbe.implicitWidth
                    Layout.fillWidth: true
                    Layout.maximumWidth: stableWidth
                    // Below its stable width it shrinks to the icon alone (the count is still in its accessible name).
                    Layout.minimumWidth: Math.max(page.toolbarFloor, Math.ceil(leftPadding + rightPadding + Math.max(icon.width, Theme.iconMedium)))
                    display: width < stableWidth ? QQC2.AbstractButton.IconOnly : QQC2.AbstractButton.TextBesideIcon
                    clip: true
                    QQC2.Button { id: inspectorProbe; visible: false; font: inspectorToggle.font; text: qsTr("Inspector (%1)").arg(99); icon.name: inspectorToggle.icon.name }
                    icon.name: "document-properties"
                    visible: !page.expanded
                    onClicked: inspectorDrawer.open()
                }
                Kirigami.ActionToolBar {
                    id: overflowBar
                    objectName: "secondaryActionToolBar"
                    Layout.fillWidth: true
                    // Leftover space only; never less than the overflow button, so "..." stays reachable.
                    Layout.preferredWidth: 0
                    Layout.minimumWidth: page.toolbarFloor
                    alignment: Qt.AlignRight
                    actions: [
                        Kirigami.Action {
                            objectName: "loadHelpButton"
                            text: qsTr("How to load the scanner")
                            icon.name: "help-contents"
                            onTriggered: loadHelpDialog.open()
                        },
                        Kirigami.Action {
                            objectName: "acceptAllAction"
                            text: qsTr("Accept all")
                            icon.name: "dialog-ok-apply"
                            enabled: !bridge.readonly && bridge.trays.rowCount() > 0
                            onTriggered: bridge.acceptAll()
                        },
                        Kirigami.Action {
                            objectName: "batchOrientationAction"
                            text: qsTr("Batch orientation…")
                            icon.name: "object-rotate-right"
                            enabled: !bridge.readonly
                            onTriggered: orientationDialog.open()
                        },
                        Kirigami.Action {
                            objectName: "exportAction"
                            text: qsTr("Export…")
                            tooltip: qsTr("Export (X)")
                            icon.name: "document-export"
                            enabled: !bridge.readonly && bridge.trays.rowCount() > 0
                            onTriggered: exportDialog.open()
                        },
                        Kirigami.Action {
                            objectName: "freeSpaceAction"
                            text: qsTr("Free disk space…")
                            icon.name: "edit-clear-all"
                            // a work-area collection is cleaned by Finish collection, not tray by tray
                            visible: !bridge.workArea
                            enabled: !bridge.readonly
                            onTriggered: {
                                bridge.requestFreeSpace();
                                freeSpaceDialog.open();
                            }
                        },
                        Kirigami.Action {
                            objectName: "finishCollectionAction"
                            text: bridge.collectionFinished ? qsTr("Remove remaining working scans…") : qsTr("Finish collection…")
                            tooltip: qsTr("Check every slide, then remove the working scans")
                            icon.name: "checkmark"
                            visible: bridge.workArea && (!bridge.collectionFinished || bridge.finishLeft)
                            enabled: !bridge.readonly
                            onTriggered: {
                                bridge.requestFinishCollection();
                                finishCollectionDialog.open();
                            }
                        },
                        Kirigami.Action {
                            objectName: "closeBatchAction"
                            text: qsTr("Close batch")
                            icon.name: "document-close"
                            onTriggered: bridge.closeBatch()
                        },
                        Kirigami.Action {
                            objectName: "themeAction"
                            text: bridge.theme === "dark" ? qsTr("Theme: switch to Light") : qsTr("Theme: switch to Dark")
                            icon.name: "preferences-desktop-theme"
                            displayHint: Kirigami.DisplayHint.AlwaysHide
                            onTriggered: bridge.setTheme(bridge.theme === "dark" ? "light" : "dark")
                        },
                        Kirigami.Action {
                            objectName: "shortcutHelp"
                            text: qsTr("Keyboard shortcuts…")
                            icon.name: "input-keyboard"
                            displayHint: Kirigami.DisplayHint.AlwaysHide
                            onTriggered: shortcutsPopup.open()
                        },
                        Kirigami.Action {
                            objectName: "workflowSettingsAction"
                            text: qsTr("Workflow settings…")
                            icon.name: "configure"
                            displayHint: Kirigami.DisplayHint.AlwaysHide
                            onTriggered: workflowSettingsDialog.open()
                        },
                        // Last, so the menu rows the layout tests reach (theme, shortcuts) keep their place
                        Kirigami.Action {
                            objectName: "switchCollectionAction"
                            text: qsTr("Switch collection…")
                            icon.name: "document-new"
                            onTriggered: {
                                page.focusReview();
                                bridge.switchCollection();
                            }
                        }
                    ]
                }
            }
        }
    }

    ReviewDrawer {
        id: trayDrawer
        objectName: "trayDrawer"
        edge: Qt.LeftEdge
        host: page
        onClosed: if (page.nextTrayEditPending) {
            page.nextTrayEditPending = false;
            metaStrip.focusBatch();
        }
    }
    ReviewDrawer {
        id: inspectorDrawer
        objectName: "inspectorDrawer"
        edge: Qt.RightEdge
        host: page
        onClosed: if (page.metaEditPending) {
            page.metaEditPending = false;
            metaStrip.focusSelection();
        }
    }
    TrayPane {
        id: trayPane
        parent: page.compact ? trayDrawer.contentItem : trayDockSlot
        anchors.fill: parent
        shortWindow: page.shortWindow
        onRecoverRequested: number => { recoverDialog.tray = number; recoverDialog.open(); }
        onNextTrayEditRequested: page.editNextTray()
        onReviewFocusRequested: {
            if (page.compact)
                trayDrawer.close();
            sheet.scrollToFocus();
            Qt.callLater(() => page.focusReview());
        }
    }
    InspectorPanel {
        id: inspector
        parent: page.expanded ? inspectorDockSlot : inspectorDrawer.contentItem
        anchors.fill: parent
        onReexportRequested: reexportDialog.open()
        onRescanRequested: rescanDialog.open()
        onMetaEditRequested: page.editSelectionMeta()
    }

    ColumnLayout {
        id: reviewColumn
        anchors.fill: parent
        spacing: 0

        StatusArea {
            id: statusArea
            Layout.fillWidth: true
            // One budget for both: the column's real height (what enforces the review minimum),
            // floored so the always-visible scanner row can never be squashed away.
            readonly property real budget: Math.min(parent.height, Math.max(minimumStatusHeight, parent.height - page.reviewMinimum
                - page.metaStripHeight - (shortcuts.visible ? shortcuts.implicitHeight + 2 * Theme.spacingSmall : 0)))
            Layout.maximumHeight: budget
            Layout.preferredHeight: Math.max(minimumStatusHeight, heightForBudget(budget))
            shortWindow: page.shortWindow
            compact: page.compact
            onBlockingGained: page.closeDrawers()
            onLoadHelp: loadHelpDialog.open()
            onEnterRefused: button => page.refuseEnter(button)
            onConfirmScanner: confirmScannerDialog.open()
            onReviewEmptyFrames: {
                emptyFramesDialog.tray = bridge.emptyConfirmationTray;
                emptyFramesDialog.sweepVersion = bridge.emptyConfirmationSweepVersion;
                emptyFramesDialog.previews = bridge.emptyConfirmationPreviews.slice();
                emptyFramesDialog.open();
            }
        }

        MetadataStrip {
            id: metaStrip
            shortWindow: page.shortWindow
            visible: page.metaStripFits || requested
            Layout.fillWidth: true
            Layout.preferredHeight: implicitHeight
            onReviewFocusRequested: Qt.callLater(() => page.focusReview())
            onEnterSaved: enterQuiet.restart()
        }

        RowLayout {
            objectName: "reviewArea"
            Layout.fillWidth: true
            Layout.fillHeight: true
            // At large font scales the review area can drop below 240 px by design: the status area keeps its minimum so safety rows stay reachable.
            Layout.minimumHeight: Math.min(page.reviewMinimum, Math.max(0, parent.height - statusArea.minimumStatusHeight - page.metaStripHeight))
            spacing: 0

            Item {
                id: trayDockSlot
                objectName: "trayDockSlot"
                visible: !page.compact
                Layout.preferredWidth: page.trayWidth
                Layout.minimumWidth: page.trayWidth
                Layout.maximumWidth: page.trayWidth
                Layout.fillHeight: true
            }
            Kirigami.Separator { color: Theme.line; visible: !page.compact; Layout.fillHeight: true }
            SheetView {
                id: sheet
                Layout.fillWidth: true
                Layout.fillHeight: true
                onReviewFocusRequested: page.focusReview()
                onAboutToSelect: metaStrip.commitPending()
                onTrayMetaRequested: number => {
                    trayMetaDialog.tray = number;
                    trayMetaDialog.meta = bridge.sheet.get(bridge.sheet.indexOfTray(number)).meta || {};
                    trayMetaDialog.open();
                }
            }
            Kirigami.Separator { color: Theme.line; visible: page.expanded; Layout.fillHeight: true }
            Item {
                id: inspectorDockSlot
                objectName: "inspectorDockSlot"
                visible: page.expanded
                Layout.preferredWidth: page.inspectorWidth
                Layout.minimumWidth: page.inspectorWidth
                Layout.maximumWidth: page.inspectorWidth
                Layout.fillHeight: true
            }
        }
        QQC2.Label {
            id: shortcuts
            visible: !page.shortWindow
            Layout.fillWidth: true
            Layout.margins: Theme.spacingSmall
            text: page.shortcutText
            color: Theme.muted
            font.pixelSize: Theme.fontSmall
            wrapMode: Text.Wrap
        }
    }
}
