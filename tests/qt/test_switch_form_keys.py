"""Enter on the Switch collection form's button, and a failed create followed by Cancel or retry."""

import shutil

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from switch_rig import Form, Rig, saved, stored

from opticfilm_linux.batch.model import BatchDefaults
from opticfilm_linux.scanner.base import ScannerStatus

qapp = smoke.qapp
ENTERS = [
    (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
    (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
]


@pytest.fixture
def make(qapp, sweep600_dir):
    rigs = []

    def build(status=ScannerStatus.READY):
        rigs.append(Rig(sweep600_dir, smoke.manual_export_prefs()))
        rigs[-1].status = status
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


def old_batch(tmp_path):
    defaults = BatchDefaults(dpi=600, mode="negative", grain_strength=0.7)
    return stored(tmp_path / "A", "x", defaults=defaults, collection="Fam", box=2)


def open_form(rig, tmp_path) -> Form:
    rig.bridge.openBatch(str(old_batch(tmp_path)), False)
    rig.wait(lambda: rig.bridge.hasBatch)
    form = rig.switch()
    form.set("newBatchCollection", "Maine")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    return form


def press_enter(rig, form, key, modifiers) -> None:
    form.find("createBatch").forceActiveFocus()
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(rig.root, QKeyEvent(kind, key, modifiers, "\r"))
    QTest.qWait(30)


def fail_a_create(rig, form, tmp_path) -> None:
    stored(tmp_path / "Maine")  # appears after the form checked the name
    form.click_create()
    rig.wait(lambda: rig.bridge.hasBanner and not rig.bridge.creating)
    rig.settle()
    assert not rig.bridge.hasBatch and rig.scans == 0


@pytest.mark.parametrize(("key", "modifiers"), ENTERS)
def test_enter_on_a_button_that_says_scan_neither_creates_nor_scans(make, tmp_path, key, modifiers):
    rig = make()
    form = open_form(rig, tmp_path)
    assert form.get("createBatch") == "Scan"
    press_enter(rig, form, key, modifiers)
    rig.settle()
    assert not rig.bridge.hasBatch and not (tmp_path / "Maine").exists() and rig.scans == 0
    form.click_create()  # a click still creates and scans
    rig.wait(lambda: rig.scans == 1)


@pytest.mark.parametrize(("key", "modifiers"), ENTERS)
def test_enter_on_a_button_that_only_creates_still_creates(make, tmp_path, key, modifiers):
    rig = make(ScannerStatus.NOT_READY)
    form = open_form(rig, tmp_path)
    assert form.get("createBatch") == "Create batch"
    press_enter(rig, form, key, modifiers)
    rig.wait(lambda: rig.bridge.hasBatch)
    rig.settle()
    assert (tmp_path / "Maine").is_dir() and rig.scans == 0


def test_cancel_after_a_failed_create_returns_to_the_open_batch(make, tmp_path):
    rig = make(ScannerStatus.NOT_READY)
    form = open_form(rig, tmp_path)
    fail_a_create(rig, form, tmp_path)
    rig.bridge.cancelSwitchCollection()
    rig.wait(lambda: rig.bridge.hasBatch)
    assert rig.bridge._state.batch_dir == tmp_path / "A"


def test_defaults_and_back_button_survive_a_retry_after_a_failed_create(make, tmp_path):
    rig = make(ScannerStatus.NOT_READY)
    form = open_form(rig, tmp_path)
    fail_a_create(rig, form, tmp_path)
    assert form.get("switchCollectionCancel", "visible") is True
    assert rig.bridge.switchCarry != {}
    shutil.rmtree(tmp_path / "Maine")
    form.set("newBatchName", "Maine again")
    form.click_create()
    rig.wait(lambda: rig.bridge.hasBatch)
    kept = saved(tmp_path / "Maine again")["defaults"]
    assert (kept["mode"], kept["grain_strength"]) == ("negative", 0.7)
