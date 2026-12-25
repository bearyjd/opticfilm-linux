import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kirigami as Kirigami

Kirigami.PromptDialog {
    id: dialog
    readonly property DialogTitleFont titleFont: DialogTitleFont { host: dialog }
    preferredWidth: Math.min(30 * Theme.gu, parent ? parent.width * 0.9 : 30 * Theme.gu)
    maximumWidth: preferredWidth
    // Keep centering independent of wrapped body and footer measurements.
    width: preferredWidth
    maximumHeight: parent ? parent.height * 0.9 : Infinity
    padding: Theme.spacing
    contentPadding: Theme.spacing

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
    // PromptDialog's internal View context is independent of the popup's palette.
    Binding {
        target: dialog.contentItem.Kirigami.Theme
        property: "textColor"
        value: Theme.text
    }
    Binding {
        target: dialog.contentItem.Kirigami.Theme
        property: "backgroundColor"
        value: Theme.card
    }

    property bool destructive: false
    // A dialog opened by a bare key press: Enter and Space must mean No, so Cancel takes the focus.
    property bool defaultReject: false
    signal confirmed
    standardButtons: Kirigami.Dialog.Yes | Kirigami.Dialog.Cancel
    onAccepted: confirmed()

    // Enter activates the accept button: it takes the focus when the dialog opens.
    onAboutToShow: focusAccept()
    function focusAccept() {
        for (let i = 0; i < buttonBox.count; ++i) {
            if (buttonBox.itemAt(i).rejecting === dialog.defaultReject) {
                buttonBox.itemAt(i).forceActiveFocus(Qt.TabFocusReason);
                break;
            }
        }
    }

    footer: QQC2.DialogButtonBox {
        id: buttonBox
        standardButtons: dialog.standardButtons
        buttonLayout: QQC2.DialogButtonBox.GnomeLayout
        padding: Theme.spacing
        spacing: Theme.spacingSmall
        background: Item {}
        delegate: PillButton {
            objectName: rejecting ? "confirmCancel" : "confirmAccept"
            readonly property bool rejecting: QQC2.DialogButtonBox.buttonRole === QQC2.DialogButtonBox.RejectRole
            flat: rejecting
            danger: dialog.destructive && !rejecting
            highlighted: !rejecting
            icon.name: rejecting ? "dialog-cancel" : "dialog-ok"
        }
    }
}
