"""The window reports when the owner is busy, and scrolls to the tray the view follows to."""
# ruff: noqa: F811

import dataclasses
import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

from PySide6.QtCore import QMetaObject, QObject, QPoint, Qt
from PySide6.QtQml import QQmlEngine, QQmlExpression
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from test_contact_sheet_ui import _tap, _visual, sheet_window  # noqa: F401
from test_qt_smoke import _wait, loaded, qapp  # noqa: F401

from controller_helpers import gate_enhancement
from opticfilm_linux.batch.events import TrayStageChanged
from opticfilm_linux.batch.model import SlideRecord, TrayRecord, TrayStage

PAGE_DIALOGS = (
    "reexportDialog",
    "recoverDialog",
    "rescanDialog",
    "heldReleaseDialog",
    "confirmScannerDialog",
    "finishBoxDialog",
    "exportDialog",
    "emptyFramesDialog",
    "freeSpaceDialog",
    "orientationDialog",
    "loadHelpDialog",
    "workflowSettingsDialog",
    "trayMetaDialog",
)
WINDOW_DIALOGS = ("firstLoadQuitDialog", "waitDialog")
NEW_TRAY = 5
# An object declared in each QML file: the file's ids are visible from its context.
IN_PAGE, IN_SHEET, IN_STRIP, IN_WINDOW = "reviewArea", "trayMenu", "metaDescription", "themeToggle"
IN_FIRST_LOAD = "firstLoadText"


def _run(root, object_name, script):
    """Evaluate ``script`` where the ids of the object's QML file are visible."""
    item = root.findChild(QObject, object_name)
    assert item is not None, object_name
    expression = QQmlExpression(QQmlEngine.contextForObject(item), item, script)
    value, _undefined = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value


def _editing(bridge, root):
    """What the window says, once the controller has been told the same."""
    shown = root.findChild(QQuickItem, "mainPage").property("ownerEditing")
    assert bridge._controller._editing is shown
    return shown


def _wait_editing(bridge, root, expected):
    page = root.findChild(QQuickItem, "mainPage")
    _wait(
        bridge,
        lambda: (
            page.property("ownerEditing") is expected and bridge._controller._editing is expected
        ),
    )


def _dialog(script_object, dialog):
    def switch(action):
        def run(bridge, root):
            _run(root, script_object, f"{dialog}.{action}()")

        return run

    return switch("open"), switch("close")


def _held_open(bridge, root):
    # the dialog closes itself unless it still names the held tray
    _run(root, IN_PAGE, "heldReleaseDialog.tray = bridge.heldTray; heldReleaseDialog.open()")


def _strip_focus(bridge, root):
    field = root.findChild(QObject, "metaDescription")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)


def _strip_button_focus(bridge, root):
    box = root.findChild(QObject, "metaBatchScope")  # in the strip, but no text cursor
    box.forceActiveFocus(Qt.FocusReason.TabFocusReason)


def _to_review(bridge, root):
    _run(root, IN_PAGE, "page.focusReview()")


def _dirty(name):
    def switch(value):
        def run(bridge, root):
            _run(root, IN_STRIP, f"strip.{name} = {value}")

        return run

    return switch("true"), switch("false")


def _tray_menu_open(bridge, root):
    _run(root, IN_SHEET, "sheet.openTrayMenu(1, sheet)")


def _tray_menu_close(bridge, root):
    _run(root, IN_SHEET, "trayMenu.close()")


MORE_BUTTON = """(function() {
    const items = overflowBar.contentItem.children;
    for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.visible && item.action && item.action.tooltip === "More Actions") {
            const centre = item.mapToItem(null, item.width / 2, item.height / 2);
            return Math.round(centre.x) + "," + Math.round(centre.y);
        }
    }
    return "";
})()"""


def _overflow_open(bridge, root):
    """A real click on the overflow button."""
    x, y = (int(part) for part in _run(root, IN_PAGE, MORE_BUTTON).split(","))
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))


def _escape(bridge, root):
    QTest.keyClick(root, Qt.Key.Key_Escape)


CASES = {
    "strip text field": (_strip_focus, _to_review),
    "strip control without a cursor": (_strip_button_focus, _to_review),
    "typed description without focus": _dirty("descriptionDirty"),
    "typed date without focus": _dirty("dateDirty"),
    "tray menu": (_tray_menu_open, _tray_menu_close),
    "first load cancel question": _dialog(IN_FIRST_LOAD, "cancelDialog"),
    "overflow menu": (_overflow_open, _escape),
    **{name: _dialog(IN_PAGE, name) for name in PAGE_DIALOGS},
    "heldReleaseDialog": (_held_open, _dialog(IN_PAGE, "heldReleaseDialog")[1]),
    **{name: _dialog(IN_WINDOW, name) for name in WINDOW_DIALOGS},
}


@pytest.mark.parametrize("name", CASES)
def test_typing_marks_editing(sheet_window, name):
    bridge, root, _store, _warnings = sheet_window
    opened, closed = CASES[name]
    _wait_editing(bridge, root, False)
    opened(bridge, root)
    _wait_editing(bridge, root, True)
    closed(bridge, root)
    _wait_editing(bridge, root, False)


@pytest.mark.parametrize(
    "name",
    [name for name in CASES if name.endswith(("Dialog", "menu", "question"))],
)
def test_editing_is_marked_as_soon_as_an_editor_starts_to_open(sheet_window, name):
    """Not only once the enter transition has ended."""
    bridge, root, _store, _warnings = sheet_window
    opened, closed = CASES[name]
    _wait_editing(bridge, root, False)
    opened(bridge, root)
    assert _editing(bridge, root) is True
    closed(bridge, root)
    _wait_editing(bridge, root, False)


def test_a_new_page_reports_its_state_to_the_controller(sheet_window):
    bridge, root, _store, _warnings = sheet_window
    assert _editing(bridge, root) is False
    _strip_focus(bridge, root)
    _wait_editing(bridge, root, True)
    bridge._controller.set_editing(False)  # as an attach does while the page stays
    bridge.batchReplaced.emit()
    assert _editing(bridge, root) is True


def _click_old_slide(bridge, root):
    _tap(root, "slideThumb_1_1")
    _wait(bridge, lambda: bridge.selection == [[1, 1]])


@pytest.mark.parametrize(
    "occupy",
    [_strip_focus, _click_old_slide],
    ids=["typing", "slide clicked"],
)
def test_owner_busy_before_the_follow_is_shown_keeps_the_view(sheet_window, occupy):
    """The tray is ready and drained, but the refresh that would show it has not run yet."""
    bridge, root, _store, _warnings = sheet_window
    controller = bridge._controller

    def settle():
        controller._refresher.submit(lambda: None).result(30)
        bridge.poll()

    controller.select_tray(1)
    controller._refresher.submit(controller._rebuild).result(30)
    settle()
    assert (bridge.selectedTray, bridge.followRevision) == (1, 0)
    gate = threading.Event()
    controller._refresher.submit(gate.wait, 30)
    try:
        controller._session.runner.events.put(TrayStageChanged(2, TrayStage.REVIEW))
        bridge.poll()
        occupy(bridge, root)
    finally:
        gate.set()
    for _ in range(2):  # the held refresh, then one more
        settle()
        controller._refresher.submit(controller._rebuild).result(30)
    bridge.poll()
    assert (bridge.selectedTray, bridge.followRevision) == (1, 0)


def _add_trays(bridge, store, numbers):
    added = tuple(
        TrayRecord(n, TrayStage.REVIEW, slides=tuple(SlideRecord(p) for p in range(1, 5)))
        for n in numbers
    )
    store.update(lambda m: dataclasses.replace(m, trays=m.trays + added))
    bridge._controller._rebuild()
    _wait(bridge, lambda: bridge.sheet.rowCount() == NEW_TRAY - 1)


def _row_on_screen(root, bridge, number):
    index = bridge.sheet.indexOfTray(number)
    assert index >= 0
    return _run(
        root,
        IN_PAGE,
        f"(function() {{ const row = sheet.itemAtIndex({index});"
        " return !!row && row.y + row.height > sheet.contentY"
        " && row.y < sheet.contentY + sheet.height; })()",
    )


@pytest.mark.parametrize("ctrl_clicked_off", [False, True], ids=["untouched", "ctrl-click off"])
def test_followed_tray_scrolls_into_view(sheet_window, monkeypatch, ctrl_clicked_off):
    bridge, root, store, _warnings = sheet_window
    release = gate_enhancement(monkeypatch)
    release.clear()
    _add_trays(bridge, store, range(3, NEW_TRAY))  # enough rows to scroll one off screen
    root.setWidth(1100)
    root.setHeight(700)
    QTest.qWait(100)
    if ctrl_clicked_off:
        control = Qt.KeyboardModifier.ControlModifier
        _wait(bridge, lambda: _visual(root, "slideThumb_4_1") is not None)
        _tap(root, "slideThumb_4_1")
        _wait(bridge, lambda: bridge.selection == [[4, 1]])
        _tap(root, "slideThumb_4_1", control)
        _wait(bridge, lambda: bridge.selection == [])
        assert bridge.selectionFocus == [4, 1]  # the keyboard focus stays on that slide
    try:
        _wait(bridge, lambda: bridge.canScan)
        bridge.scan()
        _wait(bridge, lambda: _stage(bridge, NEW_TRAY) == TrayStage.ENHANCING.value)
        sheet = root.findChild(QQuickItem, "sheetView")
        assert QMetaObject.invokeMethod(sheet, "positionViewAtEnd")
        QTest.qWait(100)
        assert not _row_on_screen(root, bridge, NEW_TRAY)
    finally:
        release.set()
    _wait(bridge, lambda: bridge.selectedTray == NEW_TRAY)
    _wait(bridge, lambda: _row_on_screen(root, bridge, NEW_TRAY))
    assert bridge.followRevision >= 1


def _stage(bridge, number):
    return next(
        (t.stage.value for t in bridge._state.trays if t.number == number),
        None,
    )
