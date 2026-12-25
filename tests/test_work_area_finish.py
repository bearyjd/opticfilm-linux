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

from opticfilm_linux.app.quick_batch import SKIP_MARKERS
from opticfilm_linux.batch import export, finish
from opticfilm_linux.batch.cleanup_state import CleanupPolicyRefused
from opticfilm_linux.batch.manifest import from_json, to_json
from opticfilm_linux.batch.metadata import MetaOverride
from opticfilm_linux.batch.model import (
    BatchDefaults,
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
def ready_collection(tmp_path, monkeypatch, *, quick=False):
    """A work-area batch: tray 1 with slide 1 accepted and slide 2 rejected by the owner. In the
    app's old work area, or with ``quick`` in the collection folder's working-scans subfolder."""
    directory = tmp_path / "library" / "trip" / "working-scans" if quick else None
    with _created(directory or tmp_path / "work" / "trip", tmp_path, quick) as store:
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


def _created(directory, tmp_path, quick):
    defaults = BatchDefaults(export_dir=str(tmp_path / "library" / "trip")) if quick else None
    store = BatchStore.create(directory, name="trip", defaults=defaults, work_area=True)
    if quick:
        for name, text in SKIP_MARKERS:
            (directory / name).write_text(text)
    return store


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
        assert finish.NOT_WORK_AREA in finish.finish_problems(store)  # worded for the quick path
        with pytest.raises(finish.FinishRefused):
            finish.finish_collection(store)


def test_an_interrupted_clean_is_finished_by_the_next_finish(collection, monkeypatch):
    store, jpeg = collection
    calls, rmtree = [], export.shutil.rmtree

    def power_cut(path):
        calls.append(path)
        raise OSError("power cut")

    monkeypatch.setattr(export.shutil, "rmtree", power_cut)
    result = finish.finish_collection(store)  # the tray is kept and said so; nothing escapes
    assert "power cut" in " ".join(result.kept)
    assert calls and store.snapshot().finished  # the approval is durable
    assert finish.sweeps_left(store)  # and Finish is offered again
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


# --- review of #183 ---


def test_a_removal_cut_off_part_way_through_a_sweep_is_finished_later(collection, monkeypatch):
    """raw_removed is written before the folders go: a cut part way leaves it set and a sweep
    half there. Finish is still offered, and the next one removes the rest."""
    store, jpeg = collection
    real = export.shutil.rmtree

    def cut(path):
        next(path.iterdir()).unlink()  # part of the sweep is gone
        raise KeyboardInterrupt  # then the power goes

    monkeypatch.setattr(export.shutil, "rmtree", cut)
    with pytest.raises(KeyboardInterrupt):
        finish.finish_collection(store)
    monkeypatch.setattr(export.shutil, "rmtree", real)
    manifest = store.snapshot()
    assert manifest.trays[0].raw_removed and not finish.remaining(manifest)
    assert finish.sweeps_left(store)  # what offers it again
    result = finish.finish_collection(store)
    assert result.kept == () and not store.sweep_dir(1, 1).exists()
    assert not finish.sweeps_left(store) and jpeg.exists()


def test_a_committed_removal_still_reads_the_exports_back_first(collection, monkeypatch):
    store, jpeg = collection
    monkeypatch.setattr(export.shutil, "rmtree", lambda _p: (_ for _ in ()).throw(OSError("cut")))
    finish.finish_collection(store)
    monkeypatch.undo()
    jpeg.write_bytes(b"changed")
    result = finish.finish_collection(store)
    assert "changed or missing" in " ".join(result.kept) or "verification" in " ".join(result.kept)
    assert store.sweep_dir(1, 1).exists()


def _second_tray(store):
    tray = store.snapshot().trays[0]
    store.update(
        lambda m: dataclasses.replace(m, trays=(*m.trays, dataclasses.replace(tray, number=2)))
    )
    raw = store.sweep_dir(2, 1)
    raw.mkdir(parents=True)
    (raw / "scan").write_bytes(b"precious raw scan 2")


def test_a_changed_export_keeps_its_tray_and_the_others_still_go(collection, monkeypatch):
    store, _jpeg = collection
    _second_tray(store)
    real = export.cleanup_raw

    def tray_one_changed(s, number, **kwargs):
        if number == 1:
            raise export.ExportVerificationFailed(1, 1, ValueError("digest differs"))
        return real(s, number, **kwargs)

    monkeypatch.setattr(export, "cleanup_raw", tray_one_changed)
    result = finish.finish_collection(store)
    assert len(result.kept) == 1 and "Tray 1" in result.kept[0] and "slide 1" in result.kept[0]
    assert store.sweep_dir(1, 1).exists() and not store.sweep_dir(2, 1).exists()


def test_exports_written_with_other_settings_keep_everything(collection):
    """An ordinary automatic batch refuses ("export settings differ"); finishing must too."""
    store, _ = collection
    store.update(
        lambda m: dataclasses.replace(
            m,
            defaults=dataclasses.replace(m.defaults, auto_export=True, jpeg_size="3600"),
        )
    )
    problems = finish.finish_problems(store)
    assert any("settings" in p for p in problems)
    with pytest.raises(finish.FinishRefused):
        finish.finish_collection(store)
    assert _raw_kept(store)


def test_at_the_go_exports_with_other_settings_are_still_refused(collection):
    store, _ = collection
    finish._mark_finished(store, store.snapshot())  # approved, as after a check
    store.update(
        lambda m: dataclasses.replace(
            m, defaults=dataclasses.replace(m.defaults, auto_export=True, jpeg_size="3600")
        )
    )
    result = finish.finish_collection(store)
    assert "settings" in " ".join(result.kept) and store.sweep_dir(1, 1).exists()


def test_slides_accepted_only_by_the_app_are_named_by_tray_and_slide(collection):
    """Owner, 2026-12-25: warn but allow; the dialog names them by holder and slide."""
    store, _ = collection
    _set_slide(store, 2, status=ACCEPTED, owner_decided=False)  # accepted by the app alone
    assert finish.unlooked(store.snapshot()) == ((1, 2),)  # tray 1, slide 2
    assert finish.shown(store).unlooked == ((1, 2),)


def test_slides_nobody_looked_at_never_stop_finishing(collection):
    store, _ = collection
    for slide in store.snapshot().trays[0].slides:
        if slide.status is ACCEPTED:
            _set_slide(store, slide.position, owner_decided=False)
    assert finish.shown(store).unlooked
    result = finish.finish_collection(store, expected=finish.shown(store))
    assert result.freed > 0 and not store.sweep_dir(1, 1).exists()


def test_the_go_refuses_when_what_was_shown_has_changed(collection):
    store, _ = collection
    seen = finish.shown(store)
    _set_slide(store, 1, status=PENDING, owner_decided=True)  # rejected after the check
    with pytest.raises(finish.FinishRefused) as refused:
        finish.finish_collection(store, expected=seen)
    assert refused.value.reasons == (finish.SHOWN_CHANGED,)
    assert _raw_kept(store) and not store.snapshot().finished


def test_remaining_scans_are_refused_too_when_a_slide_was_rejected_since(collection, monkeypatch):
    store, _ = collection
    monkeypatch.setattr(export.shutil, "rmtree", lambda _p: (_ for _ in ()).throw(OSError("cut")))
    finish.finish_collection(store)
    monkeypatch.undo()
    seen = finish.shown(store)
    assert seen.rejected == ((1, 2),)  # named although the tray is marked removed
    _set_slide(store, 1, status=PENDING, owner_decided=True)  # rejected after finishing
    with pytest.raises(finish.FinishRefused) as refused:
        finish.finish_collection(store, expected=seen)
    assert refused.value.reasons == (finish.SHOWN_CHANGED,)
    assert store.sweep_dir(1, 1).exists()


def test_the_busy_reason_at_the_go_refuses(collection):
    store, _ = collection
    with pytest.raises(finish.FinishRefused) as refused:
        finish.finish_collection(store, busy=finish.SCANNING)
    assert refused.value.reasons[0] == finish.SCANNING and _raw_kept(store)


def _automatic(store):
    store.update(
        lambda m: dataclasses.replace(m, defaults=dataclasses.replace(m.defaults, auto_export=True))
    )


def test_an_automatic_batch_with_a_rejected_slide_finishes(collection):
    """Review of 4c72d87, point 1: a rejected slide never gets an export, so its missing receipt
    must not refuse Finish for good in an automatic batch."""
    store, _ = collection
    _automatic(store)
    assert finish.finish_problems(store) == ()
    result = finish.finish_collection(store, expected=finish.shown(store))
    assert result.kept == () and not store.sweep_dir(1, 1).exists()
    assert store.snapshot().trays[0].raw_removed


def test_a_rejected_slide_with_an_old_receipt_does_not_refuse_either(collection):
    store, _ = collection
    _automatic(store)
    old = _slide(store, 1).exports[-1]
    _set_slide(store, 2, exports=(dataclasses.replace(old, render_signature="old settings"),))
    assert finish.finish_problems(store) == ()
    result = finish.finish_collection(store, expected=finish.shown(store))
    assert result.kept == () and not store.sweep_dir(1, 1).exists()


# --- re-review of 4c72d87, points 5 to 8 ---


def _cut_off_removal(store, monkeypatch):
    """A finish whose removal was cut off after the mark: raw_removed, sweep folder still there."""
    real = export.shutil.rmtree

    def cut(_path):
        raise KeyboardInterrupt

    monkeypatch.setattr(export.shutil, "rmtree", cut)
    with pytest.raises(KeyboardInterrupt):
        finish.finish_collection(store)
    monkeypatch.setattr(export.shutil, "rmtree", real)
    assert store.snapshot().trays[0].raw_removed and store.sweep_dir(1, 1).is_dir()


def test_a_failed_rollback_is_retried_and_refused_raw_is_kept(collection, monkeypatch):
    """Point 5: the raw check refused after the commit and the rollback could not be written.
    The next finish retries the rollback first and never deletes the raw that check refused."""
    store, _ = collection
    real_delete, real_write = export._delete, BatchStore._write

    def refuse_raw(*_a, **_k):
        raise export.CleanupRefused("current raw sweep differs from the exports")

    def delete(*args, **kwargs):
        monkeypatch.setattr(export, "_verify_raw", refuse_raw)
        monkeypatch.setattr(BatchStore, "_write", lambda *_a: (_ for _ in ()).throw(OSError(28)))
        return real_delete(*args, **kwargs)

    monkeypatch.setattr(export, "_delete", delete)
    with pytest.raises(OSError):
        finish.finish_collection(store)
    monkeypatch.setattr(BatchStore, "_write", real_write)
    monkeypatch.setattr(export, "_delete", real_delete)
    assert store.snapshot().trays[0].raw_removed  # the mark the rollback could not undo
    result = finish.finish_collection(store)
    assert store.sweep_dir(1, 1).is_dir() and "raw" in " ".join(result.kept)
    assert not store.snapshot().trays[0].raw_removed  # the rollback was retried first


def test_a_committed_removal_never_deletes_through_a_linked_tray_folder(
    collection, monkeypatch, tmp_path
):
    store, _ = collection
    _cut_off_removal(store, monkeypatch)
    outside = tmp_path / "bigdrive"
    shutil.copytree(store.tray_dir(1), outside)
    shutil.rmtree(store.tray_dir(1))
    store.tray_dir(1).symlink_to(outside)
    result = finish.finish_collection(store)
    assert (outside / "sweep-1" / "scan").is_file() and "link" in " ".join(result.kept)


def test_a_committed_removal_takes_the_cleanup_lock(collection, monkeypatch):
    store, _ = collection
    _cut_off_removal(store, monkeypatch)
    held = []
    real = export._CLEANUP_LOCK

    class Watch:
        def __enter__(self):
            held.append(True)
            return real.__enter__()

        def __exit__(self, *exc):
            return real.__exit__(*exc)

    monkeypatch.setattr(export, "_CLEANUP_LOCK", Watch())
    finish.finish_collection(store)
    assert held and not store.sweep_dir(1, 1).exists()


def test_the_shown_facts_are_compared_again_before_each_tray(collection, monkeypatch):
    """Point 6: a slide rejected while tray 1 is removed keeps tray 2 and says why."""
    store, _ = collection
    _second_tray(store)
    seen = finish.shown(store)
    real = export.cleanup_raw

    def then_reject(s, number, **kwargs):
        freed = real(s, number, **kwargs)
        if number == 1:
            tray = s.snapshot().trays[1]
            s.update_tray(
                2,
                slides=tuple(
                    dataclasses.replace(x, status=PENDING, owner_decided=True)
                    if x.position == 1
                    else x
                    for x in tray.slides
                ),
            )
        return freed

    monkeypatch.setattr(export, "cleanup_raw", then_reject)
    result = finish.finish_collection(store, expected=seen)
    assert not store.sweep_dir(1, 1).exists() and store.sweep_dir(2, 1).is_dir()
    assert "Tray 2" in " ".join(result.kept) and "changed" in " ".join(result.kept)


def test_a_lost_export_after_a_cut_off_removal_gives_advice_that_works(collection, monkeypatch):
    """Point 7: the raw is partly removed, so "export it again" would be refused."""
    store, jpeg = collection
    _cut_off_removal(store, monkeypatch)
    jpeg.unlink()
    result = finish.finish_collection(store)
    text = " ".join(result.kept)
    assert "export it again" not in text
    assert "cannot be exported again" in text and "backup" in text and "scan" in text
    assert store.sweep_dir(1, 1).is_dir()


@pytest.mark.parametrize(
    ("change", "named"),
    [({"jpeg_size": "3600"}, "JPEG size"), ({"rotation": 90}, "slide orientation")],
)
def test_the_differing_export_setting_is_named(collection, change, named):
    """Point 8: say which setting differs, not only that one does."""
    store, _ = collection
    store.update(
        lambda m: dataclasses.replace(
            m, defaults=dataclasses.replace(m.defaults, auto_export=True, **change)
        )
    )
    assert any(named in p for p in finish.finish_problems(store))


def test_another_export_folder_is_named(collection, tmp_path):
    store, _ = collection
    store.update(
        lambda m: dataclasses.replace(
            m,
            defaults=dataclasses.replace(
                m.defaults, auto_export=True, export_dir=str(tmp_path / "elsewhere")
            ),
        )
    )
    assert any("export folder" in p for p in finish.finish_problems(store))


def test_an_unrecorded_sweep_folder_is_named_once_and_not_offered_forever(collection):
    """Point 8: a sweep folder that was never part of the check is left, and said so once."""
    store, _ = collection
    finish.finish_collection(store)
    stray = store.sweep_dir(1, 5)
    stray.mkdir()
    (stray / "scan").write_bytes(b"not part of the check")
    assert not finish.sweeps_left(store)  # Finish is not offered again for it
    result = finish.finish_collection(store)
    assert "sweep-5" in " ".join(result.kept) and (stray / "scan").is_file()
