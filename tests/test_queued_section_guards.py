"""The guards that keep a queued section change safe, and how it is kept in the batch file.

A change queued during work closes the section while earlier holders are still being repaired
(``advance_section(..., for_next_holder=True)``). That is safe only because a tray still
scanning, a re-scan not yet back, and a re-scan saved but never processed still refuse it.
"""
# ruff: noqa: F811 - sweeps is a fixture imported from another test module

import dataclasses
import json

import pytest

from opticfilm_linux.batch import runner as runner_module
from opticfilm_linux.batch.export import free_space
from opticfilm_linux.batch.layout import (
    advance_section,
    section_change_refusal,
    store_queued_change,
)
from opticfilm_linux.batch.manifest import from_json, to_json
from opticfilm_linux.batch.model import BatchManifest, TrayStage
from opticfilm_linux.batch.store import BatchError
from test_rescan_keeps_the_old_scan import (  # noqa: F401
    _exported,
    _full_disk,
    _scan,
    _tray,
    sweeps,
)


def _with_tray(store, **changes):
    tray = dataclasses.replace(_tray(store), **changes)
    store.update(lambda m: dataclasses.replace(m, trays=(tray,)))


def _place(store):
    return store.snapshot().box, store.snapshot().section


@pytest.mark.parametrize("stage", [TrayStage.SCANNED, TrayStage.ENHANCING])
def test_a_holder_being_repaired_does_not_hold_up_the_queued_change(tmp_path, sweeps, stage):
    store = _exported(tmp_path, sweeps)
    _with_tray(store, stage=stage)
    assert section_change_refusal(store, store.snapshot(), True) is None
    advance_section(store, next_box=True, for_next_holder=True)
    assert _place(store) == (2, "a")
    store.close()


def test_a_tray_still_scanning_refuses_the_queued_change(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    _with_tray(store, stage=TrayStage.SCANNING)
    with pytest.raises(BatchError, match="Wait for scanning"):
        advance_section(store, next_box=True, for_next_holder=True)
    assert _place(store) == (1, "a")
    assert "Wait for scanning" in section_change_refusal(store, store.snapshot(), True)
    store.close()


@pytest.mark.parametrize("stage", [TrayStage.SCANNED, TrayStage.ENHANCING])
def test_a_rescan_not_back_refuses_the_queued_change(tmp_path, sweeps, stage):
    store = _exported(tmp_path, sweeps)
    earlier = _tray(store)
    _with_tray(store, stage=stage, sweep_version=2, before_rescan=earlier)
    with pytest.raises(BatchError, match="tray 1"):
        advance_section(store, next_box=False, for_next_holder=True)
    assert _place(store) == (1, "a")
    assert "tray 1" in section_change_refusal(store, store.snapshot(), False)
    store.close()


def test_a_failed_rescan_not_back_refuses_the_queued_change(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    earlier = _tray(store)
    _with_tray(store, stage=TrayStage.FAILED, sweep_version=2, before_rescan=earlier)
    with pytest.raises(BatchError, match="has not returned to its earlier scan"):
        advance_section(store, next_box=True, for_next_holder=True)
    assert _place(store) == (1, "a")
    store.close()


def test_an_unusable_rescan_refuses_the_queued_change(tmp_path, sweeps, monkeypatch):
    store = _exported(tmp_path, sweeps)
    free_space(store)
    with monkeypatch.context() as patch:
        patch.setattr(runner_module, "enhance_tray", _full_disk)
        _scan(store, sweeps / "other", 1)  # saved, never made into pictures
    assert _tray(store).stage is TrayStage.FAILED and _tray(store).before_rescan is None
    with pytest.raises(BatchError, match="re-scan it before closing"):
        advance_section(store, next_box=True, for_next_holder=True)
    assert _place(store) == (1, "a")
    assert "re-scan it" in section_change_refusal(store, store.snapshot(), True)
    store.close()


def test_the_last_section_refuses_a_queued_next_section(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    store.update(lambda m: dataclasses.replace(m, section="f"))
    assert "last section" in section_change_refusal(store, store.snapshot(), False)
    assert section_change_refusal(store, store.snapshot(), True) is None
    store.close()


def test_the_queued_change_is_kept_in_the_batch_file_until_it_applies(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    file = store.directory / "batch.json"
    assert "queued_layout" not in json.loads(file.read_text())  # written only when queued
    store_queued_change(store, True)
    assert json.loads(file.read_text())["queued_layout"] == "box"
    store_queued_change(store, False)
    assert json.loads(file.read_text())["queued_layout"] == "section"
    advance_section(store, next_box=False, for_next_holder=True)  # applying it clears it
    assert "queued_layout" not in json.loads(file.read_text())
    assert _place(store) == (1, "b")
    store_queued_change(store, True)
    store_queued_change(store, None)  # Cancel
    assert "queued_layout" not in json.loads(file.read_text())
    store.close()


def test_an_old_batch_file_without_the_field_loads_and_a_bad_value_is_refused():
    old = BatchManifest("Old", collection="family")
    data = json.loads(to_json(old))
    assert "queued_layout" not in data
    assert from_json(json.dumps(data)).queued_layout == ""
    for value in ("box", "section"):
        kept = dataclasses.replace(old, queued_layout=value)
        assert from_json(to_json(kept)) == kept
    for bad in ("next", True, 1):
        with pytest.raises(ValueError):
            from_json(json.dumps({**data, "queued_layout": bad}))
