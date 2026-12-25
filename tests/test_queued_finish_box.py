"""Finish box and Next section during a scan, enhancement or export: queued for the next holder.

A holder belongs to the box and section shown when its scan was pressed; a later change never
moves it. A queued change is shown, can be cancelled until the next scan press, and applies at that
press, before the new holder's tray is made. When nothing blocks it, it applies at once, as before.
"""

import threading

from controller_helpers import gate_enhancement, make_controller, wait_all_in_review, wait_until
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.batch.model import TrayLocation, TrayStage
from opticfilm_linux.batch.store import BatchStore

COLLECTION = "rome-72"


def _new(c, path, **kwargs):
    c.new_batch(path, "Rome", "", None, 600, collection=COLLECTION, **kwargs)
    wait_until(c, lambda: c.state().batch_name == "Rome" and c.state().collection == COLLECTION)
    wait_until(c, lambda: c.state().can_scan)


def _held_scan(sweep600_dir):
    """A controller whose scans wait for the returned event (set: scans run straight through)."""
    gate = threading.Event()
    gate.set()
    return make_controller(sweep600_dir, before_scan=lambda: gate.wait(60)), gate


def _locations(c):
    return [t.location for t in c._session.store.snapshot().trays]


def _where(c):
    manifest = c._session.store.snapshot()
    return manifest.box, manifest.section


def _scanning(c):
    gate_open = c._session.runner.scan_pending
    wait_until(c, lambda: gate_open() and any(t.stage is TrayStage.SCANNING for t in _trays(c)))


def _trays(c):
    return c._session.store.snapshot().trays


def test_idle_finish_box_applies_at_once_as_before(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        c.scan()
        wait_all_in_review(c, 1)
        wait_until(c, lambda: c.state().can_finish_box)
        assert not c.state().can_queue_section  # nothing to wait for: it is not a queue
        c.finish_box()
        wait_until(c, lambda: c.state().box == 2)
        assert c.state().queued_layout == ""
        assert c.state().banner is None
    finally:
        c.shutdown()


def test_finish_box_during_a_scan_is_queued_and_the_scanning_holder_keeps_its_box(
    tmp_path, sweep600_dir
):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        gate.clear()
        c.scan()
        _scanning(c)
        c._rebuild()
        assert c.state().can_queue_section
        assert not c.state().can_finish_box  # it does not apply now
        c.finish_box()
        assert c.state().banner is None
        assert c.state().queued_layout == "Box 2"
        assert _where(c) == (1, "a")
        gate.set()
        wait_all_in_review(c, 1)
        assert _locations(c) == [TrayLocation(COLLECTION, 1, "a", 1, 4)]
        assert _where(c) == (1, "a")  # the scan's end applies nothing
        assert c.state().queued_layout == "Box 2"
        c.scan()  # the next holder: the change applies before its tray is made
        assert c.state().queued_layout == ""
        wait_all_in_review(c, 2)
        assert _locations(c) == [
            TrayLocation(COLLECTION, 1, "a", 1, 4),
            TrayLocation(COLLECTION, 2, "a", 1, 4),
        ]
        wait_until(c, lambda: c.state().box == 2 and c.state().section == "a")
        assert c.state().queued_layout == ""
    finally:
        gate.set()
        c.shutdown()


def test_next_section_during_enhancement_applies_from_the_next_holder_and_repair_carries_on(
    tmp_path, sweep600_dir, monkeypatch
):
    release = gate_enhancement(monkeypatch)
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        release.clear()
        c.scan()
        wait_until(c, lambda: _trays(c) and _trays(c)[0].stage is TrayStage.ENHANCING)
        wait_until(c, lambda: c.state().can_scan)
        c.finish_box(False)
        assert c.state().queued_layout == "Section b"
        assert _where(c) == (1, "a")
        c.scan()  # holder 1 is still being repaired
        wait_until(c, lambda: len(_trays(c)) == 2)
        assert _where(c) == (1, "b")
        assert _locations(c) == [
            TrayLocation(COLLECTION, 1, "a", 1, 4),
            TrayLocation(COLLECTION, 1, "b", 1, 4),
        ]
        release.set()
        wait_all_in_review(c, 2)  # holder 1's repair finished after the change; nothing dropped
        assert _locations(c)[0] == TrayLocation(COLLECTION, 1, "a", 1, 4)
    finally:
        release.set()
        c.shutdown()


def test_cancel_before_the_next_scan_press_leaves_everything_as_before(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        gate.clear()
        c.scan()
        _scanning(c)
        c.finish_box()
        assert c.state().queued_layout == "Box 2"
        c.cancel_queued_layout()
        assert c.state().queued_layout == ""
        gate.set()
        wait_all_in_review(c, 1)
        c.scan()
        wait_all_in_review(c, 2)
        assert _where(c) == (1, "a")
        assert _locations(c)[1] == TrayLocation(COLLECTION, 1, "a", 5, 4)
        assert c.state().box == 1
    finally:
        gate.set()
        c.shutdown()


def test_cancel_after_the_press_changes_nothing(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        gate.clear()
        c.scan()
        _scanning(c)
        c.finish_box(False)
        gate.set()
        wait_all_in_review(c, 1)
        gate.clear()
        c.scan()  # takes the change
        c.cancel_queued_layout()  # too late: that holder was pressed into section b
        gate.set()
        wait_all_in_review(c, 2)
        assert _locations(c)[1] == TrayLocation(COLLECTION, 1, "b", 1, 4)
    finally:
        gate.set()
        c.shutdown()


def test_a_second_press_replaces_the_queued_change_and_never_stacks(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        gate.clear()
        c.scan()
        _scanning(c)
        c.finish_box()
        c.finish_box()  # a double press is still one box
        assert c.state().queued_layout == "Box 2"
        c.finish_box(False)  # a change of mind replaces it
        assert c.state().queued_layout == "Section b"
        gate.set()
        wait_all_in_review(c, 1)
        c.scan()
        wait_all_in_review(c, 2)
        assert _where(c) == (1, "b")
    finally:
        gate.set()
        c.shutdown()


def test_an_export_job_carries_on_and_the_change_waits_for_the_next_holder(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    gate, finished = threading.Event(), threading.Event()
    try:
        _new(c, tmp_path / "b")
        c.scan()
        wait_all_in_review(c, 1)
        c._run(lambda: (gate.wait(20), finished.set()), "stand-in export", pool=c._jobs)
        wait_until(c, lambda: not c.state().can_finish_box)
        c.finish_box()
        assert c.state().queued_layout == "Box 2"
        assert _where(c) == (1, "a")
        c.scan()
        wait_all_in_review(c, 2)
        assert _locations(c)[1] == TrayLocation(COLLECTION, 2, "a", 1, 4)
        assert not finished.is_set()  # the export is still running, untouched
        gate.set()
        assert finished.wait(10)
    finally:
        gate.set()
        c.shutdown()


def test_the_holder_move_refusal_stays(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        c._set(_holder_busy=True)
        c.finish_box()
        assert "Wait for the eject/load to finish" in c._banner.message
        assert c.state().queued_layout == ""
        assert c._queued_layout is None
    finally:
        c._set(_holder_busy=False)
        c.shutdown()


def test_next_section_after_the_last_is_refused_at_once(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b", section="f")
        gate.clear()
        c.scan()
        _scanning(c)
        c.finish_box(False)
        assert "last section" in c._banner.message
        assert c.state().queued_layout == ""
        c.finish_box()
        assert c.state().queued_layout == "Box 2"
    finally:
        gate.set()
        c.shutdown()


def test_closing_keeps_the_queue_with_the_batch_and_changes_no_section(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    try:
        path = tmp_path / "b"
        _new(c, path)
        gate.clear()
        c.scan()
        _scanning(c)
        c.finish_box()
        gate.set()
        wait_all_in_review(c, 1)
        c.close_batch()
        wait_until(c, lambda: c.state().batch_name is None)
        assert c._queued_layout is None  # this window no longer holds it ...
        assert c.state().queued_layout == ""
        with BatchStore.open(path, readonly=True) as saved:
            assert (saved.snapshot().box, saved.snapshot().section) == (1, "a")
            assert saved.snapshot().queued_layout == "box"  # ... the batch does
        c.open_batch(path)
        wait_until(c, lambda: c.state().can_scan)
        assert c.state().queued_layout == "Box 2"
    finally:
        gate.set()
        c.shutdown()


def test_a_failed_apply_starts_no_scan_and_keeps_the_change(tmp_path, sweep600_dir, monkeypatch):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        gate.clear()
        c.scan()
        _scanning(c)
        c.finish_box()
        gate.set()
        wait_all_in_review(c, 1)
        store = c._session.store
        write = store._write

        def failed_write(_manifest):
            raise OSError("disk full")

        monkeypatch.setattr(store, "_write", failed_write)
        c.scan()
        wait_until(c, lambda: c.state().banner is not None)
        assert "disk full" in c.state().banner.message
        monkeypatch.setattr(store, "_write", write)
        wait_until(c, lambda: c.state().queued_layout == "Box 2")
        assert len(_trays(c)) == 1  # no holder was scanned into the old box
        assert _where(c) == (1, "a")
        wait_until(c, lambda: c.state().can_scan)
        c.scan()
        wait_all_in_review(c, 2)
        assert _locations(c)[1] == TrayLocation(COLLECTION, 2, "a", 1, 4)
    finally:
        gate.set()
        c.shutdown()


def test_load_and_scan_picks_up_the_queued_change(tmp_path, sweep600_dir, monkeypatch):
    from test_app_load_and_scan import LoadScanner

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    release = gate_enhancement(monkeypatch)
    scanner = LoadScanner(sweep600_dir)
    c = Controller(lambda _dpi: scanner, next_strip=True, load_and_scan=True)
    try:
        c.new_batch(tmp_path / "b", "Rome", "", None, 600, collection=COLLECTION)
        wait_until(c, lambda: c.state().collection == COLLECTION)
        c.load_next_holder()
        wait_until(c, lambda: c.state().holder_latch_text == "Holder: latched")
        wait_until(c, lambda: not c.state().holder_busy)
        release.clear()
        for holder in (1, 2):
            c.eject_holder()
            wait_until(c, lambda: c.state().holder_latch_text == "Holder: released")
            wait_until(c, lambda: c.state().can_load_and_scan)
            if holder == 2:
                assert _trays(c)[0].stage is TrayStage.ENHANCING
                c.finish_box()
                assert c.state().queued_layout == "Box 2"
            c.load_and_scan()
            wait_until(c, lambda h=holder: len(_trays(c)) == h)
            wait_until(c, lambda: c.state().load_scan_phase == "idle")
        assert c.state().queued_layout == ""
        assert _locations(c) == [
            TrayLocation(COLLECTION, 1, "a", 1, 4),
            TrayLocation(COLLECTION, 2, "a", 1, 4),
        ]
        release.set()
        wait_all_in_review(c, 2)
    finally:
        release.set()
        c.shutdown()
