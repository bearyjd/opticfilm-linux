"""Switch collection in demo mode and after a read-only batch."""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from switch_rig import Rig, stored

from opticfilm_linux.batch.model import BatchDefaults
from opticfilm_linux.batch.store import BatchStore

qapp = smoke.qapp


@pytest.fixture
def make(qapp, sweep600_dir):
    rigs = []

    def build(**kwargs):
        rigs.append(Rig(sweep600_dir, smoke.manual_export_prefs(), **kwargs))
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


def batch_a(tmp_path, dpi=2400):
    return stored(tmp_path / "A", "x", defaults=BatchDefaults(dpi=dpi), collection="Fam", box=2)


def test_demo_mode_leaves_the_folder_empty_and_uses_the_demo_resolution(make, tmp_path):
    rig = make(demo_dpi=600)
    rig.bridge.openBatch(str(batch_a(tmp_path)), False)
    rig.wait(lambda: rig.bridge.hasBatch)
    form = rig.switch()
    assert rig.bridge.switchCarry["dpi"] == 2400 and rig.bridge.switchCarry["parent"] != ""
    assert form.get("startPage", "parentFolder").toString() == ""
    assert form.get("newBatchDpi", "currentValue") == 600
    assert form.get("createBatch", "enabled") is False  # no folder chosen: nothing lands anywhere


def test_a_read_only_carry_gives_no_scanner_reason(make, tmp_path):
    rig = make()
    a = batch_a(tmp_path, 600)
    writer = BatchStore.open(a)  # the lock holder that makes the open read-only
    try:
        rig.bridge.openBatch(str(a), True)
        rig.wait(lambda: rig.bridge.hasBatch and rig.bridge.readonly)
        form = rig.switch()
        assert form.get("createBatch") == "Create batch"
        assert form.get("switchNotReady", "visible") is True
        assert "scanner" not in form.get("switchNotReady").lower()
    finally:
        writer.close()
