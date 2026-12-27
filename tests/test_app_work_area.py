"""Creating a quick-path batch (cleaned by Finish collection) through the controller.

Its working scans go in the collection folder's working-scans subfolder (owner, 2026-12-25).
"""

import pytest

from controller_helpers import make_controller, wait_until
from opticfilm_linux.app import work_area

FOLDER = "jul-81-bergen"


@pytest.fixture
def c(sweep600_dir):
    controller = make_controller(sweep600_dir)
    yield controller
    controller.shutdown()


def _create(c, base, **kwargs):
    work = base / FOLDER / "working-scans"
    ticket = c.new_batch(work, FOLDER, "", None, 600, work_area=True, library=base, **kwargs)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    return c.state()


def test_a_quick_batch_is_marked_as_one_and_lives_in_the_subfolder(c, tmp_path):
    (tmp_path / "library").mkdir()
    state = _create(c, tmp_path / "library")
    assert state.batch_dir == tmp_path / "library" / FOLDER / "working-scans"
    assert c._session.store.snapshot().work_area


def test_a_second_batch_of_an_unfinished_collection_is_refused(c, tmp_path):
    """Changed: the app's work area gave it a folder "-2"; one subfolder per collection now."""
    base = tmp_path / "library"
    (base / FOLDER / "working-scans").mkdir(parents=True)
    (base / FOLDER / "working-scans" / "batch.json").write_text("{}")  # not finished yet
    state = _create(c, base)
    assert state.batch_dir is None
    assert "already holds a batch that is not finished" in state.banner.message


def test_an_unsafe_place_creates_nothing_and_says_why(c, tmp_path, monkeypatch):
    monkeypatch.setattr(work_area, "place_problem", lambda path: f"{path} is kept in memory.")
    (tmp_path / "library").mkdir()
    state = _create(c, tmp_path / "library")
    assert state.batch_dir is None
    assert "kept in memory" in state.banner.message
    assert not (tmp_path / "library" / FOLDER).exists()


def test_an_ordinary_create_is_unchanged(c, tmp_path):
    ticket = c.new_batch(tmp_path / "b", "b", "", None, 600)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert not c._session.store.snapshot().work_area
