import QtQuick

// Gives the title Kirigami draws for a dialog the display font. Kirigami has no property for it, so
// the heading is looked up once; if a later Kirigami draws it differently the title keeps its font.
QtObject {
    id: titleFont
    required property var host
    property var heading: null

    function find(item) {
        if (!item)
            return null;
        if (item.level !== undefined && item.text !== undefined && item.elide !== undefined)
            return item;
        const inside = item.children || [];
        for (let i = 0; i < inside.length; ++i) {
            const found = find(inside[i]);
            if (found)
                return found;
        }
        return null;
    }

    Component.onCompleted: Qt.callLater(() => {
        if (host)
            heading = find(host.header) || find(host.contentItem);
    })

    readonly property Binding family: Binding {
        target: titleFont.heading
        property: "font.family"
        value: Theme.displayFont
        when: titleFont.heading !== null
    }
    readonly property Binding weight: Binding {
        target: titleFont.heading
        property: "font.weight"
        value: Theme.displayWeight
        when: titleFont.heading !== null
    }
}
