"""A second Enter right after a page is replaced must not reach the new page's Scan."""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtTest import QTest
from switch_rig import Rig, stored

from opticfilm_linux.scanner.base import ScannerStatus

qapp = smoke.qapp


def enter(rig) -> None:
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        key = QKeyEvent(kind, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r")
        QCoreApplication.sendEvent(rig.root, key)


def quiet_interval_passes() -> None:
    QTest.qWait(QGuiApplication.styleHints().mouseDoubleClickInterval() + 150)


def second_enter_then_later_enter(rig) -> None:
    """Enter the moment the new page can scan: no scan; one after the quiet interval: a scan."""
    rig.wait(lambda: rig.bridge.hasBatch and rig.bridge.canScan)
    enter(rig)
    rig.drain_commands()
    rig.settle(0.2)
    assert rig.scans == 0
    quiet_interval_passes()
    enter(rig)
    rig.wait(lambda: rig.scans == 1)


@pytest.fixture
def make(qapp, sweep600_dir):
    rigs = []

    def build(prefs=None):
        rigs.append(Rig(sweep600_dir, prefs or smoke.manual_export_prefs()))
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


def open_form(rig, tmp_path):
    rig.bridge.openBatch(str(stored(tmp_path / "A", "x", collection="Fam", box=2)), False)
    rig.wait(lambda: rig.bridge.hasBatch)
    form = rig.switch()
    form.set("newBatchCollection", "Maine")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    return form


def test_second_enter_after_create_by_enter_does_not_scan(make, tmp_path):
    rig = make()
    rig.status = ScannerStatus.NOT_READY
    form = open_form(rig, tmp_path)
    rig.status = ScannerStatus.READY
    form.find("createBatch").forceActiveFocus()
    enter(rig)
    second_enter_then_later_enter(rig)


def test_second_enter_after_the_back_button_does_not_scan(make, tmp_path):
    rig = make()
    form = open_form(rig, tmp_path)
    form.find("switchCollectionCancel").forceActiveFocus()
    enter(rig)
    second_enter_then_later_enter(rig)


def test_second_enter_right_after_a_batch_opens_does_not_scan(make, tmp_path):
    rig = make()
    rig.bridge.openBatch(str(stored(tmp_path / "B", "x")), False)
    second_enter_then_later_enter(rig)
