"""A label (description or date) saved while a tray scans is never lost.

``Labeller`` saves a fresh label just before every manifest write the scan path makes. A writer
that puts back a tray or slide it read before that label was saved would leave an older label
behind, so the last label saved must be the one in the batch at the end.
"""

import dataclasses
import threading

import pytest

from opticfilm_linux.batch import review
from opticfilm_linux.batch.metadata import MetaOverride, resolve
from opticfilm_linux.batch.model import (
    BatchDefaults,
    SlideRecord,
    SlideStatus,
    TrayRecord,
    TrayStage,
)
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.scanner.base import ScanError
from opticfilm_linux.scanner.fake import FakeScanner
from opticfilm_linux.scanner.interrupted import ScanInterrupted
from opticfilm_linux.sweepstore import save_sweep
from synthetic import make_sweep

TIMEOUT = 90


class Labeller:
    """Around each write of ``store``: first label tray ``number`` and each slide it has so far,
    then let the write happen, then check the labels are still there.

    The tray gets a new description, its slides a new date (``1901``, ``1902``, ...), each time.
    Writes are serialised here so that "still there" means "this write kept them"; the next
    label would otherwise repair a loss before the end of the test could see it."""

    def __init__(self, store: BatchStore, number: int = 1) -> None:
        self.store, self.number = store, number
        self.count = 0
        self.tray: str | None = None
        self.slides: dict[int, str] = {}
        self.losses: list[str] = []
        self._original = store.update
        self._local = threading.local()
        self._lock = threading.Lock()
        store.update = self._update  # every writer, on every thread, goes through here

    def _update(self, change):
        if getattr(self._local, "labelling", False):
            return self._original(change)  # the label edit itself
        with self._lock:
            self._local.labelling = True
            try:
                self._label()
            finally:
                self._local.labelling = False
            result = self._original(change)
            self._verify(getattr(change, "__qualname__", repr(change)))
            return result

    def _label(self) -> None:
        tray = next((t for t in self.store.snapshot().trays if t.number == self.number), None)
        if tray is None:
            return
        self.count += 1
        description, date = f"label {self.count}", str(1900 + self.count)
        review.edit_tray_meta(self.store, self.number, {"description": description})
        self.tray = description
        positions = [s.position for s in tray.slides]
        if positions:
            review.edit_meta_many(self.store, [(self.number, p) for p in positions], {"date": date})
            self.slides.update(dict.fromkeys(positions, date))

    def _verify(self, writer: str) -> None:
        tray = next((t for t in self.store.snapshot().trays if t.number == self.number), None)
        if tray is None or self.tray is None:
            return
        if tray.meta.description != self.tray:
            self.losses.append(f"{writer}: tray label {tray.meta.description!r} != {self.tray!r}")
        for slide in tray.slides:
            expected = self.slides.get(slide.position)
            if expected is not None and slide.meta.date != expected:
                self.losses.append(
                    f"{writer}: slide {slide.position} date {slide.meta.date!r} != {expected!r}"
                )
        missing = set(self.slides) - {s.position for s in tray.slides}
        if missing:
            self.losses.append(f"{writer}: slides {sorted(missing)} disappeared")

    def stop(self) -> None:
        self.store.update = self._original

    def check(self, minimum_writes: int) -> TrayRecord:
        """No write dropped a label, and at least ``minimum_writes`` writes were labelled."""
        assert self.losses == []
        assert self.count >= minimum_writes
        tray = next(t for t in self.store.snapshot().trays if t.number == self.number)
        assert tray.meta.description == self.tray
        assert {s.position: s.meta.date for s in tray.slides if s.position in self.slides} == (
            self.slides
        )
        return tray


@pytest.fixture(scope="module")
def sweep_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("labels600")
    save_sweep(make_sweep(dpi=600), directory)
    return directory


@pytest.fixture(scope="module")
def gap_dir(tmp_path_factory):
    """What the scanner returns when opening 2 is left out."""
    directory = tmp_path_factory.mktemp("labels600gap")
    sweep = dataclasses.replace(make_sweep(dpi=600, filled=(True,) * 3), positions=(1, 3, 4))
    save_sweep(sweep, directory)
    return directory


def _make(tmp_path, sweep_dir, before_scan=None):
    store = BatchStore.create(tmp_path / "batch", name="T", defaults=BatchDefaults(dpi=600))
    return store, BatchRunner(store, FakeScanner(sweep_dir, before_scan=before_scan))


def _tray(store, number=1) -> TrayRecord:
    return next(t for t in store.snapshot().trays if t.number == number)


def test_labels_saved_before_every_write_of_a_scan_all_survive(tmp_path, sweep_dir):
    store, runner = _make(tmp_path, sweep_dir)
    labeller = Labeller(store)
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
        labeller.stop()
    # tray created, SCANNED, ENHANCING, each of four slides merged, REVIEW: the label lands
    # before every write after the first
    tray = labeller.check(minimum_writes=7)
    assert tray.stage is TrayStage.REVIEW and len(tray.slides) == 4
    assert set(labeller.slides) == {1, 2, 3, 4}


def test_a_tray_label_saved_before_any_picture_reaches_every_slide(tmp_path, sweep_dir):
    started, release = threading.Event(), threading.Event()

    def hold():
        started.set()
        assert release.wait(TIMEOUT)

    store, runner = _make(tmp_path, sweep_dir, before_scan=hold)
    try:
        runner.scan_tray()
        assert started.wait(TIMEOUT)
        assert _tray(store).stage is TrayStage.SCANNING and _tray(store).slides == ()
        review.edit_tray_meta(store, 1, {"description": "Maine", "date": "1974-07"})
        release.set()
        assert runner.wait_idle(TIMEOUT)
    finally:
        release.set()
        runner.close()
    manifest = store.snapshot()
    tray = _tray(store)
    assert tray.stage is TrayStage.REVIEW and len(tray.slides) == 4
    for slide in tray.slides:
        meta = resolve(manifest, tray, slide)
        assert (meta.description, meta.description_level) == ("Maine", "tray")
        assert meta.date_level == "tray"


def test_a_slide_label_saved_while_later_slides_enhance_survives(tmp_path, sweep_dir):
    store, runner = _make(tmp_path, sweep_dir)
    saved = []
    original = store.update

    def label_first_slide_once_it_exists(change):
        tray = next(iter(store.snapshot().trays), None)
        if not saved and tray is not None and any(s.position == 1 for s in tray.slides):
            saved.append(True)
            review.edit_meta_many(store, [(1, 1)], {"description": "Dad at the lake"})
        return original(change)

    store.update = label_first_slide_once_it_exists
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
        store.update = original
    tray = _tray(store)
    assert saved and tray.stage is TrayStage.REVIEW
    assert tray.slides[0].meta.description == "Dad at the lake"
    assert all(s.meta == MetaOverride() for s in tray.slides[1:])


@pytest.mark.parametrize(
    "failure", [ScanError("jam"), ScanInterrupted("cut off"), RuntimeError("driver bug")]
)
def test_labels_survive_a_failed_or_interrupted_scan(tmp_path, sweep_dir, failure):
    def fail():
        raise failure

    store, runner = _make(tmp_path, sweep_dir, before_scan=fail)
    labeller = Labeller(store)
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
        labeller.stop()
    tray = labeller.check(minimum_writes=1)
    assert tray.stage is TrayStage.FAILED


def test_labels_survive_a_stop_before_enhancement_and_the_resume(tmp_path, sweep_dir):
    scanned = threading.Event()
    store, runner = _make(tmp_path, sweep_dir)
    original_enhance = runner._enhance_job
    runner._enhance_job = lambda number: scanned.wait(TIMEOUT) and None  # stopped before it ran
    try:
        runner.scan_tray()
        assert runner.wait_scans_idle(TIMEOUT)
        review.edit_tray_meta(store, 1, {"description": "Kept"})
    finally:
        scanned.set()
        runner.stop()
        runner._enhance_job = original_enhance
        directory = store.directory
        stage, kept = _tray(store).stage, _tray(store).meta.description
        store.close()
    assert stage is TrayStage.SCANNED and kept == "Kept"

    reopened = BatchStore.open(directory)
    assert _tray(reopened).meta.description == "Kept"  # the stop and the reopen kept it
    labeller = Labeller(reopened)
    resumed = BatchRunner(reopened, FakeScanner(sweep_dir))
    try:
        resumed.resume()
        assert resumed.wait_idle(TIMEOUT)
    finally:
        resumed.close()
        labeller.stop()
    tray = labeller.check(minimum_writes=6)
    assert tray.stage is TrayStage.REVIEW


@pytest.mark.parametrize("stage", [TrayStage.SCANNING, TrayStage.ENHANCING])
def test_labels_survive_a_crash_and_the_recovery(tmp_path, sweep_dir, stage):
    """The window died with a tray scanning or enhancing; the next open recovers it."""
    store = BatchStore.create(tmp_path / "batch", name="T", defaults=BatchDefaults(dpi=600))
    save_sweep(make_sweep(dpi=600), store.sweep_dir(1, 1))
    slides = (SlideRecord(1, meta=MetaOverride(description="Slide one")),)
    tray = TrayRecord(
        number=1,
        stage=stage,
        slides=slides if stage is TrayStage.ENHANCING else (),
        meta=MetaOverride(description="Tray", date="1974"),
    )
    store.update(lambda m: dataclasses.replace(m, trays=(tray,)))
    directory = store.directory
    store.close()  # nothing else is written: as if the process had been killed here

    reopened = BatchStore.open(directory)
    runner = BatchRunner(reopened, FakeScanner(sweep_dir))
    try:
        runner.resume()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    recovered = _tray(reopened)
    assert recovered.meta == MetaOverride(description="Tray", date="1974")
    if stage is TrayStage.SCANNING:
        assert recovered.stage is TrayStage.FAILED  # interrupted: only a rescan clears it
    else:
        assert recovered.stage is TrayStage.REVIEW
        assert recovered.slides[0].meta.description == "Slide one"


@pytest.mark.parametrize("skipped", [(), (2,)])
def test_labels_survive_a_rescan_and_stay_with_their_opening(tmp_path, sweep_dir, gap_dir, skipped):
    store, runner = _make(tmp_path, sweep_dir)
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()
    for position in (1, 2, 3, 4):
        review.edit_meta_many(store, [(1, position)], {"description": f"opening {position}"})
    rescanner = BatchRunner(store, FakeScanner(gap_dir if skipped else sweep_dir))
    labeller = Labeller(store)
    try:
        rescanner.rescan_tray(1, skipped=skipped)
        assert rescanner.wait_idle(TIMEOUT)
    finally:
        rescanner.close()
        labeller.stop()
    tray = labeller.check(minimum_writes=5)
    assert tray.stage is TrayStage.REVIEW and tray.sweep_version == 2
    assert [s.meta.description for s in tray.slides] == [f"opening {p}" for p in (1, 2, 3, 4)]
    assert [s.position for s in tray.slides if s.status is SlideStatus.SKIPPED] == list(skipped)


def test_labelling_never_asks_the_scanner_for_anything(tmp_path, sweep_dir):
    store, runner = _make(tmp_path, sweep_dir)
    try:
        runner.scan_tray()
        assert runner.wait_idle(TIMEOUT)
        requests = list(runner._scanner.scan_requests)
        review.edit_tray_meta(store, 1, {"description": "Later"})
        review.edit_meta_many(store, [(1, 2)], {"date": "1980"})
        review.edit_batch_meta(store, {"description": "Batch"})
        assert runner.wait_idle(TIMEOUT)
        assert runner._scanner.scan_requests == requests
        assert runner._scanner.load_calls == 0
    finally:
        runner.close()
