"""Creating a batch in the app's work area through the controller."""

import pytest

from controller_helpers import make_controller, wait_until
from opticfilm_linux.app import work_area


@pytest.fixture
def c(sweep600_dir):
    controller = make_controller(sweep600_dir)
    yield controller
    controller.shutdown()


def _create(c, root, name="jul-81-bergen", **kwargs):
    ticket = c.new_batch(root / name, name, "", None, 600, work_area=True, **kwargs)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    return c.state()


def test_a_work_area_batch_is_marked_as_one(c, tmp_path):
    state = _create(c, tmp_path / "work")
    assert state.batch_dir == tmp_path / "work" / "jul-81-bergen"
    assert c._session.store.snapshot().work_area


def test_a_second_batch_of_the_same_collection_gets_its_own_folder(c, tmp_path):
    root = tmp_path / "work"
    (root / "jul-81-bergen").mkdir(parents=True)  # an earlier batch, not finished yet
    state = _create(c, root)
    assert state.batch_dir == root / "jul-81-bergen-2"
    assert c._session.store.snapshot().name == "jul-81-bergen"


def test_an_unsafe_place_creates_nothing_and_says_why(c, tmp_path, monkeypatch):
    monkeypatch.setattr(work_area, "place_problem", lambda path: f"{path} is kept in memory.")
    state = _create(c, tmp_path / "work")
    assert state.batch_dir is None
    assert "kept in memory" in state.banner.message
    assert not (tmp_path / "work").exists()


def test_an_ordinary_create_is_unchanged(c, tmp_path):
    ticket = c.new_batch(tmp_path / "b", "b", "", None, 600)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert not c._session.store.snapshot().work_area
