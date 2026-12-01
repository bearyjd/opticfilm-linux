"""Batch changes reserve scanner ownership while draining background jobs."""

import dataclasses
import threading

import pytest

from controller_helpers import open_new, wait_until
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.batch.model import TrayRecord, TrayStage
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.scanner.base import ScannerStatus
from test_app_controller_holder import RecordingScanner, build  # noqa: F401


@pytest.mark.parametrize("change", ["close", "open", "new"])
@pytest.mark.parametrize("move", ["eject_holder", "load_next_holder"])
def test_batch_change_blocks_holder_while_jobs_drain(build, tmp_path, monkeypatch, change, move):  # noqa: F811 - imported fixture
    c, scanner = build()
    directory = tmp_path / "b"
    open_new(c, directory)
    reached, release = threading.Event(), threading.Event()
    stop_jobs = c._stop_jobs

    def blocked_stop():
        reached.set()
        assert release.wait(10)
        stop_jobs()

    monkeypatch.setattr(c, "_stop_jobs", blocked_stop)
    changes = {
        "close": c.close_batch,
        "open": lambda: c.open_batch(directory),
        "new": lambda: c.new_batch(tmp_path / "next", "next", "", None, 600),
    }
    changes[change]()
    try:
        assert reached.wait(10)
        getattr(c, move)()
        c._holder_pool.submit(lambda: None).result(10)
        assert scanner.calls == []
        assert not c._holder_busy
        assert c._lock.acquire(timeout=1)
        c._lock.release()
    finally:
        release.set()
    c._command.submit(lambda: None).result(10)


def test_failed_batch_change_releases_holder_reservation(build, tmp_path):  # noqa: F811 - imported fixture
    c, scanner = build()
    open_new(c, tmp_path / "b")
    c.open_batch(tmp_path / "missing")
    c._command.submit(lambda: None).result(10)
    assert c._lifecycle_pending == 0
    open_new(c, tmp_path / "next")
    c.eject_holder()
    wait_until(c, lambda: scanner.calls == ["eject"] and not c._holder_busy)


def test_queued_batch_changes_keep_reservation_until_last_finishes(build, tmp_path, monkeypatch):  # noqa: F811 - imported fixture
    c, scanner = build()
    open_new(c, tmp_path / "b")
    reached, release = threading.Event(), threading.Event()
    detach = c._detach

    def blocked_detach():
        reached.set()
        assert release.wait(10)
        detach()

    monkeypatch.setattr(c, "_detach", blocked_detach)
    c.close_batch()
    try:
        assert reached.wait(10)
        c.close_batch()
        assert c._lifecycle_pending == 2
        c.eject_holder()
        assert scanner.calls == []
    finally:
        release.set()
    c._command.submit(lambda: None).result(10)
    assert c._lifecycle_pending == 0


def test_unsubmitted_batch_change_releases_reservation(build):  # noqa: F811 - imported fixture
    c, _scanner = build()
    c._command.shutdown()
    c.close_batch()
    assert c._lifecycle_pending == 0


class ScanRecordingScanner(RecordingScanner):
    def scan_holder(self, settings):
        self.calls.append("scan_holder")
        return super().scan_holder(settings)


def _interrupted_batch(directory):
    """A batch on disk whose only tray was left in the middle of a scan."""
    with BatchStore.create(directory, "Cut off") as store:
        tray = TrayRecord(number=1, stage=TrayStage.SCANNING)
        store.update(lambda m: dataclasses.replace(m, trays=(tray,)))
    return directory


def _open_interrupted(sweep_dir, directory, command):
    """Open an interrupted batch with ``command``: what the window shows, and the scanner calls."""
    scanner = ScanRecordingScanner(sweep_dir, (ScannerStatus.READY,))
    c = Controller(lambda _dpi: scanner, next_strip=True)
    try:
        _interrupted_batch(directory)
        if command == "reopen_batch":
            info = directory.stat()
            c.reopen_batch(directory, (info.st_dev, info.st_ino))
        else:
            c.open_batch(directory)
        wait_until(c, lambda: c.state().batch_dir == directory and c.state().can_eject)
        c._command.submit(lambda: None).result(10)
        c._holder_pool.submit(lambda: None).result(10)
        state = c.state()
        assert not state.readonly
        trays = [(t.number, t.stage, t.error) for t in state.trays]
    finally:
        c.shutdown()
    return (trays, state.banner), scanner.calls


def test_reopen_sends_no_holder_commands(sweep600_dir, tmp_path):
    opened, open_calls = _open_interrupted(sweep600_dir, tmp_path / "open", "open_batch")
    reopened, calls = _open_interrupted(sweep600_dir, tmp_path / "reopen", "reopen_batch")
    assert calls == open_calls == []
    assert reopened == opened
    assert reopened[0][0][1] is TrayStage.FAILED
