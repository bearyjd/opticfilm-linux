"""Contact sheet gestures and Inspector edits reach the real selection controller."""
# ruff: noqa: F811

import dataclasses
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QPointF, Qt, QUrl
from PySide6.QtGui import QAccessible, QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import isValid
from test_qt_smoke import _wait, loaded, qapp  # noqa: F401
from theme_metrics import theme_metrics

from opticfilm_linux.batch.model import (
    Flag,
    SlideRecord,
    SlideSettings,
    SlideStatus,
    TrayRecord,
    TrayStage,
)
from opticfilm_linux.batch.runner import BatchRunner

_VISUAL_REFERENCES = []


@pytest.fixture
def sheet_window(loaded, tmp_path, monkeypatch):
    bridge, engine, warnings = loaded
    # These tests edit metadata; preview rendering has separate integration coverage.
    monkeypatch.setattr(BatchRunner, "_queue_stale_previews", lambda self: None)
    bridge.newBatch(QUrl.fromLocalFile(str(tmp_path)).toString(), "Sheet", "", "", 600)
    _wait(bridge, lambda: bridge.hasBatch)
    store = bridge._controller._session.store
    trays = tuple(
        TrayRecord(number, TrayStage.REVIEW, slides=tuple(SlideRecord(p) for p in range(1, 5)))
        for number in (1, 2)
    )
    store.update(lambda m: dataclasses.replace(m, trays=trays))
    bridge._controller._rebuild()
    _wait(bridge, lambda: bridge.sheet.rowCount() == 2)
    root = engine.rootObjects()[0]
    root.setHeight(1100)
    root.setWidth(1500)
    _wait(bridge, lambda: _visual(root, "slideThumb_1_4") is not None)
    page = root.findChild(QQuickItem, "mainPage")
    page.forceActiveFocus()
    QTest.qWait(100)
    yield bridge, root, store, warnings
    assert warnings == []


def _visual(root, name):
    if root.objectName() == name:
        return root
    direct = root.findChild(QQuickItem, name)
    if direct is not None and isValid(direct):
        _VISUAL_REFERENCES.append(direct)
        return direct
    if not isinstance(root, QQuickItem):
        return _visual(root.findChild(QQuickItem, "sheetView"), name)
    children = root.childItems()
    _VISUAL_REFERENCES.extend(children)
    for child in children:
        found = _visual(child, name)
        if found is not None:
            return found
    return None


def _tap(root, name, modifiers=Qt.KeyboardModifier.NoModifier, x_fraction=0.5):
    QTest.qWait(50)
    item = _visual(root, name)
    assert item is not None and item.isVisible(), name
    point = item.mapToScene(QPointF(item.width() * x_fraction, item.height() / 2))
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, modifiers, point.toPoint())
    QCoreApplication.processEvents()


def _statuses(store):
    return [s.status for tray in store.snapshot().trays for s in tray.slides]


def test_click_shift_ctrl_and_keyboard_selection_across_trays(sheet_window):
    bridge, root, _store, _warnings = sheet_window
    _tap(root, "slideThumb_2_1")
    _wait(bridge, lambda: bridge.selection == [[2, 1]])
    _tap(root, "slideThumb_1_4", Qt.KeyboardModifier.ShiftModifier)
    _wait(bridge, lambda: len(bridge.selection) == 8)
    _tap(root, "slideThumb_2_2", Qt.KeyboardModifier.ControlModifier)
    _wait(bridge, lambda: len(bridge.selection) == 7)
    assert [2, 2] not in bridge.selection
    QTest.keyClick(root, Qt.Key.Key_Escape)
    _wait(bridge, lambda: not bridge.selection)
    QTest.keyClick(root, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _wait(bridge, lambda: len(bridge.selection) == 8)
    _tap(root, "slideThumb_2_4")
    QTest.keyClick(root, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    _wait(bridge, lambda: bridge.selection == [[1, 1], [2, 4]])
    assert bridge.selectionFocus == [1, 1]
    QTest.keyClick(root, Qt.Key.Key_Up)
    _wait(bridge, lambda: bridge.selectionFocus == [2, 1])
    sheet = _visual(root, "sheetView")
    point = sheet.mapToScene(QPointF(sheet.width() / 2, sheet.height() - 8))
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, pos=point.toPoint())
    _wait(bridge, lambda: not bridge.selection)


def test_bulk_inspector_mixed_slider_and_review_keys(sheet_window):
    bridge, root, store, _warnings = sheet_window
    store.update_tray(
        1,
        slides=(
            SlideRecord(1, settings=SlideSettings(brightness_ev=1)),
            *(SlideRecord(p) for p in range(2, 5)),
        ),
    )
    bridge._controller._rebuild()
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8)
    label = root.findChild(QObject, "brightnessValue")
    _wait(bridge, lambda: "mixed" in label.property("text"))
    _tap(root, "brightnessSlider", x_fraction=0.8)
    _wait(
        bridge,
        lambda: (
            len({s.settings.brightness_ev for t in store.snapshot().trays for s in t.slides}) == 1
        ),
    )
    _wait(bridge, lambda: "mixed" not in label.property("text"))
    root.findChild(QQuickItem, "mainPage").forceActiveFocus()
    QTest.keyClick(root, Qt.Key.Key_Space)
    _wait(bridge, lambda: all(s is SlideStatus.ACCEPTED for s in _statuses(store)))
    QTest.keyClick(root, Qt.Key.Key_R)
    _wait(bridge, lambda: all(s is SlideStatus.PENDING for s in _statuses(store)))
    QTest.keyClick(root, Qt.Key.Key_N)
    _wait(bridge, lambda: all(s is SlideStatus.NEEDS_LOOK for s in _statuses(store)))
    QTest.keyClick(root, Qt.Key.Key_A)
    _wait(bridge, lambda: all(s is SlideStatus.ACCEPTED for s in _statuses(store)))


def test_inspector_preview_segments_and_tray_selection(sheet_window):
    bridge, root, _store, _warnings = sheet_window
    _tap(root, "sheetTray_2")
    _wait(bridge, lambda: len(bridge.selection) == 4)
    panel = root.findChild(QObject, "inspectorPanel")
    assert panel.property("singleTray") == 2
    mode = root.findChild(QObject, "previewMode")
    segment = _visual(mode, "segment0")
    assert QMetaObject.invokeMethod(segment, "click")
    assert panel.property("showBefore")
    assert QMetaObject.invokeMethod(_visual(mode, "segment1"), "click")
    assert not panel.property("showBefore")
    _tap(root, "sheetTray_1", Qt.KeyboardModifier.ControlModifier)
    _wait(bridge, lambda: len(bridge.selection) == 8)
    assert panel.property("singleTray") == -1


def test_select_all_keeps_inspector_and_queue_on_focused_tray(sheet_window):
    bridge, root, store, _warnings = sheet_window
    store.update(
        lambda manifest: dataclasses.replace(
            manifest,
            trays=tuple(TrayRecord(n, TrayStage.REVIEW, slides=(SlideRecord(1),)) for n in (4, 5)),
        )
    )
    bridge._controller._rebuild()
    _wait(bridge, lambda: _visual(root, "slideThumb_4_1") is not None)
    _tap(root, "slideThumb_4_1")
    _wait(bridge, lambda: bridge.selectedTray == 4)
    QTest.keyClick(root, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    _wait(bridge, lambda: bridge.selectionFocus == [5, 1])
    assert bridge.selectedTray == 5
    assert bridge.focusedSlide["tray"] == 5
    card = root.findChild(QQuickItem, "inspectorPreviewCard")
    content = card.property("contentItem")
    assert content.x() == card.property("leftPadding")
    assert content.y() == card.property("topPadding")
    assert content.width() + content.x() <= card.width() - card.property("rightPadding")
    assert content.height() + content.y() <= card.height() - card.property("bottomPadding")


def test_rotate_buttons_are_legible_named_and_rotate_selection(sheet_window):
    bridge, root, store, _warnings = sheet_window
    metrics = theme_metrics(root)
    _tap(root, "slideThumb_2_1")
    _wait(bridge, lambda: bridge.selection == [[2, 1]])
    for name, label, rotation in [
        ("rotateSelectionLeft", "Rotate left", 270),
        ("rotateSelectionRight", "Rotate right", 0),
    ]:
        button = root.findChild(QQuickItem, name)
        assert button.property("font").pixelSize() == metrics["fontRotation"]
        assert button.height() >= metrics["controlHeight"]
        accessible = QAccessible.queryAccessibleInterface(button)
        assert accessible.text(QAccessible.Text.Name) == label
        assert QMetaObject.invokeMethod(button, "click")
        _wait(
            bridge,
            lambda expected=rotation: (
                store.snapshot().trays[1].slides[0].settings.rotation == expected
            ),
        )


@pytest.mark.parametrize("selected", [False, True])
def test_queue_error_tracks_theme_with_readable_contrast(sheet_window, selected):
    bridge, root, store, _warnings = sheet_window
    store.update_tray(2, error="Scanner disconnected")
    bridge._controller._rebuild()
    bridge.selectSlide(2 if selected else 1, 1, 0)
    _wait(bridge, lambda: bridge.selectedTray == (2 if selected else 1))
    queue = root.findChild(QQuickItem, "trayQueue")
    _wait(bridge, lambda: _visual(queue, "trayError2") is not None)
    error = _visual(queue, "trayError2")
    for theme, expected, background in [
        ("dark", "#ff95a3", "#43384e" if selected else "#17141c"),
        ("light", "#ad1f1f", "#e8dcc9" if selected else "#f8f3ea"),
    ]:
        bridge.setTheme(theme)
        QTest.qWait(50)
        assert error.property("color").name() == expected
        if selected:
            row = error.parentItem().parentItem()
            assert row.property("background").property("color").name() == background

        def luminance(rgb):
            channels = [int(rgb[i : i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return sum(
                c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True)
            )

        values = sorted((luminance(expected), luminance(background)))
        assert (values[1] + 0.05) / (values[0] + 0.05) >= 4.5


def test_reexport_confirmation_can_cancel_and_dispatches_once(sheet_window, monkeypatch):
    from unittest.mock import Mock

    bridge, root, _store, _warnings = sheet_window
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8)
    dispatch = Mock()
    monkeypatch.setattr(bridge._controller, "reexport_selection", dispatch)
    button = root.findChild(QObject, "reexportSelection")
    assert QMetaObject.invokeMethod(button, "click")
    dialog = root.findChild(QObject, "reexportSelectionDialog")
    _wait(bridge, lambda: dialog.property("opened"))
    assert "new numbered files" in dialog.property("subtitle")
    dispatch.assert_not_called()
    assert QMetaObject.invokeMethod(dialog, "reject")
    dispatch.assert_not_called()
    assert QMetaObject.invokeMethod(button, "click")
    _wait(bridge, lambda: dialog.property("opened"))
    assert QMetaObject.invokeMethod(dialog, "accept")
    dispatch.assert_called_once_with()


def test_sidebar_filters_scroll_to_old_trays_and_keep_review_keys(sheet_window):
    bridge, root, store, _warnings = sheet_window
    trays = tuple(
        TrayRecord(
            n,
            TrayStage.REVIEW,
            slides=tuple(
                SlideRecord(p, flags=(Flag.DUST,) if (n, p) == (1, 1) else ()) for p in range(1, 5)
            ),
            auto_failed=(2,) if n == 2 else (),
        )
        for n in range(1, 13)
    )
    store.update(lambda m: dataclasses.replace(m, trays=trays))
    bridge._controller._rebuild()
    _wait(bridge, lambda: bridge.sheet.rowCount() == 12)
    assert _visual(root, "selectFlagged").property("text") == "Select flagged (1)"
    assert _visual(root, "selectFailed").property("text") == "Select failed (1)"
    _tap(root, "selectFlagged")
    _wait(bridge, lambda: bridge.selection == [[1, 1]])
    sheet = _visual(root, "sheetView")
    _wait(bridge, lambda: sheet.property("contentY") > 1000)
    _wait(bridge, lambda: root.activeFocusItem().objectName() == "mainPage")
    QTest.keyClick(root, Qt.Key.Key_Space)
    _wait(bridge, lambda: store.snapshot().trays[0].slides[0].status is SlideStatus.ACCEPTED)
    _tap(root, "selectFailed")
    _wait(bridge, lambda: bridge.selection == [[2, 2]])
    assert bridge.selectionFocus == [2, 2]
    assert sheet.property("contentY") > 1000


def test_slider_drag_commits_once_on_release_and_undo_restores_start(sheet_window):
    bridge, root, store, _warnings = sheet_window
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8)
    slider = _visual(root, "brightnessSlider")
    start = slider.mapToScene(QPointF(slider.width() / 2, slider.height() / 2)).toPoint()
    QTest.mousePress(root, Qt.MouseButton.LeftButton, pos=start)
    for fraction in (0.6, 0.7, 0.8):
        end = slider.mapToScene(QPointF(slider.width() * fraction, slider.height() / 2))
        QTest.mouseMove(root, end.toPoint(), delay=30)
        QCoreApplication.processEvents()
        bridge.poll()
    assert not bridge.undoLabel
    assert all(s.settings.brightness_ev == 0 for t in store.snapshot().trays for s in t.slides)
    QTest.mouseRelease(root, Qt.MouseButton.LeftButton, pos=end.toPoint())
    _wait(bridge, lambda: bool(bridge.undoLabel))
    assert len(bridge._controller._undo) == 1
    assert all(s.settings.brightness_ev > 0 for t in store.snapshot().trays for s in t.slides)
    bridge.undo()
    _wait(bridge, lambda: not bridge.undoLabel)
    assert all(s.settings.brightness_ev == 0 for t in store.snapshot().trays for s in t.slides)


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_bare_enter_dispatches_only_scan(sheet_window, monkeypatch, key):
    bridge, root, _store, _warnings = sheet_window
    _wait(bridge, lambda: bridge.canScan)
    assert not bridge.canLoadAndScan
    log: list[str] = []
    for name in ("scan", "load_and_scan", "load_next_holder", "first_load", "eject_holder"):
        monkeypatch.setattr(bridge._controller, name, lambda name=name: log.append(name))
    root.findChild(QQuickItem, "mainPage").forceActiveFocus()
    QTest.qWait(QGuiApplication.styleHints().mouseDoubleClickInterval() + 100)  # a new page waits
    QTest.keyClick(root, key)
    QCoreApplication.processEvents()
    assert log == ["scan"]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_on_a_focused_slider_does_not_scan(sheet_window, monkeypatch, key):
    """A slider ignores Enter, so the key reaches the page: it must not start the motor."""
    bridge, root, _store, _warnings = sheet_window
    log: list[str] = []
    for name in ("scan", "load_and_scan", "load_next_holder", "first_load", "eject_holder"):
        monkeypatch.setattr(bridge._controller, name, lambda name=name: log.append(name))
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8 and bridge.canScan)
    assert not bridge.canLoadAndScan
    slider = _visual(root, "brightnessSlider")
    slider.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.qWait(30)
    assert slider.hasActiveFocus()
    QTest.keyClick(root, key)
    QCoreApplication.processEvents()
    assert log == []


def test_mirror_checked_state_tracks_model_after_click_and_undo(sheet_window):
    bridge, root, _store, _warnings = sheet_window
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8)
    button = root.findChild(QObject, "mirrorSelection")
    assert not button.property("checked")
    assert QMetaObject.invokeMethod(button, "click")
    _wait(bridge, lambda: bridge.selectionSummary["settings"]["mirror"] is True)
    assert button.property("checked")
    bridge.undo()
    _wait(bridge, lambda: bridge.selectionSummary["settings"]["mirror"] is False)
    assert not button.property("checked")


def test_mirror_does_not_toggle_before_model_confirms_edit(sheet_window, monkeypatch):
    from unittest.mock import Mock

    bridge, root, _store, _warnings = sheet_window
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8)
    dispatch = Mock()
    monkeypatch.setattr(bridge._controller, "mirror_selection", dispatch)
    button = root.findChild(QObject, "mirrorSelection")
    assert QMetaObject.invokeMethod(button, "click")
    dispatch.assert_called_once_with()
    assert not button.property("checked")


def test_slider_keyboard_arrow_commits_without_pointer_release(sheet_window):
    bridge, root, store, _warnings = sheet_window
    bridge.selectAll()
    _wait(bridge, lambda: len(bridge.selection) == 8)
    slider = _visual(root, "brightnessSlider")
    slider.forceActiveFocus()
    QTest.keyClick(root, Qt.Key.Key_Right)
    _wait(bridge, lambda: bool(bridge.undoLabel))
    assert len(bridge._controller._undo) == 1
    assert all(s.settings.brightness_ev > 0 for t in store.snapshot().trays for s in t.slides)


def test_empty_failed_tray_header_enables_rescan_confirmation(sheet_window):
    bridge, root, store, _warnings = sheet_window
    store.update(lambda m: dataclasses.replace(m, trays=(TrayRecord(1, TrayStage.FAILED),)))
    bridge._controller._rebuild()
    _wait(bridge, lambda: bridge.sheet.rowCount() == 1 and bridge.canScan)
    _tap(root, "sheetTray_1")
    panel = root.findChild(QObject, "inspectorPanel")
    _wait(bridge, lambda: panel.property("singleTray") == 1)
    assert panel.property("count") == 0
    button = root.findChild(QQuickItem, "rescanSelectionTray")
    assert button.isEnabled()
    _tap(root, "rescanSelectionTray")
    dialog = root.findChild(QObject, "rescanSelectionDialog")
    _wait(bridge, lambda: dialog.property("opened"))
    assert "tray 1" in dialog.property("title")
    assert "old scan is kept until you approve the new one" in dialog.property("subtitle")
    assert QMetaObject.invokeMethod(dialog, "reject")


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Return])
def test_tray_header_keyboard_control_modifier_keeps_existing_selection(sheet_window, key):
    bridge, root, _store, _warnings = sheet_window
    _tap(root, "sheetTray_1")
    _wait(bridge, lambda: bridge.selection == [[1, p] for p in range(1, 5)])
    header = _visual(root, "sheetTray_2")
    header.forceActiveFocus()
    QTest.keyClick(root, key, Qt.KeyboardModifier.ControlModifier)
    _wait(bridge, lambda: len(bridge.selection) == 8)
    QTest.qWait(100)
    bridge.poll()
    assert bridge.selection == [[n, p] for n in (1, 2) for p in range(1, 5)]


def test_selection_confirmations_are_owned_by_page(sheet_window):
    bridge, root, _store, _warnings = sheet_window
    page = root.findChild(QObject, "mainPage")
    reexport = root.findChild(QObject, "reexportSelectionDialog")
    content = page.property("contentItem")
    assert reexport.parent() == content
    recover = root.findChild(QObject, "recoverDialog")
    assert recover.parent() == content
    queue = root.findChild(QObject, "trayQueue")
    queue.recoverRequested.emit(2)
    _wait(bridge, lambda: recover.property("opened"))
    assert recover.property("title") == "Recover raw scans of tray 2?"
    bridge.batchReplaced.emit()
    _wait(bridge, lambda: not recover.property("visible"))
