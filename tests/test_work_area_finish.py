"""Finishing a collection in the app's work area removes its working scans, and only then.

Finishing is the owner's approval: no separate "free raw" step. Any doubt keeps everything and
says why. The deletion itself is the existing verified cleanup (``batch/export.py``).
"""

import contextlib
import dataclasses
import os
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

from opticfilm_linux.batch import export, finish
from opticfilm_linux.batch.cleanup_state import CleanupPolicyRefused
from opticfilm_linux.batch.manifest import from_json, to_json
from opticfilm_linux.batch.metadata import MetaOverride
from opticfilm_linux.batch.model import (
    EmptyConfirmation,
    SlideRecord,
    SlideStatus,
    TrayRecord,
    TrayStage,
)
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.model import Box, Slide

ACCEPTED, PENDING = SlideStatus.ACCEPTED, SlideStatus.PENDING


@contextlib.contextmanager
def ready_collection(tmp_path, monkeypatch):
    """A work-area batch: tray 1 with slide 1 accepted and slide 2 rejected by the owner."""
    with BatchStore.create(tmp_path / "work" / "trip", name="trip", work_area=True) as store:
        store.update(
            lambda m: dataclasses.replace(
                m,
                trays=(
                    TrayRecord(
                        1,
                        TrayStage.REVIEW,
                        slides=(
                            SlideRecord(1, status=ACCEPTED, owner_decided=True),
                            SlideRecord(2, status=PENDING, owner_decided=True),  # rejected
                        ),
                    ),
                ),
            )
        )
        raw = store.sweep_dir(1, 1)
        raw.mkdir(parents=True)
        (raw / "scan").write_bytes(b"precious raw scan")
        monkeypatch.setattr(export, "load_sweep", lambda _: SimpleNamespace(dpi=600))
        rgb = np.full((32, 40, 3), 32000, dtype=np.uint16)
        other = np.full((32, 40, 3), 9000, dtype=np.uint16)
        monkeypatch.setattr(
            export,
            "split_positions",
            lambda _: {
                1: Slide(0, rgb, None, Box(0, 0, 40, 32)),
                2: Slide(1, other, None, Box(0, 0, 40, 32)),
            },
        )
        monkeypatch.setattr(
            export, "enhance_slide", lambda *_: np.full((32, 40, 3), 32000, dtype=np.uint16)
        )
        (path,) = export.export_batch(store, tmp_path / "library" / "trip", "jpeg").written
        yield store, path


@pytest.fixture
def collection(tmp_path, monkeypatch):
    with ready_collection(tmp_path, monkeypatch) as made:
        yield made


def _raw_kept(store):
    return store.sweep_dir(1, 1).is_dir() and not store.snapshot().trays[0].raw_removed


def _slide(store, position):
    return next(s for s in store.snapshot().trays[0].slides if s.position == position)


def _set_slide(store, position, **changes):
    tray = store.snapshot().trays[0]
    slides = tuple(
        dataclasses.replace(s, **changes) if s.position == position else s for s in tray.slides
    )
    store.update_tray(1, slides=slides)


def test_finishing_removes_the_working_scans_and_keeps_the_records(collection):
    store, jpeg = collection
    before = jpeg.read_bytes()
    assert finish.finish_problems(store) == ()
    result = finish.finish_collection(store)
    assert result.freed > 0 and result.kept == ()
    assert not store.sweep_dir(1, 1).exists()
    assert jpeg.read_bytes() == before  # the export folder is never touched
    manifest = store.snapshot()
    assert manifest.finished and manifest.trays[0].finished and manifest.trays[0].raw_removed
    assert _slide(store, 1).exports  # labels, settings and checksums stay
    assert (store.directory / "batch.json").exists()


def test_a_finished_work_area_batch_is_a_newer_format(collection):
    store, _ = collection
    finish.finish_collection(store)
    text = to_json(store.snapshot())
    assert '"version": 2' in text
    assert from_json(text) == store.snapshot()


def test_an_ordinary_batch_stays_version_one(tmp_path):
    with BatchStore.create(tmp_path / "b", name="b") as store:
        assert '"version": 1' in to_json(store.snapshot())


@pytest.mark.parametrize(
    "changes, words",
    [
        ({"status": PENDING, "owner_decided": False}, "not been looked at"),
        ({"status": SlideStatus.NEEDS_LOOK, "owner_decided": True}, "needs a look"),
    ],
)
def test_an_unreviewed_slide_keeps_everything(collection, changes, words):
    store, _ = collection
    _set_slide(store, 2, **changes)
    problems = finish.finish_problems(store)
    assert any("Tray 1" in p and words in p for p in problems), problems
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert _raw_kept(store) and not store.snapshot().finished


def test_a_changed_export_keeps_everything(collection):
    store, jpeg = collection
    jpeg.write_bytes(jpeg.read_bytes() + b"x")
    problems = finish.finish_problems(store)
    assert any("changed or missing" in p for p in problems), problems
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert _raw_kept(store) and jpeg.exists()


def test_a_missing_export_keeps_everything(collection):
    store, jpeg = collection
    jpeg.unlink()
    assert any("changed or missing" in p for p in finish.finish_problems(store))
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert _raw_kept(store)


def test_an_unconfirmed_empty_opening_keeps_everything(collection):
    store, _ = collection
    _set_slide(store, 2, status=SlideStatus.BLANK, owner_decided=False, blank_fingerprint="f")
    assert any("empty" in p for p in finish.finish_problems(store))
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert _raw_kept(store)


def test_a_confirmed_empty_opening_is_fine(collection):
    store, _ = collection
    fingerprint = export.raw_region_sha256(export.split_positions(None)[2])
    _set_slide(
        store,
        2,
        status=SlideStatus.BLANK,
        owner_decided=True,
        blank_fingerprint=fingerprint,
        empty_confirmed=EmptyConfirmation(1, fingerprint),
    )
    assert finish.finish_problems(store) == ()
    finish.finish_collection(store)
    assert not store.sweep_dir(1, 1).exists()


def test_a_failed_tray_keeps_everything(collection):
    store, _ = collection
    store.update_tray(1, stage=TrayStage.FAILED, error="interrupted")
    assert any("Tray 1" in p and "failed" in p for p in finish.finish_problems(store))
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert _raw_kept(store)


def test_a_rescanned_tray_needs_the_owner_to_accept_its_new_pictures(collection):
    store, _ = collection
    store.update_tray(1, sweep_version=2)
    _set_slide(store, 1, owner_decided=False, auto_accepted=True)
    assert any("scanned again" in p for p in finish.finish_problems(store))
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert store.sweep_dir(1, 1).is_dir()


def test_something_still_running_keeps_everything(collection):
    store, _ = collection
    with pytest.raises(finish.FinishRefused, match="A scan is still running"):
        finish.finish_collection(store, busy="A scan is still running.")
    assert _raw_kept(store) and not store.snapshot().finished


def _edit_during_check(monkeypatch, edit):
    """Run ``edit`` after the check has passed and before the approval is written."""
    checked = finish.finish_problems

    def check_then_edit(store, busy=""):
        found = checked(store, busy)
        edit(store)
        return found

    monkeypatch.setattr(finish, "finish_problems", check_then_edit)


def test_a_slide_changed_during_the_check_keeps_everything(collection, monkeypatch):
    store, _ = collection
    _edit_during_check(monkeypatch, lambda s: _set_slide(s, 2, owner_decided=False))
    with pytest.raises(finish.FinishRefused, match="changed while it was being checked"):
        finish.finish_collection(store)
    assert _raw_kept(store) and not store.snapshot().finished


def test_a_label_typed_during_the_check_does_not_stop_finishing(collection, monkeypatch):
    store, _ = collection
    label = MetaOverride(description="Harbour at dusk")
    _edit_during_check(monkeypatch, lambda s: _set_slide(s, 1, meta=label))
    finish.finish_collection(store)
    assert store.snapshot().finished and not store.sweep_dir(1, 1).exists()
    assert _slide(store, 1).meta == label


def test_keep_raw_scans_wins(collection):
    store, _ = collection
    store.update(
        lambda m: dataclasses.replace(m, defaults=dataclasses.replace(m.defaults, keep_raw=True))
    )
    result = finish.finish_collection(store)
    assert result.freed == 0 and any("Keep raw scans" in k for k in result.kept)
    assert store.snapshot().finished and _raw_kept(store)


def test_a_batch_outside_the_work_area_is_never_cleaned_by_finishing(tmp_path, monkeypatch):
    with BatchStore.create(tmp_path / "b", name="b") as store:
        assert any("work area" in p for p in finish.finish_problems(store))
        with pytest.raises(finish.FinishRefused):
            finish.finish_collection(store)


def test_an_interrupted_clean_is_finished_by_the_next_finish(collection, monkeypatch):
    store, jpeg = collection
    calls, rmtree = [], export.shutil.rmtree

    def power_cut(path):
        calls.append(path)
        raise OSError("power cut")

    monkeypatch.setattr(export.shutil, "rmtree", power_cut)
    with pytest.raises(Exception, match="power cut"):
        finish.finish_collection(store)
    assert calls and store.snapshot().finished  # the approval is durable
    monkeypatch.setattr(export.shutil, "rmtree", rmtree)
    result = finish.finish_collection(store)
    assert not store.sweep_dir(1, 1).exists() and result.kept == ()
    assert jpeg.exists()


def test_a_symlink_in_the_working_scans_is_removed_not_followed(collection, tmp_path):
    store, _ = collection
    outside = tmp_path / "outside.txt"
    outside.write_text("not the app's")
    os.symlink(outside, store.sweep_dir(1, 1) / "link")
    finish.finish_collection(store)
    assert outside.read_text() == "not the app's"


def test_a_finished_collection_takes_no_new_scan(collection):
    store, _ = collection
    finish.finish_collection(store)
    with pytest.raises(finish.FinishRefused, match="finished"):
        finish.check_not_finished(store.snapshot())


def test_a_finished_collection_refuses_a_scan_and_a_rescan(collection, sweep600_dir):
    from opticfilm_linux.batch.runner import BatchRunner, _restart_rescan
    from opticfilm_linux.scanner.fake import FakeScanner

    store, _ = collection
    finish.finish_collection(store)
    runner = BatchRunner(store, FakeScanner(sweep600_dir))
    try:
        with pytest.raises(finish.FinishRefused, match="finished"):
            runner.scan_tray()
        manifest = store.snapshot()
        with pytest.raises(finish.FinishRefused, match="finished"):
            _restart_rescan(manifest, manifest.trays[0])
        assert len(store.snapshot().trays) == 1
    finally:
        runner.close()


def test_free_space_never_removes_an_unfinished_collections_working_scans(collection):
    store, _ = collection
    with pytest.raises(CleanupPolicyRefused, match="when you finish the collection"):
        export.cleanup_raw(store, 1)
    export.free_space(store)
    assert _raw_kept(store)


def test_a_finished_tray_in_an_unfinished_batch_is_refused(collection):
    store, _ = collection
    with pytest.raises(ValueError, match="only with its whole collection"):
        store.update_tray(1, finished=True)
    assert _raw_kept(store)


def test_the_rejected_slides_are_named_before_finishing(collection):
    store, _ = collection
    assert finish.rejected_slides(store.snapshot()) == ((1, 2),)


def test_working_scans_left_after_a_refused_tray_are_noticed_and_removed_later(
    collection, monkeypatch
):
    store, _ = collection
    real = export.cleanup_raw

    def refuse(*_args, **_kwargs):
        raise CleanupPolicyRefused("the disk could not be read")

    monkeypatch.setattr(export, "cleanup_raw", refuse)
    result = finish.finish_collection(store)
    assert result.kept and "could not be read" in result.kept[0]
    assert finish.remaining(store.snapshot()) and store.sweep_dir(1, 1).is_dir()
    monkeypatch.setattr(export, "cleanup_raw", real)
    finish.finish_collection(store)
    assert not finish.remaining(store.snapshot()) and not store.sweep_dir(1, 1).exists()


def _rescanned(store):
    """Tray 1 scanned again (sweep 2 beside sweep 1) and its new pictures accepted."""
    shutil.copytree(store.sweep_dir(1, 1), store.sweep_dir(1, 2))
    store.update_tray(1, sweep_version=2)
    assert finish.rescanned(store.snapshot()) == ((1, 2),)


def test_a_rescan_is_named_and_kept_unless_the_owner_approved_that_sweep(collection):
    store, _ = collection
    _rescanned(store)
    result = finish.finish_collection(store)
    assert any("scanned again" in reason for reason in result.kept)
    assert store.sweep_dir(1, 1).is_dir() and store.sweep_dir(1, 2).is_dir()
    finish.finish_collection(store, approved={1: 1})  # an older sweep than the current one
    assert store.sweep_dir(1, 2).is_dir()


def test_finishing_with_the_rescan_shown_removes_both_scans(collection):
    store, _ = collection
    _rescanned(store)
    finish.finish_collection(store, approved={1: 2})
    assert not store.sweep_dir(1, 1).exists() and not store.sweep_dir(1, 2).exists()


def test_a_set_aside_rescan_is_left_alone(collection):
    store, _ = collection
    unused = store.tray_dir(1) / "unused-sweep-2"
    unused.mkdir()
    (unused / "scan").write_bytes(b"a failed re-scan")
    finish.finish_collection(store)
    assert not store.sweep_dir(1, 1).exists() and (unused / "scan").is_file()
