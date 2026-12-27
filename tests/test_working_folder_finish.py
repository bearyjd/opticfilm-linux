"""Finishing a quick-path collection removes its whole working-scans subfolder.

Owner, 2026-12-25: "the rest of the data should just exist during the scan. do it all in a
sub-folder and then clean it up". After Finish only the pictures remain in the collection
folder, with one small hidden record of the batch. Every safeguard of finishing still holds,
and a crash at any step leaves either a batch that opens or the finished state on record.
"""

import dataclasses
import json
import shutil

import pytest

from opticfilm_linux.batch import finish, working_folder
from opticfilm_linux.batch.manifest import from_json
from opticfilm_linux.batch.store import BatchStore
from test_work_area_finish import ready_collection

RECORD = ".opticfilm-batch.json"


@pytest.fixture
def quick(tmp_path, monkeypatch):
    """A quick-path batch in <library>/trip/working-scans, finished: its raw scans are gone."""
    with ready_collection(tmp_path, monkeypatch, quick=True) as (store, path):
        result = finish.finish_collection(store)
        assert result.kept == ()
        directory = store.directory
    previews = directory / "trays" / "0001" / "previews"
    previews.mkdir(parents=True, exist_ok=True)
    for name in ("01-before.jpg", "01-after.jpg", "02-after.jpg"):
        (previews / name).write_bytes(b"preview")
    yield directory, path


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_finish_leaves_only_the_pictures_and_one_hidden_record(quick):
    directory, path = quick
    collection = directory.parent
    working_folder.remove(directory)
    assert _names(collection) == [RECORD, path.name]
    record = from_json((collection / RECORD).read_text())
    assert record.finished and record.trays[0].slides[0].exports  # labels and checksums kept


def test_the_record_is_the_finished_batch_file_byte_for_byte(quick):
    directory, _ = quick
    before = (directory / "batch.json").read_bytes()
    working_folder.remove(directory)
    assert (directory.parent / RECORD).read_bytes() == before


def test_only_a_quick_path_batch_has_a_collection_folder(quick, tmp_path, monkeypatch):
    directory, _ = quick
    with BatchStore.open(directory, readonly=True) as store:
        assert working_folder.collection_folder(store) == directory.parent
    with ready_collection(tmp_path / "old", monkeypatch) as (old, _):  # the app's old work area
        assert working_folder.collection_folder(old) is None


def test_a_working_scans_folder_beside_another_export_folder_is_not_one(tmp_path):
    with BatchStore.create(tmp_path / "x" / "working-scans", "x", work_area=True) as store:
        assert working_folder.collection_folder(store) is None  # no export folder: never ours


def test_an_unfinished_batch_is_never_removed(tmp_path, monkeypatch):
    with ready_collection(tmp_path, monkeypatch, quick=True) as (store, _):
        directory = store.directory
    with pytest.raises(working_folder.FolderKept, match="not finished"):
        working_folder.remove(directory)
    assert (directory / "batch.json").is_file() and any(directory.rglob("sweep-*"))


def test_working_scans_still_there_keep_the_folder(quick):
    directory, _ = quick
    (directory / "trays" / "0001" / "sweep-1").mkdir()
    with pytest.raises(working_folder.FolderKept) as kept:
        working_folder.remove(directory)
    assert "trays/0001/sweep-1" in str(kept.value)
    assert (directory / "batch.json").is_file()


def test_a_set_aside_scan_keeps_the_folder_and_is_named(quick):
    """A failed re-scan's raw (unused-sweep-N) is the owner's open question: never removed here."""
    directory, _ = quick
    (directory / "trays" / "0001" / "unused-sweep-2").mkdir()
    with pytest.raises(working_folder.FolderKept) as kept:
        working_folder.remove(directory)
    assert "unused-sweep-2" in str(kept.value)
    assert (directory / "trays" / "0001" / "unused-sweep-2").is_dir()


def test_a_file_the_app_did_not_make_keeps_the_folder(quick):
    directory, _ = quick
    (directory / "notes.txt").write_text("the owner's own")
    with pytest.raises(working_folder.FolderKept, match="notes.txt"):
        working_folder.remove(directory)
    assert (directory / "notes.txt").read_text() == "the owner's own"


def test_a_link_inside_keeps_the_folder_and_is_never_followed(quick, tmp_path):
    directory, _ = quick
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.jpg").write_bytes(b"x")
    (directory / "trays" / "0001" / "previews" / "link").symlink_to(outside)
    with pytest.raises(working_folder.FolderKept, match="link"):
        working_folder.remove(directory)
    assert (outside / "keep.jpg").is_file()


def test_a_changed_export_keeps_the_folder(quick):
    directory, path = quick
    path.write_bytes(path.read_bytes()[:-10] + b"0123456789")
    with pytest.raises(working_folder.FolderKept, match="slide 1"):
        working_folder.remove(directory)
    assert (directory / "batch.json").is_file()
    assert not (directory.parent / RECORD).exists()


def test_a_batch_open_elsewhere_keeps_the_folder(quick):
    directory, _ = quick
    with BatchStore.open(directory):
        with pytest.raises(working_folder.FolderKept, match="in use"):
            working_folder.remove(directory)
    assert (directory / "batch.json").is_file()


def test_keep_raw_keeps_the_folder(tmp_path, monkeypatch):
    with ready_collection(tmp_path, monkeypatch, quick=True) as (store, _):
        store.update(
            lambda m: dataclasses.replace(
                m, defaults=dataclasses.replace(m.defaults, keep_raw=True)
            )
        )
        finish.finish_collection(store)
        directory = store.directory
    with pytest.raises(working_folder.FolderKept, match="Keep raw"):
        working_folder.remove(directory)


@pytest.mark.parametrize("step", ["record", "trays", "markers"])
def test_a_crash_before_the_batch_file_goes_leaves_a_batch_that_opens(quick, monkeypatch, step):
    """batch.json goes last: until then the finished batch opens and Finish completes it."""
    directory, path = quick
    calls = {"record": "_write_record", "trays": "_remove_trays", "markers": "_remove_small"}

    def crash(*_args):
        raise OSError("power cut")

    monkeypatch.setattr(working_folder, calls[step], crash)
    with pytest.raises(OSError):
        working_folder.remove(directory)
    monkeypatch.undo()
    with BatchStore.open(directory) as store:
        assert store.snapshot().finished
        assert finish.sweeps_left(store)  # Finish is offered again
    working_folder.remove(directory)
    assert _names(directory.parent) == [RECORD, path.name]


def test_a_crash_mid_way_through_the_previews_is_finished_later(quick, monkeypatch):
    directory, path = quick
    real = shutil.rmtree

    def half(target, *args, **kwargs):
        next(iter(sorted(target.rglob("*.jpg")))).unlink()
        raise OSError("power cut")

    monkeypatch.setattr(working_folder.shutil, "rmtree", half)
    with pytest.raises(OSError):
        working_folder.remove(directory)
    monkeypatch.setattr(working_folder.shutil, "rmtree", real)
    working_folder.remove(directory)
    assert _names(directory.parent) == [RECORD, path.name]


def test_a_crash_after_the_batch_file_leaves_at_most_an_empty_folder(quick, monkeypatch):
    """The one window left: between removing batch.json and the folder itself."""
    directory, path = quick
    monkeypatch.setattr(working_folder, "_remove_folder", _fail)
    with pytest.raises(OSError):
        working_folder.remove(directory)
    assert _names(directory) == []  # empty: no picture lost, no batch half there
    assert json.loads((directory.parent / RECORD).read_text())["finished"] is True
    assert path.is_file()


def _fail(*_args):
    raise OSError("power cut")


def test_nothing_outside_the_collection_folder_changes(quick, tmp_path):
    directory, _ = quick
    collection = directory.parent

    def outside():
        return {p for p in tmp_path.rglob("*") if not p.is_relative_to(collection)}

    before = outside()
    working_folder.remove(directory)
    assert outside() == before


@pytest.mark.parametrize("name", ["photo.jpg", "03-after.jpg", "notes.txt"])
def test_unexpected_previews_keep_the_folder(quick, name):
    directory, _ = quick
    extra = directory / "trays" / "0001" / "previews" / name
    extra.write_bytes(b"mine")
    with pytest.raises(working_folder.FolderKept, match=name):
        working_folder.remove(directory)
    assert extra.read_bytes() == b"mine"


def test_an_existing_record_is_never_replaced(quick):
    directory, _ = quick
    record = directory.parent / RECORD
    record.write_bytes(b"earlier batch")
    with pytest.raises(working_folder.FolderKept, match="different record"):
        working_folder.remove(directory)
    assert record.read_bytes() == b"earlier batch"
    assert (directory / "batch.json").is_file()
