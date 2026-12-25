import QtQuick

// A button in the scanner status area. A mouse click leaves the keyboard focus where it was, so
// Enter keeps scanning after a click on Eject or Load (the owner's session of 2026-12-25). Reached
// by Tab, Enter still never presses it, whatever the style or platform theme: the page is told
// and says why. Space and a click press it as usual. It wears the soft look of #194.
SoftButton {
    id: button
    signal enterRefused(Item button)
    focusPolicy: Qt.TabFocus
    Keys.onReturnPressed: event => { event.accepted = true; button.enterRefused(button); }
    Keys.onEnterPressed: event => { event.accepted = true; button.enterRefused(button); }
}
