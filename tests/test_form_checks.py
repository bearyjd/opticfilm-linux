"""The start form's folder and name checks: plain probes the window runs on a worker."""

from pathlib import Path

import pytest

from opticfilm_linux.app.prefs import FALLBACK_NAME
from opticfilm_linux.app.qt.form_checks import name_taken, prefill_parent
from opticfilm_linux.batch.store import MANIFEST_FILE

TAKEN = "A batch named “Trip” already exists in this folder. Change the name."


def _batch(directory: Path) -> Path:
    directory.mkdir(parents=True)
    (directory / MANIFEST_FILE).write_text("{}")
    return directory


def _refuse(*_args, **_kwargs):
    raise PermissionError("no access")


def test_the_parent_of_the_last_batch_is_offered(tmp_path):
    last = _batch(tmp_path / "Mimi's photos #1" / "Last")
    assert prefill_parent(last) == last.parent.as_uri()


def test_the_parent_is_not_offered_without_the_last_batch(tmp_path):
    empty = tmp_path / "drive" / "Last"
    empty.mkdir(parents=True)  # what an unplugged drive can leave behind
    assert prefill_parent(empty) == ""
    assert prefill_parent(tmp_path / "gone" / "Last") == ""
    (empty / MANIFEST_FILE).mkdir()  # not a file
    assert prefill_parent(empty) == ""
    assert prefill_parent(None) == ""


def test_the_parent_is_not_offered_for_a_relative_or_unreadable_batch(tmp_path, monkeypatch):
    last = _batch(tmp_path / "Last")
    monkeypatch.chdir(tmp_path)
    assert prefill_parent(Path("Last")) == ""
    monkeypatch.setattr(Path, "is_file", _refuse)
    assert prefill_parent(last) == ""


@pytest.mark.parametrize("typed", ("Trip", "  other/Trip "))
def test_a_taken_name_gives_the_label_text(tmp_path, typed):
    _batch(tmp_path / "Trip")  # the folder a batch of this name would really use
    assert name_taken(str(tmp_path), typed) == TAKEN


def test_a_free_name_is_not_flagged(tmp_path):
    (tmp_path / "Empty").mkdir()
    assert name_taken(str(tmp_path), "Empty") == ""
    assert name_taken(str(tmp_path), "Missing") == ""


def test_a_blank_name_or_parent_is_not_flagged(tmp_path, monkeypatch):
    _batch(tmp_path / FALLBACK_NAME)
    _batch(tmp_path / "Trip")
    monkeypatch.chdir(tmp_path)  # a blank parent must not mean the working folder
    assert name_taken(str(tmp_path), "   ") == ""
    assert name_taken("", "Trip") == ""


def test_an_unreadable_folder_is_not_flagged(tmp_path, monkeypatch):
    _batch(tmp_path / "Trip")
    monkeypatch.setattr(Path, "exists", _refuse)
    assert name_taken(str(tmp_path), "Trip") == ""


# The export folder note: an export folder that already holds another batch is named on the form
# before Create (the owner's session of 2026-12-25, where a new batch filed its pictures into
# the previous collection's folders without a word).
def _exported_batch(directory: Path, export: Path, collection: str = "", name: str = "") -> Path:
    from opticfilm_linux.batch.manifest import to_json
    from opticfilm_linux.batch.model import BatchDefaults, BatchManifest

    directory.mkdir(parents=True)
    manifest = BatchManifest(
        name=name or directory.name,
        defaults=BatchDefaults(export_dir=str(export)),
        collection=collection,
    )
    (directory / MANIFEST_FILE).write_text(to_json(manifest))
    return directory


def test_an_export_folder_used_by_a_recent_batch_is_named(tmp_path):
    from opticfilm_linux.app.qt.form_checks import export_folder_note

    album = tmp_path / "album"
    album.mkdir()
    other = _exported_batch(tmp_path / "b" / "Lake", tmp_path / "elsewhere")
    used = _exported_batch(tmp_path / "b" / "Peaks", album, collection="Alpine Trip")
    note = export_folder_note(str(album), (other, used))
    assert "“Peaks”" in note and "“Alpine Trip”" in note
    assert "Lake" not in note
    # the same folder spelled another way is still the same folder
    assert export_folder_note(str(album) + "/", (used,)) == note
    assert export_folder_note(str(tmp_path / "b" / ".." / "album"), (used,)) == note


def test_an_export_folder_already_holding_pictures_is_noted(tmp_path):
    from opticfilm_linux.app.qt.form_checks import export_folder_note

    album = tmp_path / "album"
    (album / "Some Collection" / "box-1" / "a").mkdir(parents=True)
    (album / "Some Collection" / "box-1" / "a" / "001.jpg").write_bytes(b"x")
    note = export_folder_note(str(album), ())
    assert "already holds pictures" in note


def test_a_new_or_empty_export_folder_needs_no_note(tmp_path):
    from opticfilm_linux.app.qt.form_checks import export_folder_note

    empty = tmp_path / "empty"
    (empty / "notes").mkdir(parents=True)
    (empty / "notes" / "readme.txt").write_text("x")
    gone = _exported_batch(tmp_path / "b" / "Peaks", tmp_path / "other", collection="Alpine Trip")
    assert export_folder_note(str(empty), (gone, tmp_path / "missing-batch")) == ""
    assert export_folder_note(str(tmp_path / "not-there"), (gone,)) == ""
    assert export_folder_note("", (gone,)) == ""


def test_an_unreadable_export_folder_or_batch_gives_no_note(tmp_path, monkeypatch):
    from opticfilm_linux.app.qt.form_checks import export_folder_note

    album = tmp_path / "album"
    album.mkdir()
    broken = tmp_path / "b" / "Broken"
    broken.mkdir(parents=True)
    (broken / MANIFEST_FILE).write_text("{not json")
    assert export_folder_note(str(album), (broken,)) == ""
    monkeypatch.setattr(Path, "iterdir", _refuse)
    assert export_folder_note(str(album), ()) == ""
