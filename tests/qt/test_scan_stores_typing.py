# ruff: noqa: F811
"""A scan started with the mouse stores the description still being typed first.

The primary button keeps Enter off itself (it takes no focus on a click), so leaving the strip's
field must not depend on the button taking the focus: pressing it moves the focus to the page, as
leaving the field always did, and the edit is stored before the scan is asked for."""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from test_load_and_scan_ui import window  # noqa: E402, F401
from test_qt_smoke import _wait, qapp  # noqa: E402, F401


def _log_edits_and_scans(bridge, monkeypatch):
    log: list = []
    controller = bridge._controller
    apply = controller.apply_meta_edit

    def edit(*args, **kwargs):
        log.append(("edit", args[1:3]))
        return apply(*args, **kwargs)

    monkeypatch.setattr(controller, "apply_meta_edit", edit)
    monkeypatch.setattr(controller, "scan", lambda: log.append("scan"))
    return log


def _type(root, text):
    field = root.findChild(QQuickItem, "metaDescription")
    field.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    QTest.qWait(30)
    for char in text:  # no Enter: the owner is still typing
        key = Qt.Key.Key_Space if char == " " else Qt.Key(ord(char.upper()))
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QGuiApplication.sendEvent(
                root, QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier, char)
            )
    QCoreApplication.processEvents()
    assert field.hasActiveFocus() and field.property("text") == text
    return field


def _mouse_click(root, name):
    item = root.findChild(QQuickItem, name)
    assert item is not None and item.isVisible() and item.isEnabled(), name
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QCoreApplication.processEvents()


def test_a_mouse_click_on_scan_stores_the_description_first(window, monkeypatch):
    bridge, root, _scanner, _prefs = window()
    log = _log_edits_and_scans(bridge, monkeypatch)
    field = _type(root, "Trip two")
    _mouse_click(root, "primaryActionButton")
    _wait(bridge, lambda: "scan" in log)
    assert log == [("edit", ("description", "Trip two")), "scan"]
    assert not field.hasActiveFocus()  # the focus left the field, as it always did
    store = bridge._controller._session.store
    assert store.snapshot().description == "Trip two"


def test_the_click_leaves_enter_off_the_button(window, monkeypatch):
    """The reason the button takes no focus still holds: Enter after a click is the page's."""
    bridge, root, _scanner, _prefs = window()
    _log_edits_and_scans(bridge, monkeypatch)
    _type(root, "x")
    _mouse_click(root, "primaryActionButton")
    button = root.findChild(QQuickItem, "primaryActionButton")
    assert not button.hasActiveFocus()
    page = root.findChild(QQuickItem, "mainPage")
    assert page.hasActiveFocus()


def test_switch_collection_stores_the_description_before_closing(qapp, sweep600_dir, tmp_path):
    import test_qt_smoke as smoke
    from switch_rig import Rig, saved, stored

    rig = Rig(sweep600_dir, smoke.manual_export_prefs())
    try:
        directory = stored(tmp_path / "A", "x", collection="Fam", box=2)
        rig.open_ready(directory)
        _type(rig.root, "Late words")
        _mouse_click(rig.root, "switchCollectionButton")
        rig.wait(lambda: not rig.bridge.hasBatch and rig.bridge.switchCarry != {})
        assert saved(directory)["description"] == "Late words"
    finally:
        rig.close()
