import QtQuick

// The rounded field of the sunset look (#194), for the quick form's own fields: the cards'
// corners, a card-coloured fill, and an edge in the muted text colour so the field still stands
// out at 3:1 or more (Theme.line is too light for a field's only edge). Focus: the accent, 2 px.
Rectangle {
    required property Item control
    implicitWidth: 200
    implicitHeight: 40
    radius: Theme.controlRadius
    color: control.enabled ? Theme.card : Theme.track
    border.width: control.activeFocus ? 2 : 1
    border.color: edge
    readonly property color edge: control.activeFocus ? Theme.accent : Theme.muted
}
