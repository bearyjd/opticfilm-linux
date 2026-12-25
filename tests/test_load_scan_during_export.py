"""Load & scan while the last tray exports (owner-approved 2026-11-28).

Exports, re-exports and other jobs that only read raw scans no longer make Load & scan wait.
Removing raw scans still excludes it, in either order: a removal queued or running refuses the
click, and a Load & scan loading, waiting for READY or scanning makes the owner's removal
refuse and the automatic cleanup wait until the scan is over. Fake scanner only.
"""

import dataclasses
import threading
from types import SimpleNamespace

import pytest

from controller_helpers import wait_until
from opticfilm_linux.app import auto
from opticfilm_linux.app import controller as controller_module
from opticfilm_linux.app import holder as holder_module
from opticfilm_linux.app.holder import WAIT_EXPORT
from opticfilm_linux.app.load_and_scan import WAIT_RAW_REMOVAL, WAIT_SCAN_BEFORE_REMOVAL
from opticfilm_linux.app.state import FreeSpaceView
from opticfilm_linux.batch.export import _release_defaults
from opticfilm_linux.batch.model import TrayRecord, TrayStage
from opticfilm_linux.scanner.base import ScannerStatus
from test_app_load_and_scan import (
    LATCHED,
    RELEASED,
    SHORT,
    banner_text,
    build,  # noqa: F401 - the fixture
    settle,
    wait_phase,
)

FINISH_BOX_REFUSAL = "Wait for the export or disk-space job to finish"


def released(controller, scanner, tmp_path, auto_export=False):
    """A batch is open and the app saw an eject finish: Load & scan may start."""
    controller.new_batch(
        tmp_path / "batch",
        "Test",
        "",
        None,
        600,
        auto_export=auto_export,
        export_dir=str(tmp_path / "album") if auto_export else "",
    )
    wait_until(controller, lambda: controller.state().batch_name == "Test", SHORT)
    controller.load_next_holder()
    wait_until(controller, lambda: controller.state().holder_latch_text == LATCHED, SHORT)
    wait_until(controller, lambda: not controller.state().holder_busy, SHORT)
    controller.eject_holder()
    wait_until(controller, lambda: controller.state().holder_latch_text == RELEASED, SHORT)
    wait_until(controller, lambda: controller.state().can_load_and_scan, SHORT)
    scanner.calls.clear()
    scanner.load_calls = 0


def jobs_out(controller):
    """What the window shows as "a job is running" (``jobs_running``)."""
    with controller._lock:
        return bool(controller._long_jobs or controller._job_futures)


def gate_export(monkeypatch):
    """``controller.export`` blocks inside the export until the returned gate is set."""
    started, gate = threading.Event(), threading.Event()

    def held_export(*_args, **_kwargs):
        started.set()
        assert gate.wait(30)

    monkeypatch.setattr(controller_module, "run_export", held_export)
    return started, gate


def gate_free_space(monkeypatch):
    """``confirm_free_space`` blocks inside the removal; ``calls`` counts removals."""
    started, gate, calls = threading.Event(), threading.Event(), []

    def held_removal(store, cancel, publish, numbers, *, release_first=False, sweeps=None):
        calls.append(tuple(numbers))
        started.set()
        assert gate.wait(30)
        publish(FreeSpaceView(((1, 10),), 10, freed=10))

    monkeypatch.setattr(controller_module, "run_free_space", held_removal)
    return started, gate, calls


def offer_free_space(controller):
    controller._set(_free_space=FreeSpaceView(((1, 10),), 10))


def gate_scan(scanner):
    """The scanner's scan blocks until the returned gate is set."""
    started, gate = threading.Event(), threading.Event()
    scan_holder = scanner.scan_holder

    def held_scan(settings):
        started.set()
        assert gate.wait(30)
        return scan_holder(settings)

    scanner.scan_holder = held_scan
    return started, gate


def scanned(controller, scanner, count=1):
    wait_until(controller, lambda: scanner.scans == count, SHORT)
    wait_phase(controller, "idle")


def patch_auto_cleanup(monkeypatch, gate=None):
    """The automatic pipeline exports and verifies nothing for real; ``cleaned`` records the
    trays whose raw scans it removed. ``gate`` (if given) holds each removal."""
    cleaned, reached = [], threading.Event()

    def cleanup(store, number, *, release_first=False, approved_sweep=0):
        reached.set()
        if gate is not None:
            assert gate.wait(30)
        cleaned.append(number)
        store.update_tray(number, raw_removed=True)

    monkeypatch.setattr(auto, "verify_tray_export", lambda store, number: None)
    monkeypatch.setattr(auto, "export_batch", lambda *a, **k: SimpleNamespace(cancelled=False))
    monkeypatch.setattr(auto, "cleanup_raw", cleanup)
    return cleaned, reached


def add_verified_tray(controller, number=7):
    """An exported, verified tray whose raw scans the automatic cleanup may remove now."""

    def change(manifest):
        defaults = dataclasses.replace(manifest.defaults, auto_export=True, keep_raw=False)
        return dataclasses.replace(
            manifest,
            defaults=defaults,
            first_tray_released=True,
            released_render=_release_defaults(defaults),
            trays=(*manifest.trays, TrayRecord(number, TrayStage.EXPORTED, auto="verified")),
        )

    controller._session.store.update(change)


def queue_automatic_cleanup(controller, number=7):
    with controller._lock:
        controller._auto_due.add(number)
    controller._submit_auto_due()


# -- exports no longer make Load & scan wait -------------------------------------------------


def test_load_and_scan_runs_while_an_export_runs(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path)
    started, gate = gate_export(monkeypatch)
    controller.export(tmp_path / "album", "jpeg")
    try:
        assert started.wait(SHORT)
        settle(controller)
        assert controller.state().can_load_and_scan
        assert jobs_out(controller)  # the export is still out
        controller.load_and_scan()
        scanned(controller, scanner)
        assert scanner.calls == ["load"]
        assert jobs_out(controller)  # it scanned beside the running export
        assert banner_text(controller) is None
    finally:
        gate.set()
    wait_until(controller, lambda: not jobs_out(controller), SHORT)


def test_load_and_scan_runs_beside_any_job_that_keeps_raw_scans(build, tmp_path):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path)
    started, gate = threading.Event(), threading.Event()
    controller._after_pending_commands(
        lambda _runner: (started.set(), gate.wait(30)), "Could not prepare re-export"
    )
    try:
        assert started.wait(SHORT)
        controller.load_and_scan()
        scanned(controller, scanner)
        assert controller._job_futures
    finally:
        gate.set()


# -- a raw removal, queued or running, refuses Load & scan ------------------------------------


def test_refused_while_free_space_removes_raw_scans(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path)
    started, gate, calls = gate_free_space(monkeypatch)
    offer_free_space(controller)
    controller.confirm_free_space()
    try:
        assert started.wait(SHORT)
        settle(controller)
        assert not controller.state().can_load_and_scan
        controller.load_and_scan()
        settle(controller)
        assert banner_text(controller) == WAIT_RAW_REMOVAL
        assert scanner.load_calls == 0
    finally:
        gate.set()
    wait_until(controller, lambda: controller.state().can_load_and_scan, SHORT)
    controller.load_and_scan()
    scanned(controller, scanner)
    assert calls == [(1,)]


def test_refused_while_free_space_waits_behind_an_export(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path)
    export_started, export_gate = gate_export(monkeypatch)
    removal_started, removal_gate, _calls = gate_free_space(monkeypatch)
    controller.export(tmp_path / "album", "jpeg")
    offer_free_space(controller)
    controller.confirm_free_space()  # queued behind the export: nothing removed yet
    try:
        assert export_started.wait(SHORT)
        assert not removal_started.is_set()
        controller.load_and_scan()
        settle(controller)
        assert banner_text(controller) == WAIT_RAW_REMOVAL
        assert scanner.load_calls == 0
    finally:
        export_gate.set()
        removal_gate.set()
    wait_until(controller, lambda: controller.state().can_load_and_scan, SHORT)


def test_refused_while_the_automatic_cleanup_removes_raw_scans(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path, auto_export=True)
    gate = threading.Event()
    cleaned, reached = patch_auto_cleanup(monkeypatch, gate)
    add_verified_tray(controller)
    queue_automatic_cleanup(controller)
    try:
        assert reached.wait(SHORT)
        controller.load_and_scan()
        settle(controller)
        assert banner_text(controller) == WAIT_RAW_REMOVAL
        assert scanner.load_calls == 0
    finally:
        gate.set()
    wait_until(controller, lambda: cleaned == [7], SHORT)
    wait_until(controller, lambda: controller.state().can_load_and_scan, SHORT)


# -- a Load & scan makes raw removal wait ---------------------------------------------------


def hold_load(scanner):
    started, gate = threading.Event(), threading.Event()

    def during_load():
        started.set()
        assert gate.wait(30)

    scanner.during_load = during_load
    return started, gate


def hold_ready(scanner):
    """The load ends NOT_READY; READY comes when the returned function is called."""
    scanner.after_load = ScannerStatus.NOT_READY

    def ready():
        scanner.current_status = ScannerStatus.READY

    return ready


def start_held(controller, scanner, phase):
    """Start a Load & scan and hold it in ``phase``; returns the function that lets it go."""
    if phase == "loading":
        started, gate = hold_load(scanner)
        controller.load_and_scan()
        assert started.wait(SHORT)
        return gate.set
    if phase == "waiting_ready":
        ready = hold_ready(scanner)
        controller.load_and_scan()
        wait_phase(controller, "waiting_ready")
        return ready
    started, gate = gate_scan(scanner)
    controller.load_and_scan()
    assert started.wait(SHORT)
    wait_phase(controller, "scanning")
    return gate.set


@pytest.mark.parametrize("phase", ["loading", "waiting_ready", "scanning"])
def test_free_space_refused_during_a_load_and_scan(build, tmp_path, monkeypatch, phase):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path)
    _started, gate, calls = gate_free_space(monkeypatch)
    gate.set()
    offer_free_space(controller)
    let_go = start_held(controller, scanner, phase)
    try:
        controller.confirm_free_space()
        settle(controller)
        assert banner_text(controller) == WAIT_SCAN_BEFORE_REMOVAL
        assert calls == []
    finally:
        let_go()
    scanned(controller, scanner)
    controller.confirm_free_space()  # once the scan is over, the same click removes them
    wait_until(controller, lambda: calls == [(1,)], SHORT)


def test_first_tray_release_refused_during_a_load_and_scan(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path, auto_export=True)
    cleaned, _reached = patch_auto_cleanup(monkeypatch)
    let_go = start_held(controller, scanner, "waiting_ready")
    try:
        controller.confirm_free_held(1)
        settle(controller)
        assert banner_text(controller) == WAIT_SCAN_BEFORE_REMOVAL
        assert cleaned == [] and not controller._auto_active
    finally:
        let_go()
    scanned(controller, scanner)


def test_automatic_cleanup_waits_for_the_load_and_scan_then_runs(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path, auto_export=True)
    cleaned, _reached = patch_auto_cleanup(monkeypatch)
    ready = hold_ready(scanner)
    scan_started, scan_gate = gate_scan(scanner)
    controller.load_and_scan()
    wait_phase(controller, "waiting_ready")
    try:
        add_verified_tray(controller)
        queue_automatic_cleanup(controller)
        wait_until(controller, lambda: 7 in controller._raw_postponed, SHORT)
        settle(controller)
        assert 7 not in cleaned  # postponed, not dropped
        ready()
        assert scan_started.wait(SHORT)
        settle(controller)
        assert 7 not in cleaned  # still postponed while the scan runs
    finally:
        ready()
        scan_gate.set()
    scanned(controller, scanner)
    wait_until(controller, lambda: 7 in cleaned, SHORT)
    store = controller._session.store
    assert next(t for t in store.snapshot().trays if t.number == 7).raw_removed


def test_a_finished_first_tray_release_lets_load_and_scan_run_again(build, tmp_path, monkeypatch):  # noqa: F811
    """The release counts as a raw removal while it runs and gives the count back when done:
    otherwise Load & scan would wait for it for good."""
    controller, scanner = build()
    released(controller, scanner, tmp_path, auto_export=True)
    patch_auto_cleanup(monkeypatch)
    controller.confirm_free_held(1)
    wait_until(controller, lambda: not controller._auto_active, SHORT)
    settle(controller)
    assert controller._raw_removing == 0
    wait_until(controller, lambda: controller.state().can_load_and_scan, SHORT)
    controller.load_and_scan()
    scanned(controller, scanner)


def add_partly_cleaned_tray(controller, number=7):
    """A verified tray whose raw removal was started and must be finished."""
    add_verified_tray(controller, number)
    controller._session.store.update_tray(number, raw_removed=True)


def test_finishing_a_started_cleanup_waits_for_the_load_and_scan(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path, auto_export=True)
    cleaned, _reached = patch_auto_cleanup(monkeypatch)
    ready = hold_ready(scanner)
    controller.load_and_scan()
    wait_phase(controller, "waiting_ready")
    try:
        add_partly_cleaned_tray(controller)
        queue_automatic_cleanup(controller)
        wait_until(controller, lambda: 7 in controller._raw_postponed, SHORT)
        settle(controller)
        assert 7 not in cleaned  # the tray marked raw_removed is held too
    finally:
        ready()
    scanned(controller, scanner)
    wait_until(controller, lambda: 7 in cleaned, SHORT)


def test_postponed_cleanups_dropped_on_batch_change(build, tmp_path, monkeypatch):  # noqa: F811
    """A cleanup still held back when its batch closes is never scheduled in the next batch.

    No flow reaches this today: a close first stops a running Load & scan, and the closing batch
    then runs its held-back cleanups itself. The reset on attach and detach is the second guard,
    so the hold is kept through the batch change here by hand."""
    controller, scanner = build()
    released(controller, scanner, tmp_path, auto_export=True)
    patch_auto_cleanup(monkeypatch)
    scheduled = []
    schedule = controller._schedule_auto

    def spy(session, due):
        scheduled.append((session.store.directory.name, frozenset(due)))
        schedule(session, due)

    monkeypatch.setattr(controller, "_schedule_auto", spy)
    with controller._lock:
        controller._raw_postponed.add(7)  # as a Load & scan in this batch left it
    take = controller._take_postponed_cleanup
    monkeypatch.setattr(controller, "_take_postponed_cleanup", lambda: None)  # still held
    controller.new_batch(
        tmp_path / "other",
        "Other",
        "",
        None,
        600,
        auto_export=True,
        export_dir=str(tmp_path / "a2"),
    )
    wait_until(controller, lambda: controller.state().batch_name == "Other", SHORT)
    monkeypatch.setattr(controller, "_take_postponed_cleanup", take)  # the scan is over
    controller._submit_auto_due()
    settle(controller)
    assert not [due for folder, due in scheduled if folder == "other" and 7 in due]
    assert controller._raw_postponed == set()


# -- the other guards are unchanged -------------------------------------------------------


def test_other_guards_still_wait_for_an_export(build, tmp_path, monkeypatch):  # noqa: F811
    controller, scanner = build()
    released(controller, scanner, tmp_path)
    started, gate = gate_export(monkeypatch)
    resets = []
    monkeypatch.setattr(holder_module, "confirm_scanner_reset", lambda: resets.append(1))
    controller.export(tmp_path / "album", "jpeg")
    try:
        assert started.wait(SHORT)
        controller.finish_box()
        settle(controller)
        assert banner_text(controller) == FINISH_BOX_REFUSAL
        controller.confirm_scanner_reset()
        settle(controller)
        assert banner_text(controller) == WAIT_EXPORT and resets == []
        assert jobs_out(controller)
        assert not controller.state().can_confirm_holder_latched
    finally:
        gate.set()
