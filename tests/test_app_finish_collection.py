"""Finish collection through the controller: check first, then remove only on the owner's go."""

import dataclasses

import pytest

from controller_helpers import make_controller, wait_until
from opticfilm_linux.app.finish_text import finish_text
from opticfilm_linux.batch import export, finish
from opticfilm_linux.batch.cleanup_state import CleanupPolicyRefused
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.scanner import interrupted
from test_work_area_finish import ready_collection


@pytest.fixture
def opened(tmp_path, monkeypatch, sweep600_dir):
    with ready_collection(tmp_path, monkeypatch) as (_store, path):
        pass
    directory = tmp_path / "work" / "trip"
    c = make_controller(sweep600_dir)
    ticket = c.open_batch(directory)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert c.state().batch_name == "trip"
    c._go_pause = 0.0  # the pause after a check is shown has its own tests below
    yield c, directory, path
    c.shutdown()


def _check(c):
    with c._lock:
        before = c._finish_token
    c.request_finish_collection()

    def shown():  # this check's answer, never the earlier one still published
        view = c.state().finish
        return view is not None and view.token > before and not view.checking

    wait_until(c, shown)
    return c.state().finish


def _go(c):
    """The Finish button: the go names the check on screen."""
    view = c.state().finish
    c.confirm_finish_collection(view.token if view is not None else 0)


def _sweeps(directory):
    return sorted(p.name for p in directory.rglob("sweep-*"))


def test_the_state_says_the_batch_is_a_work_area_and_not_finished(opened):
    c, _, _ = opened
    assert c.state().work_area and not c.state().finished


def test_checking_removes_nothing_and_finishing_removes_the_working_scans(opened):
    c, directory, path = opened
    before = _sweeps(directory)
    view = _check(c)
    assert view.problems == () and view.freed is None
    assert _sweeps(directory) == before  # a check alone deletes nothing
    _go(c)
    wait_until(c, lambda: c.state().finish.freed is not None)
    assert c.state().finish.freed > 0 and c.state().finish.kept == ()
    assert _sweeps(directory) == []
    assert path.is_file() and (directory / "batch.json").is_file()
    wait_until(c, lambda: c.state().finished)


def test_finishing_without_a_check_does_nothing(opened):
    c, directory, _ = opened
    before = _sweeps(directory)
    _go(c)
    wait_until(c, lambda: c.state().banner is not None)
    assert _sweeps(directory) == before and not c.state().finished


def test_an_undecided_slide_keeps_everything_and_says_why(opened):
    c, directory, _ = opened
    store = c._session.store
    store.update(
        lambda m: dataclasses.replace(
            m,
            trays=tuple(
                dataclasses.replace(
                    t,
                    slides=tuple(
                        dataclasses.replace(s, owner_decided=False) if s.position == 2 else s
                        for s in t.slides
                    ),
                )
                for t in m.trays
            ),
        )
    )
    before = _sweeps(directory)
    view = _check(c)
    assert any("has not been looked at yet" in p for p in view.problems)
    _go(c)  # the dialog offers no button, but a stray call must be safe
    wait_until(c, lambda: c._long_jobs == 0)
    assert _sweeps(directory) == before and not c.state().finished


def test_an_interrupted_scan_keeps_everything(opened, monkeypatch):
    c, directory, _ = opened
    monkeypatch.setattr(interrupted, "is_pending", lambda: True)
    view = _check(c)
    assert finish.SCANNER_CUT_OFF in view.problems
    before = _sweeps(directory)
    _go(c)
    wait_until(c, lambda: c._long_jobs == 0)
    assert _sweeps(directory) == before


def test_a_finished_collection_refuses_to_scan(opened):
    c, _, _ = opened
    _check(c)
    _go(c)
    wait_until(c, lambda: c.state().finished)
    c.dismiss_finish_collection()
    wait_until(c, lambda: c.state().finish is None)
    assert not c.state().can_scan


def test_an_ordinary_batch_is_not_offered_finishing(tmp_path, sweep600_dir):
    with BatchStore.create(tmp_path / "b", name="b"):
        pass
    c = make_controller(sweep600_dir)
    try:
        ticket = c.open_batch(tmp_path / "b")
        wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
        assert not c.state().work_area
        assert _check(c).problems == (finish.NOT_WORK_AREA,)
    finally:
        c.shutdown()


def test_scans_left_by_an_earlier_finish_can_be_removed_from_the_app(opened, monkeypatch):
    c, directory, _ = opened
    real = export.cleanup_raw

    def refuse(*_args, **_kwargs):
        raise CleanupPolicyRefused("the disk could not be read")

    monkeypatch.setattr(export, "cleanup_raw", refuse)
    _check(c)
    _go(c)
    wait_until(c, lambda: c.state().finish.freed is not None)
    assert c.state().finish.kept
    wait_until(c, lambda: c.state().finished and c.state().finish_left)
    monkeypatch.setattr(export, "cleanup_raw", real)
    c.dismiss_finish_collection()
    view = _check(c)
    assert view.remaining and view.problems == ()
    _go(c)
    # the job's result, not only the mark: raw_removed is written before the folders go
    wait_until(c, lambda: c.state().finish.freed is not None and not c.state().finish_left)
    assert _sweeps(directory) == []


def test_the_check_names_the_rejected_slides(opened):
    c, _, _ = opened
    assert _check(c).rejected == ((1, 2),)


# --- review of #183: the go is tied to the check on screen ---


def _reject(c, position):
    store = c._session.store
    tray = store.snapshot().trays[0]
    slides = tuple(
        dataclasses.replace(s, status=finish.SlideStatus.PENDING, owner_decided=True)
        if s.position == position
        else s
        for s in tray.slides
    )
    store.update_tray(1, slides=slides)


def test_a_new_check_clears_the_old_answer_at_once(opened):
    c, _, _ = opened
    first = _check(c)
    c.request_finish_collection()
    view = c._finish  # set at once, before the next published state
    assert view.checking and view.token > first.token  # no old "ready" while checking
    wait_until(c, lambda: not c.state().finish.checking)


def test_a_check_whose_dialog_was_closed_is_dropped(opened, monkeypatch):
    c, directory, _ = opened
    release = finish.finish_problems
    gate = __import__("threading").Event()

    def slow(*args, **kwargs):
        assert gate.wait(30)
        return release(*args, **kwargs)

    monkeypatch.setattr(finish, "finish_problems", slow)
    c.request_finish_collection()
    c.dismiss_finish_collection()  # Cancel while "Checking…"
    gate.set()
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert c.state().finish is None  # the late answer never shows


def test_the_reviewed_window_scenario_deletes_nothing_it_did_not_show(opened):
    """Open Finish, Cancel, reject a slide, open again: the go must not use the old check."""
    c, directory, _ = opened
    old = _check(c)
    c.dismiss_finish_collection()
    _reject(c, 1)
    c.request_finish_collection()
    c.confirm_finish_collection(old.token)  # the old button's go
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert _sweeps(directory) != [] and not c.state().finished


def test_a_change_between_check_and_go_shows_a_fresh_check(opened):
    c, directory, _ = opened
    view = _check(c)
    before = _sweeps(directory)
    _reject(c, 1)  # after the owner read the check
    _go(c)
    wait_until(c, lambda: c.state().finish is not None and c.state().finish.changed)
    fresh = c.state().finish
    # a newly shown check is a new check: the old go can never approve it (review of 4c72d87)
    assert (1, 1) in fresh.rejected and fresh.token != view.token
    assert _sweeps(directory) == before and not c.state().finished
    c.confirm_finish_collection(view.token)  # the second half of a double click
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert _sweeps(directory) == before and not c.state().finished


def test_a_double_go_never_approves_a_text_nobody_read(opened):
    """The go right after a check is shown is too soon to have read it: it does nothing."""
    c, directory, _ = opened
    c._go_pause = 30.0
    view = _check(c)
    before = _sweeps(directory)
    c.confirm_finish_collection(view.token)
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert _sweeps(directory) == before and not c.state().finished
    assert c.state().finish.token == view.token and c.state().finish.freed is None
    c._go_pause = 0.0  # read now: the same go is accepted
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c.state().finish.freed is not None)
    assert _sweeps(directory) == []


def test_a_go_while_the_check_is_still_running_does_nothing(opened, monkeypatch):
    c, directory, _ = opened
    view = _check(c)
    before = _sweeps(directory)
    with c._lock:
        c._finish = dataclasses.replace(view, checking=True)
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert _sweeps(directory) == before and not c.state().finished


def test_an_unexpected_error_at_the_go_is_shown_as_a_problem(opened, monkeypatch):
    """Review point 3: never an empty view, which would count as ready with no lists."""
    c, directory, _ = opened
    view = _check(c)

    def broken(*_a, **_k):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(finish, "finish_collection", broken)
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c.state().finish is not None and c.state().finish.problems)
    assert "disk gone" in " ".join(c.state().finish.problems)
    assert not c.state().finish.running


def test_opening_another_batch_drops_the_finish_check(opened, tmp_path):
    c, _, _ = opened
    _check(c)
    with BatchStore.create(tmp_path / "other", name="other") as _store:
        pass
    ticket = c.open_batch(tmp_path / "other")
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert c.state().batch_name == "other"
    assert c.state().finish is None and c._finish is None


def test_a_moving_holder_is_a_reason_to_wait(opened):
    c, _, _ = opened
    with c._lock:
        c._holder_busy = True
    try:
        assert c._finish_busy() == finish.HOLDER_MOVING
    finally:
        with c._lock:
            c._holder_busy = False


def test_a_check_with_problems_never_finishes_even_if_fixed_since(opened):
    c, directory, _ = opened
    store = c._session.store
    tray = store.snapshot().trays[0]
    undecided = tuple(dataclasses.replace(s, owner_decided=False) for s in tray.slides)
    store.update_tray(1, slides=undecided)
    view = _check(c)
    assert view.problems
    store.update_tray(1, slides=tray.slides)  # fixed, but not checked again
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert _sweeps(directory) != [] and not c.state().finished


def test_a_running_scan_is_a_reason_to_wait(opened):
    c, _, _ = opened
    with c._lock:
        c._scans_queued += 1
    try:
        assert c._finish_busy() == finish.SCANNING
    finally:
        with c._lock:
            c._scans_queued -= 1


def test_the_busy_reason_is_asked_again_at_the_go(opened, monkeypatch):
    c, directory, _ = opened
    view = _check(c)
    monkeypatch.setattr(interrupted, "is_pending", lambda: True)  # a scan cut off meanwhile
    before = _sweeps(directory)
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c.state().finish is not None and c.state().finish.problems)
    assert finish.SCANNER_CUT_OFF in c.state().finish.problems
    assert _sweeps(directory) == before


def test_the_go_approves_only_the_rescans_shown(opened, monkeypatch):
    c, _, _ = opened
    view = _check(c)
    seen = {}
    real = finish.finish_collection

    def spy(store, **kwargs):
        seen.update(kwargs)
        return real(store, **kwargs)

    monkeypatch.setattr(finish, "finish_collection", spy)
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c.state().finish.freed is not None)
    assert seen["approved"] == dict(view.rescanned)
    assert seen["expected"] == finish.Shown(
        view.rejected, view.rescanned, view.unlooked, view.trays
    )


def test_slides_nobody_looked_at_are_named_in_the_check(opened):
    c, _, _ = opened
    store = c._session.store
    tray = store.snapshot().trays[0]
    slides = tuple(
        dataclasses.replace(s, status=finish.SlideStatus.ACCEPTED, owner_decided=False)
        for s in tray.slides
    )
    store.update_tray(1, slides=slides)
    assert _check(c).unlooked == ((1, 1), (1, 2))  # tray 1, slides 1 and 2


def test_scans_left_by_a_cut_off_removal_are_offered_after_a_restart(
    tmp_path, monkeypatch, sweep600_dir
):
    from test_work_area_finish import ready_collection

    with ready_collection(tmp_path, monkeypatch) as (store, _path):

        def cut(path):
            next(path.iterdir()).unlink()
            raise KeyboardInterrupt

        monkeypatch.setattr(export.shutil, "rmtree", cut)
        with pytest.raises(KeyboardInterrupt):
            finish.finish_collection(store)
        monkeypatch.undo()
    c = make_controller(sweep600_dir)
    c._go_pause = 0.0
    try:
        ticket = c.open_batch(tmp_path / "work" / "trip")
        wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
        assert c.state().finished and c.state().finish_left
        view = _check(c)
        assert view.remaining and view.trays == (1,)
        _go(c)
        wait_until(c, lambda: c.state().finish.freed is not None)
        assert _sweeps(tmp_path / "work" / "trip") == [] and not c.state().finish_left
    finally:
        c.shutdown()


def test_a_refused_check_is_never_a_go_even_when_the_reason_is_gone(opened, monkeypatch):
    """The facts shown are unchanged; only the reason (a cut-off scan) went away."""
    c, directory, _ = opened
    monkeypatch.setattr(interrupted, "is_pending", lambda: True)
    view = _check(c)
    assert view.problems == (finish.SCANNER_CUT_OFF,)
    monkeypatch.setattr(interrupted, "is_pending", lambda: False)  # reset confirmed since
    c.confirm_finish_collection(view.token)
    wait_until(c, lambda: c._long_jobs == 0 and not c._job_futures)
    assert _sweeps(directory) != [] and not c.state().finished


def test_remaining_scans_name_slides_nobody_looked_at_and_still_finish(opened, monkeypatch):
    """Review point 4: the "remaining" dialog names them by holder and slide as well, the go
    compares those exact slides, and pressing it removes what is left."""
    c, directory, _ = opened
    real = export.cleanup_raw
    monkeypatch.setattr(
        export, "cleanup_raw", lambda *_a, **_k: (_ for _ in ()).throw(CleanupPolicyRefused("x"))
    )
    _check(c)
    _go(c)
    wait_until(c, lambda: c.state().finished and c.state().finish_left)
    monkeypatch.setattr(export, "cleanup_raw", real)
    store = c._session.store
    tray = store.snapshot().trays[0]
    store.update_tray(
        1,
        slides=tuple(
            dataclasses.replace(s, owner_decided=False) if s.position == 1 else s
            for s in tray.slides
        ),
    )
    c.dismiss_finish_collection()
    view = _check(c)
    assert view.remaining and view.unlooked == ((1, 1),)
    text = finish_text(c.state())
    assert "nobody has looked at 1 of the slides the app accepted (tray 1: slide 1)" in text
    _go(c)
    wait_until(c, lambda: c.state().finish.freed is not None and not c.state().finish_left)
    assert _sweeps(directory) == []
