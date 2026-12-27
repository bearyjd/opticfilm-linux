"""A queued Finish box or Next section is kept with the batch, never queued invalid, and never
lets Load & scan move a holder it could not scan.

Review of PR #189: a queue held only in memory was lost on quit or close, and the next holder was
then filed in the old box without a word.
"""

import json
import threading
import time

from controller_helpers import gate_enhancement, make_controller, wait_all_in_review, wait_until
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.batch.model import TrayLocation, TrayStage
from test_app_load_and_scan import LoadScanner
from test_queued_finish_box import (
    COLLECTION,
    _held_scan,
    _locations,
    _new,
    _scanning,
    _trays,
    _where,
)


def _stored(path):
    return json.loads((path / "batch.json").read_text()).get("queued_layout")


def _queue_during_a_scan(c, gate, path, next_box=True, **kwargs):
    """A new batch at ``path`` with one holder in review and a change queued during its scan."""
    _new(c, path, **kwargs)
    gate.clear()
    c.scan()
    _scanning(c)
    c.finish_box(next_box)
    gate.set()
    wait_all_in_review(c, 1)


def test_a_queued_change_survives_closing_and_shows_again_on_reopen(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    path = tmp_path / "b"
    try:
        _queue_during_a_scan(c, gate, path)
        wait_until(c, lambda: _stored(path) == "box")
        c.close_batch()
        wait_until(c, lambda: c.state().batch_name is None)
        assert c.state().queued_layout == ""
        assert _stored(path) == "box"
        c.open_batch(path)
        wait_until(c, lambda: c.state().can_scan)
        assert c.state().queued_layout == "Box 2"
        c.scan()  # the next holder goes to box 2, as the owner asked
        wait_all_in_review(c, 2)
        assert _locations(c)[1] == TrayLocation(COLLECTION, 2, "a", 1, 4)
        assert _stored(path) is None  # applied, so no longer kept
        assert c.state().queued_layout == ""
    finally:
        gate.set()
        c.shutdown()


def test_a_queued_change_survives_quitting(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    path = tmp_path / "b"
    try:
        _queue_during_a_scan(c, gate, path, next_box=False)
    finally:
        gate.set()
        c.shutdown()  # quit at once: the press was already kept
    assert _stored(path) == "section"
    d = make_controller(sweep600_dir)
    try:
        d.open_batch(path)
        wait_until(d, lambda: d.state().can_scan)
        assert d.state().queued_layout == "Section b"
        d.cancel_queued_layout()
        wait_until(d, lambda: _stored(path) is None)
        assert d.state().queued_layout == ""
    finally:
        d.shutdown()


def test_another_batch_never_shows_the_queued_change(tmp_path, sweep600_dir):
    c, gate = _held_scan(sweep600_dir)
    first = tmp_path / "first"
    try:
        _queue_during_a_scan(c, gate, first)
        wait_until(c, lambda: _stored(first) == "box")
        c.new_batch(tmp_path / "second", "Paris", "", None, 600, collection=COLLECTION)
        wait_until(c, lambda: c.state().batch_name == "Paris" and c.state().can_scan)
        assert c.state().queued_layout == ""
        assert c._queued_layout is None
        c.scan()
        wait_all_in_review(c, 1)
        assert _locations(c) == [TrayLocation(COLLECTION, 1, "a", 1, 4)]
        c.open_batch(first)
        wait_until(c, lambda: c.state().batch_name == "Rome" and c.state().can_scan)
        assert c.state().queued_layout == "Box 2"
    finally:
        gate.set()
        c.shutdown()


def test_a_change_that_cannot_be_kept_says_so_at_once(tmp_path, sweep600_dir, monkeypatch):
    c, gate = _held_scan(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        gate.clear()
        c.scan()
        _scanning(c)
        store = c._session.store
        write = store._write

        def failed_write(manifest):
            if manifest.queued_layout:
                raise OSError("disk full")
            write(manifest)

        monkeypatch.setattr(store, "_write", failed_write)
        c.finish_box()
        wait_until(c, lambda: c.state().banner is not None)
        message = c.state().banner.message
        assert "could not be saved" in message and "disk full" in message
        assert "clos" in message  # it tells the owner closing would lose it
        assert c.state().queued_layout == "Box 2"  # still queued for this session
    finally:
        gate.set()
        c.shutdown()


def test_a_second_press_before_the_header_refreshes_never_queues_an_invalid_change(
    tmp_path, sweep600_dir
):
    c, gate = _held_scan(sweep600_dir)
    hold = threading.Event()
    try:
        _queue_during_a_scan(c, gate, tmp_path / "b", next_box=False, section="e")
        assert c.state().queued_layout == "Section f"
        c._run(lambda: hold.wait(20), "stand-in edit")  # the writer is busy for a moment
        c.scan()  # takes the change; it is written when the writer gets to it
        c.finish_box(False)
        assert c._queued_layout is None  # not queued against the old section
        assert c.state().queued_layout == ""
        hold.set()
        deadline = time.monotonic() + 20
        while _where(c) != (1, "f") or c._layout_in_flight is not None:
            assert time.monotonic() < deadline  # no tick: the header still shows section e
            time.sleep(0.01)
        assert c.state().section == "e"
        c.finish_box(False)
        assert c._queued_layout is None
        assert "last section" in c._banner.message
        c.finish_box(True)  # a change that can apply is still taken
        assert c.state().queued_layout == "Box 2"
    finally:
        hold.set()
        gate.set()
        c.shutdown()


def test_a_queued_change_that_cannot_be_placed_still_shows_cancel(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    path = tmp_path / "b"
    try:
        _new(c, path, section="f")
        c.close_batch()
        wait_until(c, lambda: c.state().batch_name is None)
        data = json.loads((path / "batch.json").read_text())
        (path / "batch.json").write_text(json.dumps({**data, "queued_layout": "section"}))
        c.open_batch(path)
        wait_until(c, lambda: c.state().can_scan)
        assert c.state().queued_layout != ""  # the row, and its Cancel, are shown
        c.scan()
        wait_until(c, lambda: c.state().banner is not None)
        assert "last section" in c.state().banner.message
        assert _trays(c) == ()
        c.cancel_queued_layout()
        wait_until(c, lambda: c.state().queued_layout == "" and c.state().can_scan)
        c.scan()
        wait_all_in_review(c, 1)
        assert _locations(c) == [TrayLocation(COLLECTION, 1, "f", 1, 4)]
    finally:
        c.shutdown()


def test_load_and_scan_checks_the_queued_change_before_moving_the_holder(
    tmp_path, sweep600_dir, monkeypatch
):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    release = gate_enhancement(monkeypatch)
    scanner = LoadScanner(sweep600_dir)
    c = Controller(lambda _dpi: scanner, next_strip=True, load_and_scan=True)
    try:
        c.new_batch(tmp_path / "b", "Rome", "", None, 600, collection=COLLECTION)
        wait_until(c, lambda: c.state().collection == COLLECTION)
        c.load_next_holder()
        wait_until(c, lambda: c.state().can_scan and not c.state().holder_busy)
        c.scan()
        wait_all_in_review(c, 1)
        release.clear()
        c.rescan(1)  # its repair is not back yet: the section must not close under it
        wait_until(c, lambda: _trays(c)[0].stage is TrayStage.ENHANCING)
        wait_until(c, lambda: not c.state().scan_pending)
        c.finish_box()
        assert c.state().queued_layout == "Box 2"
        c.eject_holder()
        wait_until(c, lambda: c.state().can_load_and_scan)
        scanner.calls.clear()
        c.load_and_scan()
        assert "re-scan of tray 1" in c._banner.message  # refused at the press ...
        time.sleep(0.3)
        assert scanner.calls == []  # ... so the holder never moved
        assert c.state().queued_layout == "Box 2"  # still queued, still cancellable
        release.set()
        wait_all_in_review(c, 1)
        wait_until(c, lambda: c.state().can_load_and_scan)
        c.load_and_scan()
        wait_until(c, lambda: len(_trays(c)) == 2)
        assert _locations(c)[1] == TrayLocation(COLLECTION, 2, "a", 1, 4)
        wait_all_in_review(c, 2)
    finally:
        release.set()
        c.shutdown()


def test_a_rescan_never_takes_the_queued_change(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    gate = threading.Event()
    try:
        _new(c, tmp_path / "b")
        c.scan()
        wait_all_in_review(c, 1)
        c._run(lambda: gate.wait(20), "stand-in export", pool=c._jobs)
        wait_until(c, lambda: not c.state().can_finish_box)
        c.finish_box()
        assert c.state().queued_layout == "Box 2"
        c.rescan(1)
        wait_until(c, lambda: _trays(c)[0].sweep_version == 2)
        wait_all_in_review(c, 1)
        assert _where(c) == (1, "a")
        assert _locations(c) == [TrayLocation(COLLECTION, 1, "a", 1, 4)]
        assert c.state().queued_layout == "Box 2"  # it waits for a new holder
    finally:
        gate.set()
        c.shutdown()


def test_a_refresh_read_before_the_change_is_not_published(tmp_path, sweep600_dir, monkeypatch):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        c.scan()
        wait_all_in_review(c, 1)
        session = c._session
        store, runner = session.store, session.runner
        real = store.snapshot

        def read_then_apply():
            old = real()  # this refresh read the manifest before the queued change was written
            monkeypatch.setattr(store, "snapshot", real)
            c._apply_queued_layout(runner, True)
            return old

        c._refresher.submit(lambda: None).result(10)  # no refresh of its own is running
        before = c.state()
        monkeypatch.setattr(store, "snapshot", read_then_apply)
        c._rebuild()
        assert _where(c) == (2, "a")
        assert c.state() is before  # the stale box 1 layout was dropped, not published
    finally:
        c.shutdown()


def test_a_dropped_scan_preserves_the_queued_change(tmp_path, sweep600_dir, monkeypatch):
    c, gate = _held_scan(sweep600_dir)
    try:
        _queue_during_a_scan(c, gate, tmp_path / "b", next_box=False)
        wait_until(c, lambda: c.state().can_scan)
        with monkeypatch.context() as patch:
            patch.setattr(c, "_run_writer", lambda *args, **kwargs: None)
            c.scan()
        wait_until(c, lambda: c.state().queued_layout == "Section b")
        assert _where(c) == (1, "a")
        c.scan()
        wait_all_in_review(c, 2)
        assert _where(c) == (1, "b")
    finally:
        gate.set()
        c.shutdown()
