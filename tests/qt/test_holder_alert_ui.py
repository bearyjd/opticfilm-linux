"""The scanner calls the owner: the switch in Workflow settings, and one call per finished scan.

A recorder stands in for the desktop notifier: nothing reaches a real session bus.

Run with: QT_QPA_PLATFORM=offscreen pytest -m qt tests/qt/test_holder_alert_ui.py
"""

import os
import time

import pytest

pytestmark = pytest.mark.qt
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from opticfilm_linux.app import prefs as preferences  # noqa: E402
from opticfilm_linux.app.controller import Controller  # noqa: E402
from opticfilm_linux.app.holder_alert import DONE  # noqa: E402
from opticfilm_linux.app.prefs import MemoryPrefs  # noqa: E402
from opticfilm_linux.app.qt.app import create_engine  # noqa: E402
from opticfilm_linux.app.qt.bridge import Bridge  # noqa: E402
from opticfilm_linux.app.qt.images import PreviewProvider  # noqa: E402
from opticfilm_linux.app.workflow_settings import startup_switches  # noqa: E402
from opticfilm_linux.scanner.fake import FakeScanner  # noqa: E402


class Recorder:
    def __init__(self) -> None:
        self.sent = []
        self.closed = False

    def send(self, alert) -> None:
        self.sent.append(alert)

    def close(self) -> None:
        self.closed = True


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(["holder-alert"])


@pytest.fixture
def window(qapp, sweep600_dir, tmp_path, monkeypatch):
    for name in ("OPTICFILM_AUTO_EJECT", "OPTICFILM_SKIP_EMPTY", "OPTICFILM_SKIP_GAPS"):
        monkeypatch.delenv(name, raising=False)
    made = []

    def build(prefs=None):
        prefs = prefs or MemoryPrefs()
        notifier = Recorder()
        controller = Controller(lambda _dpi: FakeScanner(sweep600_dir), **startup_switches(prefs))
        bridge = Bridge(controller, prefs, demo_dpi=600, notifier=notifier)
        provider = PreviewProvider(lambda n, p, k: controller.preview_path(n, p, k))
        engine, warnings = create_engine(bridge, provider)
        assert engine.rootObjects(), warnings
        made.append((bridge, engine))
        bridge.newBatch(QUrl.fromLocalFile(str(tmp_path)).toString(), "B", "", "", 600)
        _wait_for(lambda: bridge.poll() or bridge.hasBatch)
        return bridge, engine.rootObjects()[0], prefs, notifier

    yield build
    for bridge, engine in made:
        bridge.shutdown()
        engine.deleteLater()


def _find(root, name):
    item = root.findChild(QObject, name)
    assert item is not None, name
    return item


def _wait_for(condition, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def _toggle(root, name):
    dialog = _find(root, "workflowSettingsDialog")
    QMetaObject.invokeMethod(dialog, "open", Qt.ConnectionType.DirectConnection)
    _wait_for(lambda: dialog.property("visible") is True)
    QCoreApplication.processEvents()
    item = _find(root, name)
    _reveal(item)
    center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    point = QPoint(int(center.x()), int(center.y()))
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QCoreApplication.processEvents()


def _reveal(item):
    """Scroll the dialog until ``item`` is in view, as the owner would (it is the last one)."""
    parent = item.parentItem()
    while parent is not None and parent.metaObject().indexOfProperty("contentY") < 0:
        parent = parent.parentItem()
    if parent is not None:
        bottom = parent.property("contentHeight") - parent.property("height")
        parent.setProperty("contentY", max(bottom, 0))
        QCoreApplication.processEvents()


def _scan_and_settle(bridge):
    _wait_for(lambda: bridge.poll() or bridge.canScan)
    bridge.scan()
    _wait_for(lambda: bridge.poll() or bridge._state.scan_end is not None)
    for _ in range(10):  # a few more ticks: a second call would show up here
        bridge.poll()
        QCoreApplication.processEvents()


def test_the_switch_is_shown_and_on_by_default(window):
    bridge, root, _prefs, _notifier = window()
    assert bridge.holderAlertsEnabled is True
    switch = _find(root, "holderAlertsSwitch")
    assert switch.property("checked") is True and switch.property("enabled") is True
    labels = [c.property("text") or "" for c in _find(root, "holderAlertsSetting").children()]
    assert any("sound" in t.lower() and "notification" in t.lower() for t in labels)


def test_toggling_the_switch_is_saved(window):
    bridge, root, prefs, _notifier = window()
    _toggle(root, "holderAlertsSwitch")
    assert bridge.holderAlertsEnabled is False
    assert preferences.read_switch(prefs, preferences.HOLDER_ALERTS_KEY) is False
    _toggle(root, "holderAlertsSwitch")
    assert preferences.read_switch(prefs, preferences.HOLDER_ALERTS_KEY) is True


def test_a_finished_scan_calls_once(window):
    bridge, _root, _prefs, notifier = window()
    assert notifier.sent == []  # opening the batch said nothing
    _scan_and_settle(bridge)
    assert [a.kind for a in notifier.sent] == [DONE]
    assert "Holder 1" in notifier.sent[0].body


def test_switched_off_nothing_is_sent(window):
    prefs = MemoryPrefs()
    preferences.remember_switch(prefs, preferences.HOLDER_ALERTS_KEY, False)
    bridge, _root, _prefs, notifier = window(prefs)
    _scan_and_settle(bridge)
    assert notifier.sent == []


def test_shutdown_closes_the_notifier(window):
    bridge, _root, _prefs, notifier = window()
    bridge.shutdown()
    assert notifier.closed is True
