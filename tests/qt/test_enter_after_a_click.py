"""Enter after a mouse click on a scanner button (the owner's session of 2026-12-25).

A click on Eject or Load next holder left the keyboard focus on that button, so every later
Enter was swallowed without a word. A click must leave the focus where it was, Enter must never
press Eject, and an Enter that does nothing says why. Real mouse clicks on the real window."""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from test_qt_smoke import _wait, qapp  # noqa: E402, F401
from test_tray_keys import tray  # noqa: E402, F401 - the fixture

STATUS_BUTTONS = (
    "ejectButton",
    "loadNextButton",
    "loadAndScanButton",
    "confirmHolderLatched",
    "confirmScannerButton",
    "loadHelpLink",
    "statusMore",
    "freeHeldRaw",
    "confirmEmptyFrames",
)


def _item(root, name):
    item = root.findChild(QQuickItem, name)
    assert item is not None, name
    return item


def _click(root, name):
    """A real left click in the middle of the button, as the owner's mouse does it."""
    item = _item(root, name)
    centre = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)
    QTest.qWait(50)


def _scans(bridge):
    return bridge.trays.rowCount()


def _banner(bridge):
    return bridge.property("bannerMessage") or ""


def test_click_eject_click_load_then_enter_scans_once_and_never_ejects(tray):  # noqa: F811
    bridge, root, calls, _warnings = tray
    _wait(bridge, lambda: bridge.canEject)
    _click(root, "ejectButton")
    _wait(bridge, lambda: calls == ["eject"] and bridge.canLoadNext)
    _click(root, "loadNextButton")
    _wait(bridge, lambda: calls == ["eject", "load"] and bridge.canScan)
    QTest.keyClick(root, Qt.Key.Key_Return)
    _wait(bridge, lambda: _scans(bridge) == 1 and not bridge.scanPending, label="one scan")
    QTest.qWait(300)
    assert _scans(bridge) == 1 and calls == ["eject", "load"]


def test_click_eject_load_by_key_then_enter_scans_once_and_never_ejects(tray):  # noqa: F811
    """The session's case: a clicked Eject stays enabled and kept the focus, so after L the
    Enter was swallowed (and a style that presses a focused button on Enter would eject)."""
    bridge, root, calls, _warnings = tray
    _wait(bridge, lambda: bridge.canEject)
    _click(root, "ejectButton")
    _wait(bridge, lambda: calls == ["eject"] and bridge.canLoadNext)
    QTest.keyClick(root, Qt.Key.Key_L)
    _wait(bridge, lambda: calls == ["eject", "load"] and bridge.canScan)
    QTest.keyClick(root, Qt.Key.Key_Return)
    _wait(bridge, lambda: _scans(bridge) == 1 and not bridge.scanPending, label="one scan")
    QTest.qWait(300)
    assert _scans(bridge) == 1 and calls == ["eject", "load"]


@pytest.mark.parametrize("name", ["ejectButton", "loadNextButton"])
def test_a_click_leaves_the_keyboard_focus_where_it_was(tray, name):  # noqa: F811
    bridge, root, calls, _warnings = tray
    if name == "loadNextButton":
        _click(root, "ejectButton")
        _wait(bridge, lambda: bridge.canLoadNext)
    before = root.activeFocusItem()
    _click(root, name)
    _wait(bridge, lambda: len(calls) >= 1)
    assert root.activeFocusItem() is not _item(root, name)
    assert root.activeFocusItem() is before


def test_no_status_button_takes_the_focus_from_a_click(tray):  # noqa: F811
    _bridge, root, _calls, _warnings = tray
    for name in STATUS_BUTTONS:
        policy = _item(root, name).property("focusPolicy")
        assert policy == Qt.FocusPolicy.TabFocus, name


def test_enter_on_eject_reached_by_tab_never_ejects_and_says_why(tray):  # noqa: F811
    bridge, root, calls, _warnings = tray
    _wait(bridge, lambda: bridge.canEject)
    eject = _item(root, "ejectButton")
    eject.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.qWait(30)
    QTest.keyClick(root, Qt.Key.Key_Return)
    _wait(bridge, lambda: "Enter does not press" in _banner(bridge), label="the reason")
    assert "Eject" in _banner(bridge)
    assert calls == [] and _scans(bridge) == 0
    assert root.activeFocusItem() is not eject  # the focus went back: the next Enter scans
    QTest.keyClick(root, Qt.Key.Key_Return)  # a quick second press is still ignored
    QTest.qWait(100)
    assert _scans(bridge) == 0 and not bridge.scanPending
    QTest.qWait(QGuiApplication.styleHints().mouseDoubleClickInterval() + 100)
    QTest.keyClick(root, Qt.Key.Key_Return)  # a deliberate one scans
    _wait(bridge, lambda: _scans(bridge) == 1 and not bridge.scanPending, label="one scan")
    assert calls == []


def test_an_enter_with_nothing_to_do_says_why(tray):  # noqa: F811
    bridge, root, calls, _warnings = tray
    _wait(bridge, lambda: bridge.canEject)
    _click(root, "ejectButton")
    _wait(bridge, lambda: calls == ["eject"] and bridge.canLoadNext and not bridge.canScan)
    QTest.keyClick(root, Qt.Key.Key_Return)
    _wait(bridge, lambda: _banner(bridge) != "", label="a reason for the dead Enter")
    assert calls == ["eject"] and _scans(bridge) == 0
