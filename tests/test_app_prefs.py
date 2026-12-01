from pathlib import Path

import pytest

from opticfilm_linux.app import prefs as preferences
from opticfilm_linux.app.prefs import (
    DEFAULT_DPI,
    DPI_CHOICES,
    MemoryPrefs,
    RecentBatch,
    batch_subfolder,
    export_defaults,
    forget_batch,
    last_writable,
    layout_defaults,
    recent_batches,
    remember_batch,
    remember_export,
    remember_layout,
    remember_writable,
)


def test_remember_puts_newest_first_and_dedupes(tmp_path):
    prefs = MemoryPrefs()
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    remember_batch(prefs, a)
    remember_batch(prefs, b)
    remember_batch(prefs, a)
    assert recent_batches(prefs) == (RecentBatch(a, True), RecentBatch(b, True))


def test_recent_is_capped_at_ten(tmp_path):
    prefs = MemoryPrefs()
    for i in range(12):
        remember_batch(prefs, tmp_path / f"b{i}")
    found = recent_batches(prefs)
    assert len(found) == 10 and found[0].path == tmp_path / "b11"


def test_missing_path_is_listed_as_not_existing(tmp_path):
    prefs = MemoryPrefs()
    remember_batch(prefs, tmp_path / "gone")
    assert recent_batches(prefs) == (RecentBatch(tmp_path / "gone", False),)


def test_forget_removes_only_that_batch(tmp_path):
    prefs = MemoryPrefs()
    remember_batch(prefs, tmp_path / "a")
    remember_batch(prefs, tmp_path / "b")
    forget_batch(prefs, tmp_path / "a")
    assert [r.path for r in recent_batches(prefs)] == [tmp_path / "b"]


def test_the_last_writable_batch_round_trips(tmp_path):
    prefs = MemoryPrefs()
    assert last_writable(prefs) is None
    remember_writable(prefs, tmp_path / "a")
    remember_writable(prefs, tmp_path / "b")
    assert last_writable(prefs) == tmp_path / "b"


@pytest.mark.parametrize("stored", ["", "   "])
def test_a_blank_last_writable_batch_is_none(stored):
    prefs = MemoryPrefs()
    prefs.set("last_writable_batch", stored)
    assert last_writable(prefs) is None


def test_forgetting_the_last_writable_batch_clears_it(tmp_path):
    prefs = MemoryPrefs()
    remember_writable(prefs, tmp_path / "a")
    forget_batch(prefs, tmp_path / "b")
    assert last_writable(prefs) == tmp_path / "a"
    forget_batch(prefs, tmp_path / "a")
    assert last_writable(prefs) is None


def test_corrupt_stored_list_is_treated_as_empty():
    prefs = MemoryPrefs()
    prefs.set("recent_batches", "{ not json")
    assert recent_batches(prefs) == ()
    prefs.set("recent_batches", '{"a": 1}')
    assert recent_batches(prefs) == ()


def test_subfolder_stays_inside_parent():
    parent = Path("/x")
    assert batch_subfolder(parent, "../../etc") == parent / "etc"
    assert batch_subfolder(parent, "Trips 2026") == parent / "Trips 2026"
    assert batch_subfolder(parent, "") == parent / "batch"
    assert batch_subfolder(parent, "..") == parent / "batch"
    assert batch_subfolder(parent, ".hidden") == parent / "hidden"


def test_dpi_choices_match_the_spec():
    assert DPI_CHOICES == (600, 1200, 2400, 3600, 7200) and DEFAULT_DPI == 3600


@pytest.mark.parametrize("stored", [None, "", "system", "DARK"])
def test_missing_or_invalid_theme_defaults_to_dark(stored):
    prefs = MemoryPrefs()
    if stored is not None:
        prefs.set("theme", stored)
    assert preferences.read_theme(prefs) == "dark"


@pytest.mark.parametrize("name", ["dark", "light"])
def test_theme_is_remembered(name):
    prefs = MemoryPrefs()
    preferences.remember_theme(prefs, name)
    assert prefs.get("theme") == name
    assert preferences.read_theme(prefs) == name


def test_invalid_theme_does_not_replace_a_remembered_choice():
    prefs = MemoryPrefs()
    preferences.remember_theme(prefs, "light")
    with pytest.raises(ValueError):
        preferences.remember_theme(prefs, "system")
    assert preferences.read_theme(prefs) == "light"


def test_export_preferences_default_to_jpeg_3600_size():
    defaults = export_defaults(MemoryPrefs())
    assert (defaults.folder, defaults.format, defaults.jpeg_size) == ("", "jpeg", "3600")


def test_saved_full_size_wins_over_the_new_default():
    prefs = MemoryPrefs()
    prefs.set("export_jpeg_size", "full")
    assert export_defaults(prefs).jpeg_size == "full"


def test_remember_export_preserves_folder_format_and_size():
    prefs = MemoryPrefs()
    remember_export(prefs, "file:///photos", "png8", "3600")
    defaults = export_defaults(prefs)
    assert (defaults.folder, defaults.format, defaults.jpeg_size) == (
        "file:///photos",
        "png8",
        "3600",
    )


def test_export_preferences_keep_legacy_choices_and_ignore_corrupt_enums():
    prefs = MemoryPrefs()
    prefs.set("export_folder", "file:///legacy")
    prefs.set("export_format", "tiff16")
    defaults = export_defaults(prefs)
    assert (defaults.folder, defaults.format, defaults.jpeg_size) == (
        "file:///legacy",
        "tiff16",
        "3600",
    )
    prefs.set("export_format", "unknown")
    prefs.set("export_jpeg_size", "unknown")
    defaults = export_defaults(prefs)
    assert (defaults.format, defaults.jpeg_size) == ("jpeg", "3600")


def test_layout_defaults_on_a_first_run_start_the_box_at_one():
    defaults = layout_defaults(MemoryPrefs())
    assert (defaults.collection, defaults.album, defaults.section) == ("", "", "")
    assert (defaults.section_size, defaults.next_box) == (0, 1)


def test_layout_round_trips_and_the_next_box_follows_the_last():
    prefs = MemoryPrefs()
    remember_layout(prefs, "Family", "Maine", "b", 120, 3)
    defaults = layout_defaults(prefs)
    assert (defaults.collection, defaults.album, defaults.section) == ("Family", "Maine", "b")
    assert (defaults.section_size, defaults.next_box) == (120, 4)


@pytest.mark.parametrize("junk", ["", "x", "-5", "0", "1.5"])
def test_a_corrupt_stored_box_or_size_falls_back_to_the_first_run_values(junk):
    prefs = MemoryPrefs()
    prefs.set(preferences.LAST_BOX_KEY, junk)
    prefs.set(preferences.LAST_SECTION_SIZE_KEY, junk)
    defaults = layout_defaults(prefs)
    assert (defaults.section_size, defaults.next_box) == (0, 1)


def test_a_huge_stored_box_is_capped_at_the_form_limit():
    prefs = MemoryPrefs()
    prefs.set(preferences.LAST_BOX_KEY, "99999999")
    assert layout_defaults(prefs).next_box == preferences.MAX_BOX == 999999


def test_a_huge_stored_section_size_is_capped_at_the_form_limit():
    prefs = MemoryPrefs()
    prefs.set(preferences.LAST_SECTION_SIZE_KEY, "99999999")
    assert layout_defaults(prefs).section_size == preferences.MAX_SECTION_SIZE == 999


@pytest.mark.parametrize("value", ["batch", "./batch", "../batch", "~/batch", "   "])
def test_a_relative_startup_batch_is_not_reopened(value):
    prefs = MemoryPrefs()
    prefs.set(preferences.LAST_WRITABLE_KEY, value)
    assert preferences.last_writable(prefs) is None
