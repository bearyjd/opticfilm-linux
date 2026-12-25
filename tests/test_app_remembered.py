"""The controller publishes what really happened: attaches, a locked open, the filing layout."""

import pytest

from controller_helpers import make_controller, wait_until
from opticfilm_linux.app.state import Attach, LayoutCommit
from opticfilm_linux.batch import store as store_module
from opticfilm_linux.batch.store import BatchLocked, BatchStore


@pytest.fixture
def c(sweep600_dir):
    controller = make_controller(sweep600_dir)
    yield controller
    controller.shutdown()


def _stored(directory, **layout):
    """A batch already on disk, closed again."""
    BatchStore.create(directory, directory.name, **layout).close()
    return directory


def _drain(controller):
    """Wait for the queued commands without reading the state (one FIFO command worker)."""
    controller._command.submit(lambda: None).result(timeout=60)


def _open(controller, directory, readonly=False):
    controller.open_batch(directory, readonly=readonly)
    wait_until(controller, lambda: controller.state().batch_dir == directory)


def _fail(controller, action):
    controller.dismiss_banner()
    action()
    wait_until(controller, lambda: controller.state().banner is not None)


def _new(controller, directory, **layout):
    controller.new_batch(directory, directory.name, "Maine", None, 600, **layout)
    wait_until(controller, lambda: controller.state().layout_commit is not None)


def test_a_writable_open_publishes_the_folder_and_an_attach(c, tmp_path):
    a = _stored(tmp_path / "A")
    _open(c, a)
    state = c.state()
    assert state.attached == (Attach(state.batch_session, a, False),)


def test_a_read_only_open_adds_a_read_only_entry(c, tmp_path):
    a, b = _stored(tmp_path / "A"), _stored(tmp_path / "B")
    _open(c, a)
    _open(c, b, readonly=True)
    assert [(x.path, x.readonly) for x in c.state().attached] == [(a, False), (b, True)]
    first, second = c.state().attached
    assert second.revision > first.revision


def test_a_failed_open_adds_no_entry(c, tmp_path):
    a = _stored(tmp_path / "A")
    _open(c, a)
    _fail(c, lambda: c.open_batch(tmp_path / "missing"))
    wait_until(c, lambda: c.state().batch_dir is None)
    assert [x.path for x in c.state().attached] == [a]
    assert c.state().locked_dir is None


def test_only_the_last_eight_attaches_are_published(c, tmp_path):
    a = _stored(tmp_path / "A")
    for _ in range(10):
        c.open_batch(a, readonly=True)
    _drain(c)
    wait_until(c, lambda: c.state().batch_dir == a)
    revisions = [x.revision for x in c.state().attached]
    assert revisions == list(range(3, 11))


def test_the_facts_are_still_published_after_close(c, tmp_path):
    a = tmp_path / "A"
    _new(c, a, collection="Fam", box=3, section="b", section_size=100)
    expected = LayoutCommit(1, "Fam", "Maine", "b", 100, 3)
    assert c.state().layout_commit == expected
    c.close_batch()
    _drain(c)
    for _ in range(2):  # the close's own snapshot, then a refresh with no batch open
        state = c.state()
        assert state.batch_name is None and state.batch_dir is None
        assert [x.path for x in state.attached] == [a]
        assert state.layout_commit == expected
        c._rebuild()


def test_finish_box_then_close_still_publishes_the_new_box(c, tmp_path):
    _new(c, tmp_path / "A", collection="Fam", box=3, section="c", section_size=100)
    _drain(c)
    c.finish_box(True)  # the state is not read again until after the close
    _drain(c)
    c.close_batch()
    _drain(c)
    assert c.state().batch_name is None
    assert c.state().layout_commit == LayoutCommit(2, "Fam", "Maine", "a", 100, 4)


def test_a_failed_create_publishes_no_commit(c, tmp_path):
    _fail(c, lambda: c.new_batch(tmp_path / "Bad", "Bad", "", "not a date", 600, collection="No"))
    c.close_batch()
    _drain(c)
    assert c.state().layout_commit is None and c.state().attached == ()


def test_a_refused_finish_box_publishes_no_commit(c, tmp_path):
    _new(c, tmp_path / "A", collection="Fam", section="f")
    _drain(c)
    committed = c.state().layout_commit
    c._set(_scans_queued=1)
    c.finish_box(True)  # during a scan it is only queued for the next holder: nothing is written
    assert c.state().queued_layout == "Box 2"
    c.cancel_queued_layout()
    c._set(_scans_queued=0)
    _fail(c, lambda: c.finish_box(False))  # refused by the store: "f" is the last section
    _drain(c)
    c._rebuild()
    assert c.state().layout_commit == committed


def test_a_locked_open_publishes_the_locked_folder(c, tmp_path):
    a, locked = _stored(tmp_path / "A"), _stored(tmp_path / "Locked")
    holder = BatchStore.open(locked)
    try:
        _fail(c, lambda: c.open_batch(locked))
        wait_until(c, lambda: c.state().locked_dir == locked)
        assert c.state().attached == ()
        _open(c, a)  # the next batch change forgets it
        assert c.state().locked_dir is None
    finally:
        holder.close()


@pytest.mark.parametrize("relative", [False, True], ids=["absolute", "relative"])
def test_an_attach_records_where_a_folder_link_pointed(c, tmp_path, monkeypatch, relative):
    a, b = _stored(tmp_path / "A"), _stored(tmp_path / "B")
    link = tmp_path / "current"
    link.symlink_to(a, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    c.open_batch(link.relative_to(tmp_path) if relative else link)
    wait_until(c, lambda: c.state().attached != ())
    link.unlink()
    link.symlink_to(b, target_is_directory=True)  # retargeted before the next start
    assert [x.path for x in c.state().attached] == [a]


@pytest.mark.parametrize("at_lock", [False, True], ids=["before-attach", "before-manifest"])
def test_retargeting_a_link_after_open_keeps_the_lock_and_writes_in_one_batch(
    c, tmp_path, monkeypatch, at_lock
):
    a = _stored(tmp_path / "A", collection="Family")
    b = _stored(tmp_path / "B", collection="Family")
    link = tmp_path / "current"
    link.symlink_to(a, target_is_directory=True)
    attach = c._attach
    acquire = store_module._acquire_lock

    def retarget():
        link.unlink()
        link.symlink_to(b, target_is_directory=True)

    def retarget_then_attach(store, readonly):
        retarget()
        attach(store, readonly)

    def acquire_then_retarget(*args, **kwargs):
        handle = acquire(*args, **kwargs)
        retarget()
        return handle

    if at_lock:
        monkeypatch.setattr(store_module, "_acquire_lock", acquire_then_retarget)
    else:
        monkeypatch.setattr(c, "_attach", retarget_then_attach)
    c.open_batch(link)
    _drain(c)
    wait_until(c, lambda: c.state().attached != ())
    monkeypatch.setattr(store_module, "_acquire_lock", acquire)
    c.finish_box(True)
    _drain(c)

    with BatchStore.open(a, readonly=True) as left, BatchStore.open(b, readonly=True) as right:
        assert (left.snapshot().box, right.snapshot().box) == (2, 1)
    with pytest.raises(BatchLocked):
        BatchStore.open(a).close()
    BatchStore.open(b).close()
    assert c._session.store.directory == a
    assert c.state().batch_dir == a
    assert c.state().batch_name == "A"
    assert [entry.path for entry in c.state().attached] == [a]
