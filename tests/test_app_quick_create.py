"""Creating a quick-path batch through the controller: one folder, working scans inside it.

The owner, 2026-12-25: "export should be in the main folder. the rest of the data should just
exist during the scan. do it all in a sub-folder". Every name here is invented.
"""

from pathlib import Path

import pytest

from controller_helpers import make_controller, scan_when_ready, wait_all_in_review, wait_until
from opticfilm_linux.app import places, quick_batch
from opticfilm_linux.batch import export
from opticfilm_linux.batch.review import accept_all

FOLDER = "jul-81-bergen"


@pytest.fixture(autouse=True)
def _pytest_folders_count_as_kept(monkeypatch):
    """pytest's folders may be on tmpfs, which the real check refuses."""
    monkeypatch.setattr(places, "mounts", lambda: "")


@pytest.fixture
def c(sweep600_dir):
    controller = make_controller(sweep600_dir)
    yield controller
    controller.shutdown()


@pytest.fixture
def base(tmp_path) -> Path:
    path = tmp_path / "library"
    path.mkdir()
    return path


def _create(c, base, folder=FOLDER):
    plan = quick_batch.plan_batch(base, folder, box_folders=False)
    ticket = c.new_batch(
        plan.batch_dir, folder, "", None, 600, export_dir=str(plan.export_dir), library=base
    )
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    return c.state()


def test_the_batch_lives_in_the_collection_folders_subfolder(c, base):
    state = _create(c, base)
    assert state.batch_dir == base / FOLDER / "working-scans"
    manifest = c._session.store.snapshot()
    assert manifest.defaults.export_dir == str(base / FOLDER)
    assert sorted(p.name for p in (base / FOLDER).iterdir()) == ["working-scans"]


def test_jpegs_go_beside_the_subfolder_and_previews_stay_in_it(c, base):
    """The export check accepts a batch inside its own export folder (not the other way)."""
    _create(c, base)
    scan_when_ready(c)
    wait_all_in_review(c, 1)
    store = c._session.store
    accept_all(store)
    export.export_batch(store, base / FOLDER, "jpeg")
    jpegs = sorted(p.name for p in (base / FOLDER).glob("*.jpg"))
    assert jpegs and all(p.parent == base / FOLDER for p in (base / FOLDER).glob("*.jpg"))
    previews = list((base / FOLDER / "working-scans").rglob("previews/*.jpg"))
    assert previews, "previews are written inside the working-scans subfolder"
    # the folder note's count: the previews are never counted as the owner's pictures
    assert quick_batch._count(base / FOLDER) == (len(jpegs), len(jpegs), False)


def test_a_second_batch_into_an_unfinished_collection_folder_is_refused(c, base):
    _create(c, base)
    c.close_batch()
    wait_until(c, lambda: c.state().batch_dir is None)
    state = _create(c, base)
    assert state.batch_dir is None
    assert "already holds a batch that is not finished" in state.banner.message


def test_a_base_directory_gone_at_create_creates_nothing(c, tmp_path):
    base = tmp_path / "drive" / "slides"  # an unplugged drive leaves the mount point empty
    state = _create(c, base)
    assert state.batch_dir is None
    assert "is not there" in state.banner.message
    assert not base.exists()


def test_photo_managers_are_told_to_skip_the_subfolder(c, base):
    """.nomedia (GNOME LocalSearch, Nextcloud Memories) and .ppignore (PhotoPrism), written at
    create, before any preview exists; the folder itself keeps its plain, visible name."""
    _create(c, base)
    work = base / FOLDER / "working-scans"
    assert (work / ".nomedia").read_bytes() == b""
    assert (work / ".ppignore").read_text() == "*\n"


def test_an_ordinary_create_gets_no_markers(c, tmp_path):
    ticket = c.new_batch(tmp_path / "b", "b", "", None, 600)
    wait_until(c, lambda: c.state().lifecycle_finished >= ticket)
    assert not (tmp_path / "b" / ".nomedia").exists()
