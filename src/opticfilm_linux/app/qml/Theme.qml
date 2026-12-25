// Approved sizing departure: Kirigami gridUnit stays fixed on this stack.
// Follow the application font height above that floor so layout and text grow together.
pragma Singleton
import QtQuick
import org.kde.kirigami as Kirigami

QtObject {
    property bool dark: true
    // The desktop asks for high contrast: controls keep the outlines the Basic style draws then.
    property bool highContrast: Qt.styleHints.accessibility.contrastPreference === Qt.HighContrast

    readonly property color window: dark ? "#17141c" : "#f8f3ea"
    readonly property color card: dark ? "#231e2b" : "#fffdf9"
    readonly property color text: dark ? "#fbf3e6" : "#26122f"
    readonly property color muted: dark ? "#c0b2c4" : "#66546b"
    readonly property color accent: dark ? "#ffb04a" : "#7a1f6b"
    readonly property color pressedAccent: dark ? "#ffc985" : "#5a1450"
    readonly property color accentText: dark ? "#2a1005" : "#ffffff"
    readonly property color line: dark ? "#66566f" : "#bfae9f"
    readonly property color warn: dark ? "#ffe37a" : "#855000"
    readonly property color error: dark ? "#ff95a3" : "#ad1f1f"
    readonly property color danger: error
    readonly property color pressedDanger: dark ? "#ffb5bf" : "#861616"
    readonly property color dangerText: dark ? "#430f1a" : "#ffffff"
    readonly property color track: dark ? "#43384e" : "#e8dcc9"

    // The app icon's two bars. For decoration only: too light to carry text or a state.
    readonly property color sunsetPink: "#ff3d6e"
    readonly property color sunsetOrange: "#ffa03c"
    readonly property url appIcon: Qt.resolvedUrl("../icons/io.github.bearyjd.OpticFilmLinux.svg")

    // Titles, headings and pill buttons only; everything the owner reads or types keeps the system font.
    // Qt draws letters the face lacks in a system font; if the file cannot load, all of it falls back.
    readonly property FontLoader displayFontLoader: FontLoader {
        source: Qt.resolvedUrl("../fonts/Righteous-Regular.ttf")
    }
    readonly property bool displayFontReady: displayFontLoader.status === FontLoader.Ready
    readonly property string displayFont: displayFontReady ? displayFontLoader.font.family : Qt.application.font.family
    // The face has one weight: asking for more would smear it into a fake bold.
    readonly property int displayWeight: displayFontReady ? Font.Normal : Font.DemiBold

    readonly property FontMetrics applicationFontMetrics: FontMetrics {
        id: fontMetrics
        font: Qt.application.font
    }
    readonly property int gu: Math.max(1, Kirigami.Units.gridUnit || 0, fontMetrics.height || 0)
    readonly property int cardRadius: Math.round(gu * 0.8)
    readonly property int controlRadius: Math.round(gu * 0.5)
    readonly property int spacingSmall: Math.round(gu * 0.45)
    readonly property int spacing: Math.round(gu * 0.9)
    readonly property int spacingLarge: Math.round(gu * 1.33)
    readonly property int fontSmall: Math.round(gu * 0.67)
    readonly property int fontBody: Math.round(gu * 0.78)
    readonly property int fontHeading: Math.round(gu * 1.11)
    readonly property int fontRotation: Math.round(gu * 1.33)
    readonly property int controlHeight: Math.max(44, Math.round(gu * 2.45))
    readonly property int iconSmall: Kirigami.Units.iconSizes.small
    readonly property int iconMedium: Kirigami.Units.iconSizes.smallMedium
    readonly property real minCell: 8 * gu
    readonly property real maxCell: 22 * gu
    readonly property real paneMin: 11 * gu
    readonly property real paneMax: 15 * gu
    readonly property real inspectorMin: 16 * gu
    readonly property real inspectorMax: 22 * gu
    // Responsive breakpoints: width classes (compact / medium / expanded) and the short-height class.
    readonly property real compactMax: 50 * gu
    readonly property real expandedMin: 68 * gu
    readonly property real shortMax: 45 * gu
    // review height a short window keeps before it shows the metadata strip: one tray row, px
    readonly property real shortReviewFloor: Math.max(240, 13 * gu)
    // Docked pane widths are these fractions of the page width, clamped by pane/inspector Min/Max.
    readonly property real paneFraction: 0.16
    readonly property real inspectorFraction: 0.25
    readonly property real inspectorPreviewFraction: 0.3
    // Modal side drawers and centred popups never exceed this share of the window.
    readonly property real overlayFraction: 0.9
    readonly property real drawerMax: 22 * gu
    readonly property real popupMax: 32 * gu

    // Width of a side drawer hosting a review pane inside a page of the given width.
    function drawerWidth(pageWidth: real): real {
        return Math.min(drawerMax, overlayFraction * pageWidth);
    }

    function reviewMin(height: real): real {
        return Math.max(17 * gu, 0.5 * height);
    }
}
