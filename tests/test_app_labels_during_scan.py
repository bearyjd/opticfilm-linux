"""Through the window's commands: labelling while a tray scans (few-click design item 7).

A tray can be labelled from the moment its scan starts. One slide can be labelled only once its
picture exists: the window refuses a slide it has not shown yet.
A label saved on an exported tray while the next tray scans reaches its JPEGs once that scan
has finished: the automatic update waits while a scan is pending, by design."""

import threading
import time

import pytest

from controller_helpers import (
    TIMEOUT,
    open_new,
    scan_when_ready,
    wait_all_in_review,
    wait_until,
)
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.scanner.base import ScannerStatus
from opticfilm_linux.scanner.fake import FakeScanner


class HeldScans:
    """A fake scanner factory whose scans wait for ``release`` once ``hold`` is set."""

    def __init__(self, sweep_dir) -> None:
        self.sweep_dir = sweep_dir
        self.hold = threading.Event()
        self.started = threading.Event()
        self.release = threading.Event()
        self.scanners: list[FakeScanner] = []

    def _before_scan(self) -> None:
        if self.hold.is_set():
            self.started.set()
            assert self.release.wait(TIMEOUT)

    def __call__(self, _dpi) -> FakeScanner:
        scanner = FakeScanner(self.sweep_dir, (ScannerStatus.READY,), self._before_scan)
        self.scanners.append(scanner)
        return scanner


def _tray_meta(directory) -> tuple[str | None, str | None]:
    """The first tray's own description and date, as saved on disk so far."""
    with BatchStore.open(directory, readonly=True) as peek:
        trays = peek.snapshot().trays
    return (trays[0].meta.description, trays[0].meta.date) if trays else (None, None)


def _stage(c: Controller, number: int) -> str | None:
    return next((t.stage.value for t in c.state().trays if t.number == number), None)


def _wait_stage(c: Controller, number: int, stage: str) -> None:
    """Until the window's published state shows the tray, as the owner would see it."""
    wait_until(c, lambda: _stage(c, number) == stage)


@pytest.fixture
def held(sweep600_dir):
    factory = HeldScans(sweep600_dir)
    controllers = []

    def build(**settings) -> Controller:
        c = Controller(factory, **settings)
        controllers.append(c)
        return c

    factory.build = build
    yield factory
    factory.release.set()
    for c in controllers:
        c.shutdown()


def test_a_tray_can_be_labelled_while_it_scans(held, tmp_path):
    c = held.build()
    open_new(c, tmp_path / "b")
    held.hold.set()
    scan_when_ready(c)
    assert held.started.wait(TIMEOUT)
    _wait_stage(c, 1, "scanning")
    c.set_tray_meta(1, "description", "Maine")
    c.set_tray_meta(1, "date", "1974-07")
    wait_until(c, lambda: _tray_meta(tmp_path / "b") == ("Maine", "1974-07"))
    assert _stage(c, 1) == "scanning"  # saved while the scan is still held
    held.release.set()
    wait_all_in_review(c, 1)
    with BatchStore.open(tmp_path / "b", readonly=True) as peek:
        tray = peek.snapshot().trays[0]
    assert (tray.meta.description, tray.meta.date) == ("Maine", "1974-07")
    assert len(tray.slides) == 4
    assert [len(s.scan_requests) for s in held.scanners] == [1]  # labelling scanned nothing
    assert all(s.load_calls == 0 for s in held.scanners)


def test_one_slide_cannot_be_labelled_before_its_picture_exists(held, tmp_path):
    c = held.build()
    open_new(c, tmp_path / "b")
    held.hold.set()
    scan_when_ready(c)
    assert held.started.wait(TIMEOUT)
    _wait_stage(c, 1, "scanning")
    with pytest.raises(ValueError, match="no longer in this batch"):
        c.set_slides_meta([(1, 1)], "description", "Too early")
    held.release.set()
    wait_all_in_review(c, 1)
    c.set_slides_meta([(1, 1)], "description", "Now")
    wait_until(c, lambda: _description(tmp_path / "b", 1, 1) == "Now")


def _description(directory, number, position):
    with BatchStore.open(directory, readonly=True) as peek:
        tray = next(t for t in peek.snapshot().trays if t.number == number)
    return next((s.meta.description for s in tray.slides if s.position == position), None)


def test_a_label_saved_while_tray_2_scans_reaches_tray_1_jpegs_after_that_scan(held, tmp_path):
    c = held.build(update_exported_metadata_automatically=True)
    open_new(c, tmp_path / "b")
    scan_when_ready(c)
    wait_all_in_review(c, 1)
    c.select_tray(1)
    c.accept_all()
    c.export(tmp_path / "out", "jpeg")
    wait_until(c, lambda: c.state().export is not None and c.state().export.finished)
    c.clear_selection()
    jpegs = sorted((tmp_path / "out").rglob("*.jpg"))
    assert jpegs
    before = {p: p.read_bytes() for p in jpegs}

    held.hold.set()
    scan_when_ready(c)
    assert held.started.wait(TIMEOUT)
    _wait_stage(c, 2, "scanning")
    c.set_tray_meta(1, "description", "Lake trip")
    wait_until(c, lambda: c.state().metadata_pending == len(jpegs))
    deadline = time.monotonic() + 0.5  # give an update that wrongly starts now time to show
    while time.monotonic() < deadline:
        c.tick()
        assert not c.state().metadata_updating
        assert {p: p.read_bytes() for p in jpegs} == before  # no rewrite while the scan runs
        time.sleep(0.02)
    assert _stage(c, 2) == "scanning"

    held.release.set()
    _wait_stage(c, 2, "review")
    wait_until(c, lambda: c.state().metadata_pending == 0)
    for path in jpegs:
        assert b"<ofscan:Description>Lake trip</ofscan:Description>" in path.read_bytes()


def test_labels_saved_during_a_scan_are_kept_after_close_and_reopen(held, tmp_path):
    c = held.build()
    open_new(c, tmp_path / "b")
    held.hold.set()
    scan_when_ready(c)
    assert held.started.wait(TIMEOUT)
    _wait_stage(c, 1, "scanning")
    c.set_tray_meta(1, "description", "Before close")
    wait_until(c, lambda: _tray_meta(tmp_path / "b")[0] == "Before close")
    assert _stage(c, 1) == "scanning"
    held.release.set()
    wait_all_in_review(c, 1)
    c.close_batch()
    wait_until(c, lambda: not c.state().batch_name)
    c.open_batch(tmp_path / "b")
    wait_all_in_review(c, 1)
    with BatchStore.open(tmp_path / "b", readonly=True) as peek:
        assert peek.snapshot().trays[0].meta.description == "Before close"
