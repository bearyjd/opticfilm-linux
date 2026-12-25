"""Switch collection: the form it opens, what it keeps and clears, and Cancel."""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from switch_rig import Rig, saved, stored, url

from opticfilm_linux.app.prefs import (
    last_writable,
    recent_batches,
    remember_export,
    remember_layout,
)
from opticfilm_linux.batch.model import BatchDefaults, SlotOrientation
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.scanner.base import ScannerStatus

qapp = smoke.qapp


@pytest.fixture
def make(qapp, sweep600_dir, tmp_path):
    rigs = []

    def build(**settings):
        prefs = smoke.manual_export_prefs()  # deliberately unlike the batch below
        remember_export(prefs, url(tmp_path / "PrefExport"), "tiff16", "3600")
        remember_layout(prefs, "Other", "Alb", "f", 50, 9)
        rigs.append(Rig(sweep600_dir, prefs, **settings))
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


def batch_a(tmp_path, **defaults):
    export = tmp_path / "E"
    export.mkdir(exist_ok=True)
    fields = (
        dict(
            dpi=600,
            rotation=90,
            slots=(SlotOrientation(2, 90, True), SlotOrientation(5, 180, False)),
            export_dir=str(export),
            export_format="png8",
            keep_raw=True,
            infrared=False,
            mode="negative",
            grain_strength=0.7,
        )
        | defaults
    )
    return stored(
        tmp_path / "A",
        "Maine",
        defaults=BatchDefaults(**fields),
        collection="Fam",
        box=4,
        section="c",
        section_size=90,
    )


def open_unready(rig, directory):
    rig.status = ScannerStatus.NOT_READY
    rig.bridge.openBatch(str(directory), False)
    rig.wait(lambda: rig.bridge.hasBatch)


def test_the_header_button_and_the_fresh_form(make, tmp_path):
    rig = make()
    rig.open_ready(batch_a(tmp_path))
    rig.wait(lambda: smoke._prop(rig.root, "switchCollectionButton", "visible") is True)
    form = rig.switch()
    for name in ("Collection", "Album", "Name", "Description", "Know"):
        assert form.get("newBatch" + name) == "", name
    assert form.page.property("dateText") == ""
    assert (form.get("newBatchBox", "value"), form.get("newBatchSection")) == (1, "a")
    assert form.get("newBatchCollection", "activeFocus") is True
    assert form.get("newBatchSectionSize", "value") == 90
    assert (
        form.get("newBatchDpi", "currentValue"),
        form.get("newBatchRotation", "currentText"),
    ) == (600, "90")
    assert form.get("newBatchMirror", "checked") is False
    assert form.get("slotOrientationsToggle", "checked") is True
    assert form.get("slotRotation2", "currentText") == "90"
    assert form.get("slotMirror2", "checked") is True
    assert form.get("newBatchExportFormat", "currentValue") == "png8"
    assert form.get("newBatchKeepRaw", "checked") is True
    assert form.page.property("exportFolder").toString() == url(tmp_path / "E")
    assert form.page.property("parentFolder").toString() == url(tmp_path)
    assert form.get("createBatch") == "Scan"


def test_the_name_follows_the_collection_until_the_owner_types_one(make, tmp_path):
    rig = make()
    rig.open_ready(batch_a(tmp_path))
    form = rig.switch()
    for text in ("Maine", "Maine 2"):
        form.set("newBatchCollection", text)
        rig.wait(lambda text=text: form.get("newBatchName") == text)
    form.set("newBatchName", "Mine")
    form.set("newBatchCollection", "Maine 3")
    rig.settle(0.3)
    assert form.get("newBatchName") == "Mine"


def create(rig, form, name="New"):
    form.set("newBatchCollection", name)
    form.click_create()
    rig.wait(lambda: rig.bridge.hasBatch)


def test_a_create_keeps_everything_the_form_cannot_show(make, tmp_path):
    rig = make()
    a = batch_a(
        tmp_path, dpi=1800, slots=(SlotOrientation(3, 90, False), SlotOrientation(5, 180, False))
    )
    open_unready(rig, a)
    form = rig.switch()
    assert form.get("newBatchDpi", "currentValue") == 1800  # added to the choices
    assert form.get("createBatch") == "Create batch"
    create(rig, form)
    kept = saved(tmp_path / "New")["defaults"]
    assert (kept["dpi"], kept["infrared"], kept["mode"], kept["grain_strength"]) == (
        1800,
        False,
        "negative",
        0.7,
    )
    assert [(s["position"], s["rotation"]) for s in kept["slots"]] == [(3, 90), (5, 180)]
    assert (kept["rotation"], kept["export_format"], kept["keep_raw"]) == (90, "png8", True)
    assert kept["export_dir"] == str(tmp_path / "E")


def test_editing_a_slot_row_keeps_the_slots_above_four(make, tmp_path):
    rig = make()
    open_unready(rig, batch_a(tmp_path))
    form = rig.switch()
    form.set("slotRotation2", 2, "currentIndex")  # 180
    create(rig, form)
    slots = saved(tmp_path / "New")["defaults"]["slots"]
    assert [(s["position"], s["rotation"], s["mirror"]) for s in slots] == [
        (2, 180, True),
        (5, 180, False),
    ]


def test_the_old_batch_stays_and_the_new_one_is_last_writable(make, tmp_path):
    rig = make()
    a = batch_a(tmp_path)
    rig.open_ready(a)
    create_form = rig.switch()
    create(rig, create_form)
    new = tmp_path / "New"
    rig.wait(lambda: last_writable(rig.prefs) == new)
    assert {r.path for r in recent_batches(rig.prefs)} == {a, new}
    assert (a / "batch.json").exists() or any(a.iterdir())


def test_switch_and_cancel_send_no_holder_commands(make, tmp_path):
    rig = make()
    rig.open_ready(batch_a(tmp_path))
    form = rig.switch()
    form.find("switchCollectionCancel")
    assert QMetaInvoke(form, "switchCollectionCancel")
    rig.wait(lambda: rig.bridge.hasBatch)
    form = rig.switch()
    create(rig, form)  # a click that says Scan, with the scanner ready, scans: nothing else moves
    rig.wait(lambda: rig.scans == 1)
    rig.settle(0.3)
    assert rig.calls == []


def QMetaInvoke(form, name):
    from PySide6.QtCore import QMetaObject

    return QMetaObject.invokeMethod(form.find(name), "click")


@pytest.mark.parametrize("lock_released", [False, True])
def test_cancel_from_a_read_only_batch_stays_read_only(make, tmp_path, lock_released):
    rig = make()
    a = batch_a(tmp_path)
    writer = BatchStore.open(a)
    try:
        rig.bridge.openBatch(str(a), True)
        rig.wait(lambda: rig.bridge.hasBatch and rig.bridge.readonly)
        form = rig.switch()
        assert form.get("createBatch") == "Create batch"
        if lock_released:
            writer.close()
        assert QMetaInvoke(form, "switchCollectionCancel")
        rig.wait(lambda: rig.bridge.hasBatch)
        assert rig.bridge.readonly and rig.bridge._state.batch_dir == a
    finally:
        writer.close()


def test_a_plain_close_after_cancel_shows_a_clean_form(make, tmp_path):
    rig = make()
    rig.open_ready(batch_a(tmp_path))
    form = rig.switch()
    assert QMetaInvoke(form, "switchCollectionCancel")
    rig.wait(lambda: rig.bridge.canScan)
    rig.bridge.closeBatch()
    rig.wait(lambda: not rig.bridge.hasBatch)
    rig.settle(0.2)
    assert rig.bridge.switchCarry == {}
    plain = rig.switch_page()
    assert plain.get("createBatch") == "Create batch"
    rig.settle(0.3)
    # a plain new batch never inherits the closed batch's collection (owner's session, 2026-12-25)
    assert plain.get("newBatchCollection") == ""


def test_a_refused_switch_leaves_the_batch_open_and_close_shows_a_clean_form(make, tmp_path):
    rig = make()
    a = batch_a(tmp_path)
    rig.open_ready(a)
    rig.controller._set(_holder_busy=True)  # the state still says not busy
    rig.bridge.switchCollection()
    rig.wait(lambda: rig.bridge.hasBanner)
    assert rig.bridge.hasBatch and rig.bridge._state.batch_dir == a
    rig.controller._set(_holder_busy=False)
    rig.bridge.closeBatch()
    rig.wait(lambda: not rig.bridge.hasBatch)
    plain = rig.switch_page()
    assert plain.get("createBatch") == "Create batch"
    rig.settle(0.3)
    # a plain new batch never inherits the closed batch's collection (owner's session, 2026-12-25)
    assert plain.get("newBatchCollection") == ""
