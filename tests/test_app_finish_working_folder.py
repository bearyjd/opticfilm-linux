"""Finish collection from the app for a quick-path batch: afterwards only the pictures remain.

The batch lives in <collection>/working-scans/. The owner's go removes the raw scans as before;
then the app closes the batch and removes the subfolder, leaving one hidden record.
"""

import pytest

from controller_helpers import make_controller, wait_until
from opticfilm_linux.app.finish_text import finish_text
from opticfilm_linux.batch import working_folder
from test_app_finish_collection import _check, _go
from test_work_area_finish import ready_collection

RECORD = working_folder.RECORD


@pytest.fixture
def opened(tmp_path, monkeypatch, sweep600_dir):
    with ready_collection(tmp_path, monkeypatch, quick=True) as (store, path):
        directory = store.directory
    c = make_controller(sweep600_dir)
    ticket = c.open_batch(directory)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    c._go_pause = 0.0
    yield c, directory, path
    c.shutdown()


def _banner(c) -> str:
    banner = c.state().banner
    return banner.message if banner is not None else ""


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_the_check_says_the_whole_folder_goes(opened):
    c, _, _ = opened
    view = _check(c)
    assert view.problems == () and view.folder
    text = finish_text(c.state())
    assert "working-scans folder" in text and "only the pictures" in text


def test_finishing_closes_the_batch_and_leaves_only_the_pictures(opened):
    c, directory, path = opened
    _check(c)
    _go(c)
    wait_until(c, lambda: c.state().batch_dir is None)
    wait_until(c, lambda: "only the pictures remain" in _banner(c))
    assert _names(directory.parent) == [RECORD, path.name]


def test_a_folder_kept_says_why_and_is_offered_again(opened):
    c, directory, path = opened
    (directory / "notes.txt").write_text("the owner's own")
    _check(c)
    _go(c)
    wait_until(c, lambda: "was kept" in _banner(c))
    assert "notes.txt" in _banner(c)
    assert (directory / "batch.json").is_file() and path.is_file()
    (directory / "notes.txt").unlink()
    ticket = c.open_batch(directory)  # reopened: Finish is offered for what is left
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    wait_until(c, lambda: c.state().finish_left)
    view = _check(c)
    assert view.problems == () and view.remaining
    _go(c)
    wait_until(c, lambda: c.state().batch_dir is None and not directory.exists())
    assert _names(directory.parent) == [RECORD, path.name]


def test_another_batch_opened_before_the_removal_stays_open(opened, tmp_path, monkeypatch):
    """The removal closes only the finished batch, never one opened meanwhile."""
    c, directory, _ = opened
    from opticfilm_linux.batch.store import BatchStore

    BatchStore.create(tmp_path / "other", "other").close()
    calls = []
    real = c._run_lifecycle

    def queued(job, message, created=False):
        if "working-scans" in message:  # the removal: let another batch open first
            calls.append(c.open_batch(tmp_path / "other"))
        return real(job, message, created)

    monkeypatch.setattr(c, "_run_lifecycle", queued)
    _check(c)
    _go(c)
    wait_until(c, lambda: calls and not directory.exists())
    wait_until(c, lambda: c.state().batch_name == "other")


def test_the_removed_batch_is_forgotten_so_the_next_start_does_not_look_for_it(
    tmp_path, monkeypatch, sweep600_dir
):
    from opticfilm_linux.app.prefs import MemoryPrefs, last_writable, recent_batches

    with ready_collection(tmp_path, monkeypatch, quick=True) as (store, _):
        directory = store.directory
    prefs = MemoryPrefs()
    c = make_controller(sweep600_dir, reopen_prefs=lambda: prefs)
    try:
        ticket = c.open_batch(directory)
        wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
        c._go_pause = 0.0
        assert last_writable(prefs) == directory
        _check(c)
        _go(c)
        wait_until(c, lambda: not directory.exists() and c.state().batch_dir is None)
        wait_until(c, lambda: last_writable(prefs) is None)
        assert directory not in [r.path for r in recent_batches(prefs)]
    finally:
        c.shutdown()
