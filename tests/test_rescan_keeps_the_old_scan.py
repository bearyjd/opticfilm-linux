"""A re-scan never costs the owner the earlier scan: nothing raw is deleted before the owner
approves the new sweep, and a re-scan that fails puts the earlier scan back."""

import dataclasses

import pytest

from controller_helpers import make_controller, wait_until
from opticfilm_linux.app.auto import AutoPipeline
from opticfilm_linux.app.jobs import free_space_candidates
from opticfilm_linux.batch import enhance as enhance_module
from opticfilm_linux.batch import export as export_module
from opticfilm_linux.batch import review
from opticfilm_linux.batch import runner as runner_module
from opticfilm_linux.batch.export import (
    CleanupPolicyRefused,
    cleanup_raw,
    export_batch,
    free_space,
    recover_interrupted_cleanup,
)
from opticfilm_linux.batch.layout import advance_section
from opticfilm_linux.batch.manifest import from_json, to_json
from opticfilm_linux.batch.model import BatchDefaults, SlideSettings, SlideStatus, TrayStage
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchError, BatchStore
from opticfilm_linux.scanner.base import ScanError
from opticfilm_linux.scanner.fake import FakeScanner
from opticfilm_linux.sweepstore import save_sweep
from synthetic import make_sweep

TIMEOUT = 120


@pytest.fixture(scope="module")
def sweeps(tmp_path_factory):
    directory = tmp_path_factory.mktemp("sweeps")
    save_sweep(make_sweep(dpi=600), directory / "first")
    save_sweep(make_sweep(dpi=600, seed=7), directory / "other")  # different pictures
    save_sweep(make_sweep(dpi=600, filled=(True, True, True, False)), directory / "blank")
    return directory


def _tray(store, number=1):
    return store.snapshot().trays[number - 1]


def _folders(store, number=1):
    return sorted(p.name for p in store.tray_dir(number).iterdir() if "sweep-" in p.name)


def _store(tmp_path, **defaults):
    return BatchStore.create(
        tmp_path / "b",
        name="T",
        collection="family",
        defaults=BatchDefaults(dpi=600, **defaults),
    )


def _scan(store, sweep, number=None, before_scan=None):
    runner = BatchRunner(store, FakeScanner(sweep, before_scan=before_scan))
    try:
        runner.scan_tray() if number is None else runner.rescan_tray(number)
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()


def _automatic(store, number):
    pipeline = AutoPipeline(store)
    pipeline.arm(number)
    pipeline.run(number)


def _released(tmp_path, sweeps, second="first"):
    """Tray 1 approved and freed; tray 2 exported by hand and still holding its raw scans."""
    store = _store(tmp_path, auto_export=True, export_dir=str(tmp_path / "out"))
    _scan(store, sweeps / "first")
    _automatic(store, 1)
    AutoPipeline(store).confirm_free_held(1)
    assert _tray(store).raw_removed and store.snapshot().first_tray_released
    _scan(store, sweeps / second)
    export_batch(store, tmp_path / "out", "jpeg")
    assert _tray(store, 2).stage is TrayStage.EXPORTED and not _tray(store, 2).raw_removed
    return store


def _exported(tmp_path, sweeps, trays=1):
    store = _store(tmp_path)
    for _ in range(trays):
        _scan(store, sweeps / "first")
    review.accept_all(store)
    export_batch(store, tmp_path / "out", "jpeg")
    return store


def test_automatic_cleanup_keeps_both_sweeps_of_a_rescanned_tray(tmp_path, sweeps):
    store = _released(tmp_path, sweeps)
    _scan(store, sweeps / "other", 2)
    _automatic(store, 2)

    tray = _tray(store, 2)
    assert tray.stage is TrayStage.EXPORTED and tray.auto == "held"
    assert "Scanned again" in tray.auto_error
    assert _folders(store, 2) == ["sweep-1", "sweep-2"]

    store.close()  # and the decision is still missing after a restart
    store = BatchStore.open(tmp_path / "b")
    pipeline = AutoPipeline(store)
    assert 2 not in pipeline.resume()
    pipeline.run(2)
    assert free_space(store) == 0 and free_space(store, only=(2,)) == 0
    with pytest.raises(CleanupPolicyRefused, match="scanned again"):
        cleanup_raw(store, 2)
    assert _folders(store, 2) == ["sweep-1", "sweep-2"]


def test_the_owner_can_approve_the_rescan_from_the_command_line_path(tmp_path, sweeps):
    store = _released(tmp_path, sweeps)
    _scan(store, sweeps / "other", 2)
    _automatic(store, 2)
    pipeline = AutoPipeline(store)
    assert pipeline.free_refusal(2) is None
    pipeline.confirm_free_held(2)
    assert _tray(store, 2).raw_removed and _folders(store, 2) == []


def test_free_space_names_the_rescanned_tray_and_needs_that_very_sweep(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    _scan(store, sweeps / "other", 1)
    review.accept_all(store)
    export_batch(store, tmp_path / "out", "jpeg")

    view = free_space_candidates(store)
    assert view.rescanned == (1,) and view.sweeps == ((1, 2),)
    assert free_space(store, only=(1,), sweeps={1: 1}) == 0  # the owner was shown the old one
    assert _folders(store) == ["sweep-1", "sweep-2"]
    assert free_space(store, only=(1,), sweeps=dict(view.sweeps)) > 0
    assert _folders(store) == []


def test_a_tray_rescanned_after_the_confirmation_is_kept(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps, trays=2)
    shown = dict(free_space_candidates(store).sweeps)

    def rescan_the_second(done, _total):
        if done == 1:
            _scan(store, sweeps / "other", 2)
            review.accept_all(store)
            export_batch(store, tmp_path / "out", "jpeg")

    free_space(store, on_progress=rescan_the_second, only=(1, 2), sweeps=shown)
    assert _tray(store).raw_removed
    assert _tray(store, 2).stage is TrayStage.EXPORTED
    assert _folders(store, 2) == ["sweep-1", "sweep-2"]


def test_a_batch_from_an_older_version_is_protected_too(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    _scan(store, sweeps / "other", 1)
    text = to_json(store.snapshot())
    assert "base_sweep" not in text and "before_rescan" not in text
    assert from_json(text).trays[0].base_sweep == 1


def _jam():
    raise ScanError("jam")


def test_a_failed_rescan_returns_to_the_earlier_scan(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    review.edit_meta_many(store, [(1, 2)], {"description": "The lake"})
    before = _tray(store)

    _scan(store, sweeps / "other", 1, before_scan=_jam)

    assert _tray(store) == before
    advance_section(store, next_box=False)
    assert free_space(store, only=(1,), sweeps={1: 1}) > 0  # an ordinary exported tray again


@pytest.mark.parametrize("stage", [TrayStage.SCANNING, TrayStage.FAILED])
def test_a_rescan_cut_off_by_a_crash_returns_when_the_batch_opens(tmp_path, sweeps, stage):
    store = _exported(tmp_path, sweeps)
    before = _tray(store)
    cut_off = dataclasses.replace(
        before, stage=stage, sweep_version=2, slides=(), before_rescan=before
    )
    store.update(lambda m: dataclasses.replace(m, trays=(cut_off,)))
    save_sweep(make_sweep(dpi=600, seed=7), store.sweep_dir(1, 2))  # saved, never recorded
    store.close()

    store = BatchStore.open(tmp_path / "b")
    runner = BatchRunner(store, FakeScanner(sweeps / "other"))
    try:
        runner.resume()
        assert runner.wait_idle(TIMEOUT)
        after = _tray(store)
        assert after.stage is TrayStage.EXPORTED and after.sweep_version == 1
        assert not any(s.preview_stale for s in after.slides)
        assert all(s.exported for s in after.slides)
        assert _folders(store) == ["sweep-1", "unused-sweep-2"]
        runner.rescan_tray(1)  # the number is free to use again
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    assert _tray(store).stage is TrayStage.REVIEW and _tray(store).sweep_version == 2


def test_a_rescan_that_cannot_be_enhanced_returns_too(tmp_path, sweeps, monkeypatch):
    store = _exported(tmp_path, sweeps)

    def full_disk(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(runner_module, "enhance_tray", full_disk)
    _scan(store, sweeps / "other", 1)
    after = _tray(store)
    assert after.stage is TrayStage.EXPORTED and after.sweep_version == 1
    assert after.before_rescan is None and not any(s.preview_stale for s in after.slides)
    assert _folders(store) == ["sweep-1", "unused-sweep-2"]


def test_a_first_scan_that_failed_has_nothing_to_protect(tmp_path, sweeps):
    store = _store(tmp_path)
    _scan(store, sweeps / "first", before_scan=_jam)
    assert _tray(store).stage is TrayStage.FAILED
    _scan(store, sweeps / "first", 1)
    review.accept_all(store)
    export_batch(store, tmp_path / "out", "jpeg")
    assert free_space(store) > 0


def test_in_the_app_a_rescan_is_kept_until_approved_and_undo_leaves_it_alone(tmp_path, sweeps):
    store = _released(tmp_path, sweeps, second="blank")  # held: an empty frame to confirm
    _automatic(store, 2)
    assert _folders(store, 2) == ["sweep-1"]
    store.close()
    c = make_controller(sweeps / "other")
    try:
        c.open_batch(tmp_path / "b")
        wait_until(c, lambda: c.state().can_scan)
        with c._lock:
            store = c._session.store
        result = review.apply_settings_many(store, [(2, 2)], {"rotation": 90})
        c._record_bulk_result(result, "Rotate")
        c.rescan(2)
        wait_until(c, lambda: _tray(store, 2).auto == "held", timeout=TIMEOUT)
        assert _folders(store, 2) == ["sweep-1", "sweep-2"]

        c.undo()
        wait_until(c, lambda: not c.state().undo_label)
        slide = _tray(store, 2).slides[1]
        assert slide.settings == SlideSettings() and not slide.owner_decided

        c.request_free_space()
        wait_until(c, lambda: c.state().free_space is not None)
        assert c.state().free_space.rescanned == (2,)
        c.confirm_free_space()
        wait_until(c, lambda: _folders(store, 2) == [], timeout=TIMEOUT)
    finally:
        c.shutdown()


def _full_disk(*_args, **_kwargs):
    raise OSError("No space left on device")


def test_a_freed_tray_scanned_again_waits_for_its_own_approval(tmp_path, sweeps):
    """Releasing another tray must not free the only raw scan of this one."""
    store = _released(tmp_path, sweeps)
    free_space(store)
    assert _tray(store, 2).raw_removed and _folders(store, 2) == []
    _scan(store, sweeps / "other", 2)
    review.set_slide_status(store, 2, 1, SlideStatus.NEEDS_LOOK)
    _automatic(store, 2)
    _scan(store, sweeps / "first")
    _automatic(store, 3)
    AutoPipeline(store).confirm_free_held(3)
    assert _tray(store, 3).raw_removed

    review.set_slide_status(store, 2, 1, SlideStatus.ACCEPTED)
    pipeline = AutoPipeline(store)
    for number in pipeline.resume():
        pipeline.run(number)
    assert _folders(store, 2) == ["sweep-2"] and not _tray(store, 2).raw_removed


def test_a_failed_rescan_of_a_freed_tray_leaves_it_freed(tmp_path, sweeps):
    store = _exported(tmp_path, sweeps)
    free_space(store)
    before = _tray(store)
    _scan(store, sweeps / "other", 1, before_scan=_jam)
    assert _tray(store) == before


def test_the_only_raw_scan_stays_with_a_freed_tray(tmp_path, sweeps, monkeypatch):
    store = _exported(tmp_path, sweeps)
    free_space(store)
    with monkeypatch.context() as patch:
        patch.setattr(runner_module, "enhance_tray", _full_disk)
        _scan(store, sweeps / "other", 1)
    tray = _tray(store)
    assert tray.stage is TrayStage.FAILED and tray.sweep_version == 2
    assert tray.before_rescan is None and _folders(store) == ["sweep-2"]

    with pytest.raises(BatchError, match="re-scan it before closing"):
        advance_section(store, next_box=False)  # a closed section could not be scanned again
    _scan(store, sweeps / "other", 1)
    advance_section(store, next_box=False)


def test_a_failed_tray_with_a_scan_keeps_it(tmp_path, sweeps, monkeypatch):
    """A mode change could not be rendered; then the re-scan jams as well."""
    store = _exported(tmp_path, sweeps)
    review.apply_settings_many(store, [(1, 1)], {"rotation": 90})
    with monkeypatch.context() as patch:
        patch.setattr(enhance_module, "write_preview", _full_disk)
        runner = BatchRunner(store, FakeScanner(sweeps / "first"))
        runner.set_tray_mode(1, "negative")
        assert runner.wait_idle(TIMEOUT)
        runner.close()
    before = _tray(store)
    assert before.stage is TrayStage.FAILED

    _scan(store, sweeps / "other", 1, before_scan=_jam)
    after = _tray(store)
    assert after.sweep_version == 1 and after.slides[0].settings.rotation == 90


def test_an_unrecorded_sweep_returns_to_the_earlier_scan(tmp_path, sweeps, monkeypatch):
    store = _exported(tmp_path, sweeps)
    real, failed = store.update_tray, []

    def once(number, **changes):
        if changes.get("stage") is TrayStage.SCANNED and not failed:
            failed.append(number)
            _full_disk()
        return real(number, **changes)

    monkeypatch.setattr(store, "update_tray", once)
    _scan(store, sweeps / "other", 1)
    assert failed and _tray(store).stage is TrayStage.EXPORTED
    assert _tray(store).sweep_version == 1


def test_an_interrupted_cleanup_can_still_be_recovered_after_a_failed_rescan(
    tmp_path, sweeps, monkeypatch
):
    store = _exported(tmp_path, sweeps)
    with monkeypatch.context() as patch:
        patch.setattr(export_module.shutil, "rmtree", _full_disk)
        with pytest.raises(BatchError):
            cleanup_raw(store, 1)
    _scan(store, sweeps / "other", 1, before_scan=_jam)
    recover_interrupted_cleanup(store, 1)
    assert _tray(store).stage is TrayStage.REVIEW and _folders(store) == ["sweep-1"]


def test_nothing_changes_under_a_scan_that_may_be_needed_again(tmp_path, sweeps):
    """Orientation and mode decide whether the earlier exports are current; closing the section
    would strand the earlier scan."""
    store = _exported(tmp_path, sweeps)
    waiting = dataclasses.replace(
        _tray(store), stage=TrayStage.SCANNED, sweep_version=2, before_rescan=_tray(store)
    )
    store.update(lambda m: dataclasses.replace(m, trays=(waiting,)))
    with pytest.raises(BatchError, match="orientation"):
        review.set_batch_orientation(store, 90, False)
    failed = dataclasses.replace(waiting, stage=TrayStage.FAILED)
    store.update(lambda m: dataclasses.replace(m, trays=(failed,)))
    with pytest.raises(BatchError, match="earlier scan"):
        advance_section(store, next_box=False)
    enhancing = dataclasses.replace(waiting, stage=TrayStage.ENHANCING)
    store.update(lambda m: dataclasses.replace(m, trays=(enhancing,)))
    with pytest.raises(BatchError, match="scanned again"):
        review.set_tray_mode(store, 1, "negative")
