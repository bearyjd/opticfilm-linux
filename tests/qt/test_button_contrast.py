"""Two follow-ups from the review of the sunset look (#194).

SoftButton keeps the outline the Basic button draws when the desktop asks for high contrast, and
the icon on a filled pill is drawn in the pill's text colour, so it reads as well as the label.
"""

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.qt
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from layout_fixture import pump
from PySide6.QtCore import QCoreApplication, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QIcon
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtWidgets import QApplication

from opticfilm_linux.app.qt.app import configure_style, qml_main

QML = Path(qml_main()).parent
# A glyph in a fixed mid grey, like an untinted theme icon, in a theme of its own: the headless
# test image has no icon theme.
GLYPH = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16">'
    '<path d="M2 10 L8 3 L14 10 Z M2 12 H14 V14 H2 Z" fill="#777777"/></svg>'
)
WINDOW = """
import QtQuick
import QtQuick.Controls as QQC2
import "."
QQC2.ApplicationWindow {
    width: 400; height: 220; visible: true; color: Theme.window
    property bool darkMode: true
    property string iconName: ""
    property bool contrast: false
    readonly property bool themeContrast: Theme.highContrast
    readonly property color text: Theme.text
    readonly property color track: Theme.track
    readonly property color accent: Theme.accent
    readonly property color accentText: Theme.accentText
    function useDesktopContrast() { contrastBinding.when = false }
    Binding { target: Theme; property: "dark"; value: darkMode }
    Binding { id: contrastBinding; target: Theme; property: "highContrast"; value: contrast }
    PillButton { objectName: "pill"; x: 20; y: 20; width: 200; height: 48
                 text: "Eject"; icon.name: iconName }
    SoftButton { objectName: "soft"; x: 20; y: 100; width: 200; height: 48; text: "Load" }
}
"""


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication(["button-contrast"])
    search_paths, theme = QIcon.themeSearchPaths(), QIcon.themeName()
    configure_style()
    _icon_theme(tmp_path)
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(WINDOW.encode(), QUrl.fromLocalFile(str(QML / "ButtonContrastProbe.qml")))
    root = component.create()
    assert root is not None, component.errors()
    root.setProperty("iconName", "probe-glyph")
    pump(100)
    yield root
    root.close()
    root.deleteLater()
    engine.deleteLater()
    QCoreApplication.processEvents()
    QIcon.setThemeSearchPaths(search_paths)
    QIcon.setThemeName(theme)
    assert app is not None


def _icon_theme(root):
    folder = root / "icons" / "probe" / "16x16" / "actions"
    folder.mkdir(parents=True)
    (folder / "probe-glyph.svg").write_text(GLYPH)
    (root / "icons" / "probe" / "index.theme").write_text(
        "[Icon Theme]\nName=probe\nDirectories=16x16/actions\n\n"
        "[16x16/actions]\nSize=16\nType=Scalable\nMinSize=8\nMaxSize=256\n"
    )
    QIcon.setThemeSearchPaths([str(root / "icons"), *QIcon.themeSearchPaths()])
    QIcon.setThemeName("probe")


def _find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        found = _find(child, name)
        if found is not None:
            return found
    return None


def _item(root, name):
    found = _find(root.contentItem(), name)
    assert found is not None, name
    return found


def _image(root):
    pump(100)
    image = root.grabWindow()
    assert not image.isNull()
    return image.scaled(root.width(), root.height())


def _contrast(first, second):
    def luminance(color):
        channels = (color.redF(), color.greenF(), color.blueF())
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))

    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def _edge(image, item):
    """The colour of the button's left edge, half way down."""
    point = item.mapToScene(QPointF(0.5, item.height() / 2))
    return image.pixelColor(int(point.x()), int(point.y())).name()


def _inner(image, item):
    point = item.mapToScene(QPointF(4, item.height() / 2))
    return image.pixelColor(int(point.x()), int(point.y())).name()


@pytest.mark.parametrize("dark", [True, False], ids=["dark", "light"])
def test_soft_button_draws_an_outline_only_when_high_contrast_is_asked(window, dark):
    window.setProperty("darkMode", dark)
    soft = _item(window, "soft")
    track = window.property("track").name()
    image = _image(window)
    assert _edge(image, soft) == track  # the soft look: no outline normally

    window.setProperty("contrast", True)
    image = _image(window)
    assert _edge(image, soft) == window.property("text").name()
    assert _inner(image, soft) == track  # one pixel, as the Basic button draws it


def test_high_contrast_follows_the_desktop_setting(window):
    window.useDesktopContrast()
    pump()
    hints = QGuiApplication.styleHints()
    accessibility = hints.accessibility()
    asked = accessibility.contrastPreference()
    assert window.property("themeContrast") == (asked == Qt.ContrastPreference.HighContrast)


def _icon_pixels(image, icon, fill):
    top_left = icon.mapToScene(QPointF(0, 0))
    left, top = int(top_left.x()), int(top_left.y())
    pixels = []
    for x in range(left, left + int(icon.width())):
        for y in range(top, top + int(icon.height())):
            color = image.pixelColor(x, y)
            if _contrast(color, fill) > 1.05:
                pixels.append(color)
    return pixels


@pytest.mark.parametrize("dark", [True, False], ids=["dark", "light"])
def test_the_icon_on_a_filled_pill_reads_as_well_as_its_label(window, dark):
    window.setProperty("darkMode", dark)
    icon = _item(window, "pillIcon")
    assert isinstance(icon, QQuickItem) and icon.isVisible()
    fill = QColor(window.property("accent"))
    pixels = _icon_pixels(_image(window), icon, fill)
    assert len(pixels) > 20, "the icon was not drawn"
    best = max(_contrast(color, fill) for color in pixels)
    label = _contrast(QColor(window.property("accentText")), fill)
    assert best >= 4.5, f"icon contrast {best:.2f}:1"
    assert best == pytest.approx(label, rel=0.05)  # drawn in the label's own colour
