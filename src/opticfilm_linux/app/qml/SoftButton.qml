import QtQuick
import QtQuick.Controls as QQC2

// The quieter action beside a PillButton: the native button with the rounded corners of the cards.
QQC2.Button {
    id: control

    background: Rectangle {
        implicitWidth: 100
        implicitHeight: 40
        radius: Theme.controlRadius
        visible: !control.flat || control.down || control.checked || control.highlighted || control.visualFocus
        color: control.checked || control.highlighted ? (control.down ? Theme.pressedAccent : Theme.accent) : control.down ? Theme.line : control.flat ? "transparent" : Theme.track
        // As the Basic button: a one-pixel outline when the desktop asks for high contrast.
        border.width: control.visualFocus ? 2 : Theme.highContrast ? 1 : 0
        border.color: !control.visualFocus ? Theme.text : control.checked || control.highlighted ? Theme.text : Theme.accent
    }
}
