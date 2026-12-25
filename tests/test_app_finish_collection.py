"""Finish collection through the controller: check first, then remove only on the owner's go."""

import dataclasses

import pytest

from controller_helpers import make_controller, wait_until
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
    yield c, directory, path
    c.shutdown()


def _check(c):
    c.request_finish_collection()
    wait_until(c, lambda: c.state().finish is not None)
    return c.state().finish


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
    c.confirm_finish_collection()
    wait_until(c, lambda: c.state().finish.freed is not None)
    assert c.state().finish.freed > 0 and c.state().finish.kept == ()
    assert _sweeps(directory) == []
    assert path.is_file() and (directory / "batch.json").is_file()
    wait_until(c, lambda: c.state().finished)


def test_finishing_without_a_check_does_nothing(opened):
    c, directory, _ = opened
    before = _sweeps(directory)
    c.confirm_finish_collection()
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
    c.confirm_finish_collection()  # the dialog offers no button, but a stray call must be safe
    wait_until(c, lambda: c._long_jobs == 0)
    assert _sweeps(directory) == before and not c.state().finished


def test_an_interrupted_scan_keeps_everything(opened, monkeypatch):
    c, directory, _ = opened
    monkeypatch.setattr(interrupted, "is_pending", lambda: True)
    view = _check(c)
    assert finish.SCANNER_CUT_OFF in view.problems
    before = _sweeps(directory)
    c.confirm_finish_collection()
    wait_until(c, lambda: c._long_jobs == 0)
    assert _sweeps(directory) == before


def test_a_finished_collection_refuses_to_scan(opened):
    c, _, _ = opened
    _check(c)
    c.confirm_finish_collection()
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
    c.confirm_finish_collection()
    wait_until(c, lambda: c.state().finish.freed is not None)
    assert c.state().finish.kept
    wait_until(c, lambda: c.state().finished and c.state().finish_left)
    monkeypatch.setattr(export, "cleanup_raw", real)
    c.dismiss_finish_collection()
    view = _check(c)
    assert view.remaining and view.problems == ()
    c.confirm_finish_collection()
    # the job's result, not only the mark: raw_removed is written before the folders go
    wait_until(c, lambda: c.state().finish.freed is not None and not c.state().finish_left)
    assert _sweeps(directory) == []


def test_the_check_names_the_rejected_slides(opened):
    c, _, _ = opened
    assert _check(c).rejected == ((1, 2),)
