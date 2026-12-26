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
