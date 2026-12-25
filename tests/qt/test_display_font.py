"""Titles and pills use the bundled face, never a fake bold; body text keeps the system font."""

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.qt
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from layout_fixture import pump
from PySide6.QtCore import QCoreApplication, QMetaObject, QUrl
from PySide6.QtGui import QFont
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtWidgets import QApplication

from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.prefs import MemoryPrefs
from opticfilm_linux.app.qt.app import configure_style, qml_main
from opticfilm_linux.app.qt.bridge import Bridge
from opticfilm_linux.scanner.fake import FakeScanner

QML = Path(qml_main()).parent
KEEP = []


@pytest.fixture
def engine():
    app = QApplication.instance() or QApplication(["display-font"])
    configure_style()
    engine = QQmlEngine()
    yield engine
    KEEP.clear()
    engine.deleteLater()
    QCoreApplication.processEvents()
    assert app is not None


def build(engine, body):
    component = QQmlComponent(engine)
    source = f'import QtQuick\nimport org.kde.kirigami as Kirigami\nimport "."\n{body}'
    component.setData(source.encode(), QUrl.fromLocalFile(str(QML / "DisplayFontProbe.qml")))
    item = component.create()
    assert item is not None, component.errors()
    KEEP.append((component, item))  # PySide drops the item with the last Python reference
    return item


def test_the_bundled_face_loads_and_is_used_at_its_own_weight(engine):
    item = build(
        engine,
        "PillButton { property string face: Theme.displayFont\n"
        "property int faceWeight: Theme.displayWeight; text: 'Scan' }",
    )
    assert item.property("face") == "Righteous"
    font = item.property("font")
    assert font.family() == "Righteous"
    assert font.weight() == QFont.Weight.Normal == item.property("faceWeight")


def test_a_missing_face_falls_back_to_the_system_font(engine):
    item = build(
        engine,
        "Item { property string face: Theme.displayFont\n"
        "property int faceWeight: Theme.displayWeight\n"
        "function lose() { Theme.displayFontLoader.source = Qt.resolvedUrl('no-such-font.ttf') } }",
    )
    assert item.property("face") == "Righteous"
    QMetaObject.invokeMethod(item, "lose")
    assert item.property("face") == QApplication.font().family()
    assert item.property("faceWeight") == QFont.Weight.DemiBold


@pytest.mark.parametrize(
    "dialog", ["ConfirmDialog", "ExportDialog", "LoadHelpDialog", "WorkflowSettingsDialog"]
)
def test_dialog_titles_find_kirigamis_heading(dialog):
    """Guards the lookup in DialogTitleFont.qml against a changed Kirigami."""
    app = QApplication.instance() or QApplication(["display-font"])
    configure_style()
    bridge = Bridge(Controller(lambda _dpi: FakeScanner(Path("unused"))), MemoryPrefs())
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    try:
        item = build(
            engine,
            f"Item {{ {dialog} {{ id: shown; title: 'Synthetic title' }}\n"
            "property var heading: shown.titleFont.heading\n"
            "property string face: heading ? heading.font.family : ''\n"
            "property int faceWeight: heading ? heading.font.weight : 0\n"
            "property string shownText: heading ? heading.text : '' }",
        )
        pump(50)
        assert item.property("shownText") == "Synthetic title"
        assert item.property("face") == "Righteous"
        assert item.property("faceWeight") == QFont.Weight.Normal
    finally:
        KEEP.clear()
        bridge.shutdown()
        engine.deleteLater()
        assert app is not None
