import threading
from dataclasses import replace

import pytest

from controller_helpers import make_controller, wait_all_in_review, wait_until
from opticfilm_linux.app import commands
from opticfilm_linux.batch.model import (
    SlideRecord,
    SlideStatus,
    TrayLocation,
    TrayRecord,
    TrayStage,
)
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchError, BatchStore
from opticfilm_linux.scanner.base import ScannerStatus
from opticfilm_linux.scanner.fake import FakeScanner
from opticfilm_linux.scanner.holder_latch import HolderLatch


def _new(c, path, **kwargs):
    c.new_batch(path, "Family", "", None, 600, collection="family", **kwargs)
    wait_until(c, lambda: c.state().batch_name == "Family" and c.state().collection == "family")


def test_finish_section_allocates_fresh_tray_after_reopen(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b", section_size=10)
        wait_until(c, lambda: c.state().can_scan)
        c.scan()
        wait_all_in_review(c, 1)
        before = c._session.store.snapshot().trays[0].location
        wait_until(c, lambda: c.state().can_finish_box)
        c.finish_box(False)
        wait_until(c, lambda: c.state().section == "b")
        assert c.state().selected is None
        c.close_batch()
        wait_until(c, lambda: c.state().batch_name is None)
        c.open_batch(tmp_path / "b")
        wait_until(c, lambda: c.state().can_scan)
        assert c._session.store.snapshot().trays[0].location == before
        c.rescan(1)
        wait_until(c, lambda: c.state().banner is not None)
        assert "closed section" in c.state().banner.message
        assert c._session.store.snapshot().trays[0].sweep_version == 1
        c.scan()
        wait_all_in_review(c, 2)
        assert c._session.store.snapshot().trays[1].location == TrayLocation("family", 1, "b", 1, 4)
        wait_until(c, lambda: c.state().can_finish_box)
        c.finish_box()
        wait_until(c, lambda: c.state().box == 2)
        assert c.state().section == "a"
    finally:
        c.shutdown()


@pytest.mark.parametrize("busy", ["scan", "move", "job", "enhancement"])
def test_finish_refused_during_a_move_and_queued_during_scan_job_or_enhancement(
    tmp_path, sweep600_dir, busy
):
    c = make_controller(sweep600_dir)
    gate = threading.Event()
    try:
        _new(c, tmp_path / "b")
        wait_until(c, lambda: c.state().can_scan)
        before = c._session.store.snapshot()
        if busy == "scan":
            c._set(_scans_queued=1)
        elif busy == "move":
            c._set(_holder_busy=True)
        elif busy == "job":
            c._run(lambda: gate.wait(20), "stand-in", pool=c._jobs)
        else:
            c._set(_updating=frozenset({(1, 1)}))
        c.finish_box(False)
        if busy == "move":
            wait_until(c, lambda: c.state().banner is not None)
            assert c.state().queued_layout == ""
        else:  # queued for the next holder's scan press (one-screen design), written later
            assert c.state().banner is None
            assert c.state().queued_layout == "Section b"
            c._rebuild()
            assert c.state().queued_layout == "Section b" and c.state().can_queue_section
        assert c._session.store.snapshot() == before
        assert not c.state().can_finish_box
    finally:
        gate.set()
        c._set(_scans_queued=0, _holder_busy=False, _updating=frozenset())
        c.shutdown()


def test_finish_readonly_and_closed_runner_rescan_refused(tmp_path, sweep600_dir):
    store = BatchStore.create(tmp_path / "b", "Family", collection="family", section="b")
    tray = TrayRecord(1, TrayStage.REVIEW, location=TrayLocation("family", 1, "a", 1, 4))
    store.update(lambda m: replace(m, trays=(tray,)))
    store.close()
    store = BatchStore.open(tmp_path / "b")
    runner = BatchRunner(store, FakeScanner(sweep600_dir))
    with pytest.raises(BatchError, match="closed section"):
        runner.rescan_tray(1)
    runner.close()
    store.close()
    c = make_controller(sweep600_dir)
    try:
        c.open_batch(tmp_path / "b", readonly=True)
        wait_until(c, lambda: c.state().readonly)
        before = c._session.store.snapshot()
        c.finish_box()
        wait_until(c, lambda: c.state().banner is not None)
        assert c._session.store.snapshot() == before
        assert not c.state().can_finish_box
    finally:
        c.shutdown()


def test_create_replaces_batch_with_atomic_location_settings(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "a")
        c.new_batch(
            tmp_path / "b",
            "Second",
            "",
            None,
            600,
            collection="second",
            box=3,
            section="02",
            section_size=10,
        )
        wait_until(c, lambda: c.state().batch_name == "Second")
        assert (c.state().collection, c.state().box, c.state().section, c.state().section_size) == (
            "second",
            3,
            "02",
            10,
        )
        with BatchStore.open(tmp_path / "a", readonly=True) as old:
            assert old.snapshot().collection == "family"
    finally:
        c.shutdown()


def test_queued_transition_does_not_retarget_new_batch(tmp_path, sweep600_dir):
    c = make_controller(sweep600_dir)
    gate, started = threading.Event(), threading.Event()
    try:
        _new(c, tmp_path / "a")
        c._command.submit(lambda: (started.set(), gate.wait(20)))
        assert started.wait(10)
        c.new_batch(tmp_path / "b", "Second", "", None, 600, collection="second")
        c.finish_box(False)  # belongs to the original session, queued after its replacement
        gate.set()
        wait_until(c, lambda: c.state().batch_name == "Second")
        c._command.submit(lambda: None).result(10)
        c.tick()
        assert (c.state().collection, c.state().box, c.state().section) == ("second", 1, "a")
        with BatchStore.open(tmp_path / "a", readonly=True) as old:
            assert old.snapshot().section == "a"
    finally:
        gate.set()
        c.shutdown()


@pytest.mark.parametrize("next_box", [False, True])
def test_duplicate_queued_finish_advances_once(tmp_path, sweep600_dir, next_box):
    c = make_controller(sweep600_dir)
    gate, started = threading.Event(), threading.Event()
    try:
        _new(c, tmp_path / "b")
        store = c._session.store
        c._command.submit(lambda: (started.set(), gate.wait(20)))
        assert started.wait(10)
        c.finish_box(next_box)
        c.finish_box(next_box)
        gate.set()
        c._command.submit(lambda: None).result(10)
        manifest = store.snapshot()
        assert (manifest.box, manifest.section) == ((2, "a") if next_box else (1, "b"))
        assert c._scans_queued == 0
        assert "section change" in c._banner.message
        c.finish_box(next_box)
        c._command.submit(lambda: None).result(10)
        manifest = store.snapshot()
        assert (manifest.box, manifest.section) == ((3, "a") if next_box else (1, "c"))
        assert c._scans_queued == 0
    finally:
        gate.set()
        c.shutdown()


@pytest.mark.parametrize("readonly", [False, True])
def test_transition_missing_writer_releases_reservation(tmp_path, sweep600_dir, readonly):
    c = make_controller(sweep600_dir)
    try:
        if readonly:
            with BatchStore.create(tmp_path / "b", "Family", collection="family"):
                pass
            c.open_batch(tmp_path / "b", readonly=True)
            wait_until(c, lambda: c.state().readonly)
        c.finish_box(False)
        c._command.submit(lambda: None).result(10)
        assert c._scans_queued == 0
        assert ("read-only" if readonly else "no batch") in c._banner.message
    finally:
        c.shutdown()


def test_transition_submission_failure_releases_reservation(tmp_path, sweep600_dir, monkeypatch):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b")

        def failed_submit(*args, **kwargs):
            raise RuntimeError("executor shut down")

        with monkeypatch.context() as patch:
            patch.setattr(c._command, "submit", failed_submit)
            c.finish_box(False)
        assert c._scans_queued == 0
        c.finish_box(False)
        wait_until(c, lambda: c.state().section == "b")
        assert c._scans_queued == 0
    finally:
        c.shutdown()


@pytest.mark.parametrize("source", ["orientation", "reopened_stale"])
def test_finish_queued_while_reenhancement_runs(tmp_path, sweep600_dir, monkeypatch, source):
    entered, release = threading.Event(), threading.Event()

    def blocked_preview(store, number, position):
        entered.set()
        assert release.wait(20)
        tray = store.snapshot().trays[0]
        store.update_tray(
            number, slides=tuple(replace(s, preview_stale=False) for s in tray.slides)
        )

    monkeypatch.setattr("opticfilm_linux.batch.runner.reenhance_slide", blocked_preview)
    path = tmp_path / "b"
    with BatchStore.create(path, "Family", collection="family") as store:
        slide = SlideRecord(1, SlideStatus.ACCEPTED, preview_stale=source == "reopened_stale")
        tray = TrayRecord(
            1, TrayStage.REVIEW, slides=(slide,), location=TrayLocation("family", 1, "a", 1, 4)
        )
        store.update(lambda m: replace(m, trays=(tray,)))
    c = make_controller(sweep600_dir)
    try:
        c.open_batch(path)
        wait_until(c, lambda: c.state().batch_name == "Family")
        if source == "orientation":
            c.set_batch_orientation(90, False)
        assert entered.wait(10)
        c._command.submit(lambda: None).result(10)  # Future is registered before reading state
        c._rebuild()
        before = c._session.store.snapshot()
        assert not c.state().can_finish_box
        c.finish_box(False)  # queued for the next holder's scan press, not written now
        assert c.state().queued_layout == "Section b"
        assert c._session.store.snapshot() == before
        release.set()
        wait_until(c, lambda: c.state().can_finish_box)
        assert c.state().queued_layout == "Section b"  # the repair's end applies nothing
        assert c._session.store.snapshot().section == "a"
        c.cancel_queued_layout()
        c.finish_box(False)  # idle and nothing queued: at once, as before
        wait_until(c, lambda: c.state().section == "b")
    finally:
        release.set()
        c.shutdown()


@pytest.mark.parametrize("next_box", [False, True])
def test_transition_write_keeps_ui_responsive(tmp_path, sweep600_dir, monkeypatch, next_box):
    c = make_controller(sweep600_dir)
    entered, release, snapshot_started, responsive = (threading.Event() for _ in range(4))
    reader = None
    try:
        path = tmp_path / "b"
        _new(c, path)
        c._refresher.submit(lambda: None).result(10)
        store = c._session.store
        write, snapshot = store._write, store.snapshot

        def blocked_write(manifest):
            entered.set()
            assert release.wait(20)
            write(manifest)

        def blocked_snapshot():
            snapshot_started.set()
            return snapshot()

        def read_ui():
            c.tick()
            if snapshot_started.wait(5) and c.state().batch_name == "Family":
                responsive.set()

        monkeypatch.setattr(store, "_write", blocked_write)
        c.finish_box(next_box)
        assert entered.wait(10)
        c.finish_box(next_box)
        assert "section change" in c._banner.message
        monkeypatch.setattr(store, "snapshot", blocked_snapshot)
        reader = threading.Thread(target=read_ui, daemon=True)
        reader.start()
        assert responsive.wait(2), "manifest persistence blocked the UI controller lock"
        c.eject_holder()
        assert not c._holder_busy
        assert "Wait for the scan" in c._banner.message
        c.close_batch()
        release.set()
        wait_until(c, lambda: c.state().batch_name is None)
        with BatchStore.open(path, readonly=True) as saved:
            manifest = saved.snapshot()
            assert (manifest.box, manifest.section) == ((2, "a") if next_box else (1, "b"))
        assert c._scans_queued == 0
    finally:
        release.set()
        if reader is not None:
            reader.join(10)
        c.shutdown()


def test_transition_write_failure_releases_reservation(tmp_path, sweep600_dir, monkeypatch):
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b")
        store = c._session.store
        write = store._write

        def failed_write(_manifest):
            raise OSError("disk full")

        monkeypatch.setattr(store, "_write", failed_write)
        c.finish_box(False)
        wait_until(c, lambda: c.state().banner is not None)
        assert "disk full" in c.state().banner.message
        assert c._scans_queued == 0
        assert store.snapshot().section == "a"
        monkeypatch.setattr(store, "_write", write)
        c.finish_box(False)
        wait_until(c, lambda: c.state().section == "b")
        assert c._scans_queued == 0
    finally:
        c.shutdown()


@pytest.mark.parametrize("change", ["close", "open", "new"])
def test_transition_refused_while_batch_change_pending(tmp_path, sweep600_dir, monkeypatch, change):
    c = make_controller(sweep600_dir)
    entered, release = threading.Event(), threading.Event()
    try:
        path = tmp_path / "b"
        _new(c, path)
        store = c._session.store
        before = store.snapshot()
        stop_jobs = c._stop_jobs

        def blocked_stop():
            entered.set()
            assert release.wait(20)
            stop_jobs()

        monkeypatch.setattr(c, "_stop_jobs", blocked_stop)
        changes = {
            "close": c.close_batch,
            "open": lambda: c.open_batch(path),
            "new": lambda: c.new_batch(tmp_path / "next", "Next", "", None, 600),
        }
        changes[change]()
        assert entered.wait(10)
        c._rebuild()
        assert not c.state().can_finish_box
        c.finish_box(False)
        assert "Wait for the batch change" in c._banner.message
        assert store.snapshot() == before
        assert c._scans_queued == 0
        assert c._lock.acquire(timeout=1)
        c._lock.release()
        release.set()
        c._command.submit(lambda: None).result(10)
        assert c._lifecycle_pending == 0
    finally:
        release.set()
        c.shutdown()


@pytest.fixture
def selected_tray(tmp_path, sweep600_dir, request):
    """A collection batch with one scanned tray, selected and published."""
    c = make_controller(sweep600_dir)
    try:
        _new(c, tmp_path / "b", section=getattr(request, "param", "a"))
        wait_until(c, lambda: c.state().can_scan)
        c.scan()
        wait_all_in_review(c, 1)
        wait_until(c, lambda: c.state().can_finish_box)
        c.select_tray(1)
        c._rebuild()
        assert c.state().selected == 1
        yield c
    finally:
        c.shutdown()


def _finish_with_refresh(c, monkeypatch, next_box, during_write=lambda: None):
    """Finish, refreshing right after the real advance; what was published, as pairs."""
    published = []
    advance = commands.advance_section

    def publish():
        c._rebuild()
        published.append((c.state().section, c.state().selected))

    def refreshed(store, *, next_box):
        during_write()
        try:
            advance(store, next_box=next_box)
        finally:
            publish()

    monkeypatch.setattr(commands, "advance_section", refreshed)
    c.finish_box(next_box)
    c._command.submit(lambda: None).result(timeout=60)
    publish()
    return published


@pytest.mark.parametrize("click", [False, True], ids=["no click", "click during the write"])
def test_the_new_section_is_never_published_with_the_old_tray(selected_tray, monkeypatch, click):
    c = selected_tray
    during = (lambda: c.select_tray(1)) if click else (lambda: None)
    published = _finish_with_refresh(c, monkeypatch, False, during)
    assert published == [("a", 1), ("b", None)]  # nothing is published until the job ends
    assert c.state().can_finish_box  # the first view of "b" already has its buttons


@pytest.mark.parametrize("selected_tray", ["f"], indirect=True)
def test_a_refused_advance_leaves_the_view_as_it_was(selected_tray, monkeypatch):
    c = selected_tray
    published = _finish_with_refresh(c, monkeypatch, False)  # "f" is the last section
    assert published == [("f", 1), ("f", 1)]
    assert "last section" in c.state().banner.message
    c._rebuild()  # and later refreshes are published again
    c.select_tray(None)
    c._rebuild()
    assert c.state().selected is None


def test_a_tray_clicked_while_the_new_layout_is_committed_is_dropped(selected_tray, monkeypatch):
    c = selected_tray
    commit = c._commit_layout

    def clicked(store):
        c.select_tray(1)
        commit(store)

    monkeypatch.setattr(c, "_commit_layout", clicked)
    published = _finish_with_refresh(c, monkeypatch, False)
    assert ("b", 1) not in published
    assert published[-1] == ("b", None)


@pytest.mark.parametrize("tray", [1, None], ids=["tray selected", "no tray selected"])
def test_a_refresh_begun_before_finish_box_publishes_no_old_section(
    selected_tray, monkeypatch, tray
):
    c = selected_tray
    c._refresher.submit(lambda: None).result(10)  # no refresh from a tick is still running
    c.select_tray(tray)
    c._rebuild()
    read, release = threading.Event(), threading.Event()
    tokens = c._preview_tokens

    def held(session, manifest):  # called after the manifest read
        read.set()
        assert release.wait(20)
        return tokens(session, manifest)

    c._holder_latch, c._latch_invalidated = HolderLatch.LATCHED, False
    fault = (ScannerStatus.ERROR, c._begin_latch_operation())
    monkeypatch.setattr(c, "_poll_status", lambda _session: fault)
    monkeypatch.setattr(c, "_preview_tokens", held)
    stale = threading.Thread(target=c._rebuild)
    stale.start()
    try:
        assert read.wait(10)
        c.finish_box(False)
        c._command.submit(lambda: None).result(60)
        committed = c.state()
    finally:
        release.set()
        stale.join(20)
    assert c.state() is committed  # the old layout is discarded
    assert c._holder_latch is HolderLatch.UNKNOWN  # but its scanner status is applied
    monkeypatch.undo()
    c._rebuild()
    assert (c.state().section, c.state().layout_commit.section) == ("b", "b")
