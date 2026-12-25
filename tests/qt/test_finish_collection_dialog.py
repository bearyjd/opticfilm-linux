"""Finish collection in the window: offered only for a work-area batch, removes only on the go.

Nothing touches hardware: the scanner is ``switch_rig``'s fake. Every name here is invented.
Set OPTICFILM_SCREENSHOT_DIR to keep the dialog's screenshots.
"""

import dataclasses
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QMetaObject, QObject
from PySide6.QtTest import QTest
from switch_rig import Rig

from opticfilm_linux.batch.store import BatchStore
from test_work_area_finish import ready_collection

qapp = smoke.qapp


@pytest.fixture
def rig(qapp, sweep600_dir, tmp_path, monkeypatch):
    with ready_collection(tmp_path, monkeypatch):
        pass
    made = Rig(sweep600_dir, smoke.manual_export_prefs())
    made.bridge.openBatch(str(tmp_path / "work" / "trip"), False)
    made.wait(lambda: made.bridge.hasBatch)
    yield made
    made.close()


def _find(rig, name):
    found = []
    rig.wait(lambda: bool(found.append(rig.root.findChild(QObject, name)) or found[-1]))
    return found[-1]


def _sweeps(tmp_path):
    return sorted((tmp_path / "work" / "trip").rglob("sweep-*"))


def _open_dialog(rig):
    action = _find(rig, "finishCollectionAction")
    assert action.property("visible") is True
    QMetaObject.invokeMethod(action, "trigger")
    rig.wait(lambda: rig.bridge.hasFinish)


def test_the_action_is_offered_for_a_work_area_batch(rig):
    assert rig.bridge.workArea and not rig.bridge.collectionFinished


def test_finishing_asks_then_removes_the_working_scans(rig, tmp_path):
    out = os.environ.get("OPTICFILM_SCREENSHOT_DIR")
    assert _sweeps(tmp_path)
    _open_dialog(rig)
    rig.wait(lambda: rig.bridge.finishReady)
    assert _sweeps(tmp_path), "opening the dialog removes nothing"
    text = _find(rig, "finishCollectionText").property("text")
    assert "can only be changed by scanning it again" in text
    assert "Rejected, so nothing of them is kept (tray 1: slide 2)" in text
    assert _find(rig, "freeSpaceAction").property("visible") is False
    confirm = _find(rig, "finishCollectionConfirm")
    assert confirm.property("text") == "Finish and remove working scans"
    rig.wait(lambda: confirm.property("enabled") is True)  # after the short read pause
    QTest.qWait(200)
    ready = rig.root.grabWindow()
    QMetaObject.invokeMethod(confirm, "click")
    rig.wait(lambda: rig.bridge.finishDone)
    assert _sweeps(tmp_path) == []
    assert "Collection finished" in _find(rig, "finishCollectionText").property("text")
    rig.wait(lambda: rig.bridge.collectionFinished)
    assert not rig.bridge.canScan
    QTest.qWait(200)
    done = rig.root.grabWindow()
    if out:
        ready.save(str(Path(out) / "finish-collection-ready.png"))
        done.save(str(Path(out) / "finish-collection-done.png"))


def test_a_problem_shows_the_reason_and_no_remove_button(rig, tmp_path):
    store = rig.controller._session.store
    store.update(
        lambda m: dataclasses.replace(
            m,
            trays=tuple(
                dataclasses.replace(
                    t,
                    slides=tuple(dataclasses.replace(s, owner_decided=False) for s in t.slides),
                )
                for t in m.trays
            ),
        )
    )
    _open_dialog(rig)
    rig.wait(lambda: "Nothing was removed" in rig.bridge.finishText)
    assert "has not been looked at yet" in rig.bridge.finishText
    assert _find(rig, "finishCollectionConfirm").property("visible") is False
    assert _find(rig, "finishCollectionClose").property("text") == "Close"
    assert _sweeps(tmp_path)


def test_an_ordinary_batch_is_not_offered_finishing(qapp, sweep600_dir, tmp_path):
    with BatchStore.create(tmp_path / "b", name="b"):
        pass
    plain = Rig(sweep600_dir, smoke.manual_export_prefs())
    try:
        plain.bridge.openBatch(str(tmp_path / "b"), False)
        plain.wait(lambda: plain.bridge.hasBatch)
        assert _find(plain, "finishCollectionAction").property("visible") is False
    finally:
        plain.close()


# --- review of #183 ---


def test_reopening_after_cancel_never_shows_the_old_ready_check(rig, tmp_path):
    """Open, Cancel while checking, reject a slide, open again: no old text or button."""
    _open_dialog(rig)
    dialog = _find(rig, "finishCollectionClose")
    QMetaObject.invokeMethod(dialog, "click")  # Cancel
    rig.wait(lambda: not rig.bridge.hasFinish)
    store = rig.controller._session.store
    tray = store.snapshot().trays[0]
    slides = tuple(
        dataclasses.replace(s, status=s.status.PENDING, owner_decided=True) for s in tray.slides
    )
    store.update_tray(1, slides=slides)  # every slide rejected now
    action = _find(rig, "finishCollectionAction")
    QMetaObject.invokeMethod(action, "trigger")
    rig.wait(lambda: rig.bridge.hasFinish)
    assert rig.bridge.finishChecking or "tray 1: slide 1, 2" in rig.bridge.finishText
    assert not (rig.bridge.finishChecking and rig.bridge.finishReady)
    rig.wait(lambda: rig.bridge.finishReady)
    assert "tray 1: slide 1, 2" in _find(rig, "finishCollectionText").property("text")
    assert _sweeps(tmp_path)


def test_slides_nobody_looked_at_are_named_and_never_called_decided(rig):
    store = rig.controller._session.store
    tray = store.snapshot().trays[0]
    slides = tuple(
        dataclasses.replace(s, owner_decided=False) if s.position == 1 else s for s in tray.slides
    )
    store.update_tray(1, slides=slides)
    _open_dialog(rig)
    rig.wait(lambda: rig.bridge.finishReady)
    label = _find(rig, "finishCollectionText")
    text = label.property("text")
    # owner, 2026-12-25: warn but allow, by holder and slide, above the delete button
    assert "nobody has looked at 1 of the slides the app accepted (tray 1: slide 1)" in text
    assert "Every slide is decided" not in text
    confirm = _find(rig, "finishCollectionConfirm")
    rig.wait(lambda: confirm.property("enabled") is True)
    assert confirm.property("visible") is True
    assert (
        label.mapToScene(label.boundingRect().bottomLeft()).y()
        <= confirm.mapToScene(confirm.boundingRect().topLeft()).y()
    )
    QMetaObject.invokeMethod(confirm, "click")
    rig.wait(lambda: rig.bridge.finishDone)


def test_a_new_text_keeps_the_finish_button_off_for_a_moment(rig):
    """Review of 4c72d87: the second click of a double click never approves a text nobody read."""
    _open_dialog(rig)
    rig.wait(lambda: rig.bridge.finishReady)
    confirm = _find(rig, "finishCollectionConfirm")
    pause = _find(rig, "finishReadPause")
    assert confirm.property("enabled") is False and pause.property("running") is True
    assert pause.property("interval") > 800  # longer than the controller's own pause
    rig.wait(lambda: confirm.property("enabled") is True)
    store = rig.controller._session.store
    tray = store.snapshot().trays[0]
    store.update_tray(
        1, slides=tuple(dataclasses.replace(s, owner_decided=False) for s in tray.slides)
    )
    QMetaObject.invokeMethod(_find(rig, "finishCollectionAction"), "trigger")  # check again
    rig.wait(lambda: rig.bridge.hasFinish and not rig.bridge.finishChecking)
    store.update_tray(1, slides=tray.slides)
    QMetaObject.invokeMethod(_find(rig, "finishCollectionAction"), "trigger")
    rig.wait(lambda: rig.bridge.finishReady)
    assert confirm.property("enabled") is False  # a new text: off again for a moment
