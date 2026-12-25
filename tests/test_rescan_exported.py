"""Re-scanning a tray that was already exported (roadmap item 4, offline part).

The tray keeps its slide numbers and labels, and the files exported before stay as they are:
exporting again writes new files beside them. A tray whose raw scans were removed, or whose
section is closed, is still refused."""

import dataclasses

import pytest

from opticfilm_linux.batch import review
from opticfilm_linux.batch.enhance import RawRemoved
from opticfilm_linux.batch.export import export_batch
from opticfilm_linux.batch.layout import advance_section
from opticfilm_linux.batch.metadata import MetaOverride
from opticfilm_linux.batch.model import BatchDefaults, TrayStage
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchError, BatchStore
from opticfilm_linux.scanner.fake import FakeScanner
from opticfilm_linux.sweepstore import save_sweep
from synthetic import make_sweep

TIMEOUT = 90


@pytest.fixture(scope="module")
def sweep_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("rescan600")
    save_sweep(make_sweep(dpi=600), directory)
    return directory


def _exported(tmp_path, sweep_dir, **defaults):
    """A batch with tray 1 scanned, labelled, accepted and exported, raw scans kept."""
    store = BatchStore.create(
        tmp_path / "batch",
        name="T",
        defaults=BatchDefaults(dpi=600, **defaults),
        collection="family",
    )
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    review.edit_tray_meta(store, 1, {"description": "Maine", "date": "1974"})
    review.edit_meta_many(store, [(1, 2)], {"description": "Dad at the lake"})
    review.accept_all(store)
    written = export_batch(store, tmp_path / "out", "jpeg").written
    assert len(written) == 4
    tray = store.snapshot().trays[0]
    assert tray.stage is TrayStage.EXPORTED and not tray.raw_removed
    return store, {path: path.read_bytes() for path in written}


def _rescan(store, sweep_dir):
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        assert runner.rescan_tray(1) == 1
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    return runner


def test_an_exported_tray_can_be_rescanned_keeping_numbers_labels_and_files(tmp_path, sweep_dir):
    store, files = _exported(tmp_path, sweep_dir)
    before = store.snapshot().trays[0]

    _rescan(store, sweep_dir)

    after = store.snapshot().trays[0]
    assert after.stage is TrayStage.REVIEW and after.sweep_version == 2
    assert after.location == before.location  # its slide numbers
    assert after.meta == MetaOverride(description="Maine", date="1974")
    assert after.slides[1].meta == MetaOverride(description="Dad at the lake")
    assert [s.exports for s in after.slides] == [s.exports for s in before.slides]
    assert not any(s.exported for s in after.slides)
    assert store.sweep_dir(1, 1).is_dir() and store.sweep_dir(1, 2).is_dir()
    assert {path: path.read_bytes() for path in files} == files  # nothing exported was touched


def test_exporting_again_after_the_rescan_writes_new_files_beside_the_old(tmp_path, sweep_dir):
    store, files = _exported(tmp_path, sweep_dir)
    _rescan(store, sweep_dir)
    review.accept_all(store)

    written = export_batch(store, tmp_path / "out", "jpeg").written

    assert len(written) == 4 and not set(written) & set(files)
    assert {path: path.read_bytes() for path in files} == files
    tray = store.snapshot().trays[0]
    assert tray.stage is TrayStage.EXPORTED
    assert all(len(s.exports) == 2 for s in tray.slides)  # the old record is kept, the new added
    assert {s.exports[-1].export_path for s in tray.slides} == {str(p.absolute()) for p in written}


def test_rescanning_an_exported_tray_sends_one_scan_and_nothing_else(tmp_path, sweep_dir):
    store, _ = _exported(tmp_path, sweep_dir)
    scanner = FakeScanner(sweep_dir)
    runner = BatchRunner(store, scanner)
    try:
        runner.rescan_tray(1)
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    assert len(scanner.scan_requests) == 1 and scanner.load_calls == 0


@pytest.mark.parametrize("auto_export", [False, True])
def test_automatic_export_state_restarts_after_the_rescan(tmp_path, sweep_dir, auto_export):
    store, _ = _exported(tmp_path, sweep_dir, auto_export=auto_export)
    store.update_tray(1, auto="verified")
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        runner.rescan_tray(1)
        assert store.snapshot().trays[0].auto == ("pending" if auto_export else "held")
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()


def test_an_exported_tray_whose_raw_scans_were_removed_is_still_refused(tmp_path, sweep_dir):
    store, _ = _exported(tmp_path, sweep_dir)
    store.update_tray(1, raw_removed=True)
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        with pytest.raises(RawRemoved):
            runner.rescan_tray(1)
    finally:
        runner.close()
    assert store.snapshot().trays[0].sweep_version == 1


def test_an_exported_tray_in_a_closed_section_is_still_refused(tmp_path, sweep_dir):
    store, _ = _exported(tmp_path, sweep_dir)
    advance_section(store, next_box=False)
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        with pytest.raises(BatchError, match="closed section"):
            runner.rescan_tray(1)
    finally:
        runner.close()
    assert store.snapshot().trays[0].stage is TrayStage.EXPORTED


def test_an_exported_tray_changed_meanwhile_is_refused_but_a_label_edit_is_not(
    tmp_path, sweep_dir, monkeypatch
):
    store, _ = _exported(tmp_path, sweep_dir)
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    original = runner._require_ready

    def label_then_ready():
        review.edit_tray_meta(store, 1, {"description": "Edited meanwhile"})
        return original()

    monkeypatch.setattr(runner, "_require_ready", label_then_ready)
    try:
        runner.rescan_tray(1)
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    tray = store.snapshot().trays[0]
    assert tray.sweep_version == 2 and tray.meta.description == "Edited meanwhile"

    store2, _ = _exported(tmp_path / "second", sweep_dir)
    runner = BatchRunner(store2, FakeScanner(sweep_dir))
    original = runner._require_ready

    def unexport_then_ready():
        store2.update_tray(1, auto="held")
        return original()

    monkeypatch.setattr(runner, "_require_ready", unexport_then_ready)
    try:
        with pytest.raises(BatchError, match="changed meanwhile"):
            runner.rescan_tray(1)
    finally:
        runner.close()
    assert dataclasses.replace(store2.snapshot().trays[0]).sweep_version == 1


def test_the_window_rescans_an_exported_tray(sweep600_dir, tmp_path):
    from controller_helpers import make_controller, open_new, scan_when_ready, wait_until

    c = make_controller(sweep600_dir)
    try:
        open_new(c, tmp_path / "b")
        scan_when_ready(c)
        wait_until(c, lambda: [t.stage.value for t in c.state().trays] == ["review"])
        c.select_tray(1)
        c.accept_all()
        c.export(tmp_path / "out", "jpeg")
        wait_until(c, lambda: c.state().export is not None and c.state().export.finished)
        wait_until(c, lambda: [t.stage.value for t in c.state().trays] == ["exported"])
        files = {p: p.read_bytes() for p in (tmp_path / "out").rglob("*.jpg")}
        assert len(files) == 4
        wait_until(c, lambda: c.state().can_scan)
        c.rescan(1)
        wait_until(c, lambda: [t.stage.value for t in c.state().trays] == ["review"])
        assert c.state().banner is None or "re-scan" not in c.state().banner.message.lower()
    finally:
        c.shutdown()
    with BatchStore.open(tmp_path / "b", readonly=True) as peek:
        assert peek.snapshot().trays[0].sweep_version == 2
    assert {p: p.read_bytes() for p in files} == files


def test_free_space_skips_a_tray_rescanned_after_it_was_confirmed(tmp_path, sweep_dir):
    """Free space confirmed for trays 1 and 2; tray 2 is re-scanned while tray 1 is freed. The
    job keeps tray 2's raw scans and ends without an error."""
    from opticfilm_linux.batch.export import free_space

    store, _ = _exported(tmp_path, sweep_dir)
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    review.accept_all(store)
    export_batch(store, tmp_path / "out", "jpeg")
    assert [t.stage for t in store.snapshot().trays] == [TrayStage.EXPORTED] * 2
    rescanned = []

    def rescan_tray_2_after_tray_1(done, _total):
        if done == 1:
            runner = BatchRunner(store, FakeScanner(sweep_dir))
            try:
                runner.rescan_tray(2)
                assert runner.wait_idle(TIMEOUT)
            finally:
                runner.close()
            rescanned.append(True)

    freed = free_space(store, on_progress=rescan_tray_2_after_tray_1, only=(1, 2))

    trays = store.snapshot().trays
    assert rescanned and freed > 0
    assert trays[0].raw_removed and not store.sweep_dir(1, 1).exists()
    assert trays[1].stage is TrayStage.REVIEW and not trays[1].raw_removed
    assert store.sweep_dir(2, 1).is_dir() and store.sweep_dir(2, 2).is_dir()
