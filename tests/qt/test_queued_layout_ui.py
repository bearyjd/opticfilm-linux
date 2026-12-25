"""Finish box / Next section queued during a scan: the line that shows it and its Cancel control."""
# ruff: noqa: F811

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

from PySide6.QtCore import QMetaObject, QObject  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from test_qt_smoke import _wait, qapp  # noqa: E402, F401
from test_tray_keys import _dialog, _force, _press, _record, tray  # noqa: E402, F401


def _item(root, name):
    item = root.findChild(QObject, name)
    assert item is not None, name
    return item


def test_the_queued_change_is_shown_with_a_cancel_control(tray, monkeypatch):
    bridge, root, _calls, _warnings = tray
    cancelled = []
    monkeypatch.setattr(bridge._controller, "cancel_queued_layout", lambda: cancelled.append(1))
    row = _item(root, "queuedLayoutRow")
    _force(bridge, queued_layout="")
    assert not row.property("visible")
    _force(bridge, queued_layout="Box 3")
    assert row.property("visible")
    assert _item(root, "queuedLayoutText").property("text") == "Next holder → Box 3"
    _force(bridge, queued_layout="Section c")
    assert _item(root, "queuedLayoutText").property("text") == "Next holder → Section c"
    QMetaObject.invokeMethod(_item(root, "cancelQueuedLayout"), "click")
    _wait(bridge, lambda: cancelled == [1], label="cancel reached the controller")


def test_finish_box_and_next_section_stay_enabled_while_they_would_be_queued(tray, monkeypatch):
    bridge, root, _calls, _warnings = tray
    log = _record(bridge, monkeypatch)
    _force(bridge, can_finish_box=False, can_queue_section=True, readonly=False)
    finish, following = _item(root, "finishBoxButton"), _item(root, "nextSectionButton")
    assert finish.property("enabled") and following.property("enabled")
    QMetaObject.invokeMethod(following, "click")
    _wait(bridge, lambda: log == ["finishFalse"], label="next section queued")
    _force(bridge, can_finish_box=False, can_queue_section=False)
    assert not finish.property("enabled") and not following.property("enabled")


def test_the_f_key_and_its_confirmation_queue_finish_box_during_a_scan(tray, monkeypatch):
    bridge, root, _calls, _warnings = tray
    log = _record(bridge, monkeypatch)
    _force(bridge, can_finish_box=False, can_queue_section=True, readonly=False, scan_pending=True)
    _press(root, "finish")
    dialog = _dialog(root, "finishBoxDialog")
    _wait(bridge, lambda: dialog.property("opened"), label="finish dialog")
    assert log == []  # the confirmation keeps its wording and still comes first
    QMetaObject.invokeMethod(dialog.findChild(QQuickItem, "confirmAccept"), "click")
    _wait(bridge, lambda: log == ["finishTrue"], label="confirmed finish")


def test_a_real_queue_shows_and_cancels_in_the_window(tray):
    bridge, root, _calls, _warnings = tray
    controller = bridge._controller
    controller._set(_scans_queued=1)  # a scan is waiting: the change can only be queued
    try:
        bridge.finishBox(True)
        _wait(bridge, lambda: bridge.queuedLayout == "Box 2", label="queued box shown")
        assert _item(root, "queuedLayoutRow").property("visible")
        QMetaObject.invokeMethod(_item(root, "cancelQueuedLayout"), "click")
        _wait(bridge, lambda: bridge.queuedLayout == "", label="queue cancelled")
        QTest.qWait(30)
        assert not _item(root, "queuedLayoutRow").property("visible")
        assert bridge.box == 1
    finally:
        controller._set(_scans_queued=0)
