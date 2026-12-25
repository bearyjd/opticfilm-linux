"""Where a batch made from a base directory and one description goes (Qt-free).

Exported JPEGs go straight into ``<base>/<folder>/``. The working scans (raw sweeps and
batch.json) go to a separate remembered place, never into the library."""

import os
from pathlib import Path

import pytest

from opticfilm_linux.app import places, quick_batch, work_area
from opticfilm_linux.app.prefs import MemoryPrefs
from opticfilm_linux.app.quick_batch import (
    collection_folder_note,
    folder_problem,
    place_problem,
    plan_batch,
    remember_places,
    remembered_places,
)


REAL_PLACE_PROBLEM = work_area.place_problem  # before conftest replaces it for each test


@pytest.fixture(autouse=True)
def _work_area_beside_the_test_folder(monkeypatch, tmp_path_factory):
    """Several tests use the test's own folder as the base; the app's work area (conftest puts it
    under that folder) would then be inside the library, which is refused. pytest's folders may
    be on tmpfs, which the real check refuses for working scans."""
    work = tmp_path_factory.mktemp("work-area")
    monkeypatch.setattr(work_area, "app_work_root", lambda: work)
    monkeypatch.setattr(places, "mounts", lambda: "")


def _library(tmp_path):
    base = tmp_path / "library"
    base.mkdir()
    return base


def test_exports_go_straight_into_the_collection_folder(tmp_path):
    base, work = tmp_path / "library", tmp_path / "scans"
    plan = plan_batch(base, work, "summer-74-lake-como+anna+peter", box_folders=False)
    assert plan.export_dir == base / "summer-74-lake-como+anna+peter"
    assert plan.batch_dir == work / "summer-74-lake-como+anna+peter"
    assert plan.collection == "" and plan.problem == ""


def test_box_and_section_folders_keep_the_old_layout_under_the_collection(tmp_path):
    base, work = tmp_path / "library", tmp_path / "scans"
    plan = plan_batch(base, work, "jul-81-bergen", box_folders=True)
    assert plan.export_dir == base and plan.collection == "jul-81-bergen"
    assert plan.batch_dir == work / "jul-81-bergen"


def test_the_name_is_kept_exactly_as_typed(tmp_path):
    plan = plan_batch(tmp_path / "l", tmp_path / "w", "Jun 77 Harbor Walk+JKL", box_folders=False)
    assert plan.export_dir.name == "Jun 77 Harbor Walk+JKL"


@pytest.mark.parametrize(
    ("folder", "problem"),
    [
        ("", "Type a description or a folder name."),
        ("a/b", "A folder name cannot contain / or \\."),
        ("..", "A folder name cannot start with a dot."),
        (".hidden", "A folder name cannot start with a dot."),
        ("x" * 121, "A folder name can be at most 120 characters."),
    ],
)
def test_unusable_folder_names_are_explained(tmp_path, folder, problem):
    assert plan_batch(tmp_path / "l", tmp_path / "w", folder, box_folders=False).problem == problem


def test_a_missing_base_directory_is_explained(tmp_path):
    plan = plan_batch(None, tmp_path / "w", "x", box_folders=False)
    assert plan.problem == "Choose the base directory first."


@pytest.mark.parametrize("inside", ["same", "below"])
def test_working_scans_never_go_into_the_library(tmp_path, inside):
    base = tmp_path / "library"
    work = base if inside == "same" else base / "sub"
    plan = plan_batch(base, work, "x", box_folders=False)
    assert plan.problem == quick_batch.INSIDE_LIBRARY


def test_the_library_inside_the_working_place_is_refused_too(tmp_path):
    work = tmp_path / "scans"
    plan = plan_batch(work / "library", work, "x", box_folders=False)
    assert plan.problem == quick_batch.INSIDE_LIBRARY


def test_places_are_remembered(tmp_path):
    prefs = MemoryPrefs()
    assert remembered_places(prefs) == (None, False)
    remember_places(prefs, tmp_path / "library", box_folders=True)
    assert remembered_places(prefs) == (tmp_path / "library", True)


def test_a_new_folder_has_no_note(tmp_path):
    assert collection_folder_note(_library(tmp_path), "jul-81-bergen") == ""


def test_an_existing_folder_says_how_many_files_it_holds(tmp_path):
    folder = tmp_path / "library" / "jul-81-bergen"
    folder.mkdir(parents=True)
    for n in range(3):
        (folder / f"{n:04d}.jpg").write_bytes(b"x")
    (folder / "notes").mkdir()
    assert collection_folder_note(tmp_path / "library", "jul-81-bergen") == (
        "This folder already exists and holds 3 files. New exports are added beside them; "
        "nothing is overwritten."
    )


def test_an_existing_empty_folder_is_still_mentioned(tmp_path):
    (tmp_path / "library" / "jul-81-bergen").mkdir(parents=True)
    assert collection_folder_note(tmp_path / "library", "jul-81-bergen") == (
        "This folder already exists and is empty."
    )


def test_an_unreadable_or_unusable_answer_is_silent(tmp_path):
    assert collection_folder_note(None, "x") == ""
    assert collection_folder_note(tmp_path, "") == ""
    assert collection_folder_note(tmp_path, "a/b") == ""
    (tmp_path / "file").write_bytes(b"x")
    assert collection_folder_note(tmp_path, "file") == (
        "A file with this name already exists in the base directory. Choose another name."
    )


def test_paths_are_compared_without_touching_the_disk(tmp_path):
    """plan_batch runs while the owner types: it must not read the disk."""
    plan = plan_batch(Path("/no/such/library"), Path("/no/such/scans"), "x", box_folders=False)
    assert plan.problem == ""


def test_box_folders_hold_the_collection_to_its_64_character_limit(tmp_path):
    long = "x" * 65
    assert plan_batch(tmp_path, tmp_path.parent / "w", long, box_folders=False).problem == ""
    plan = plan_batch(tmp_path, tmp_path.parent / "w", long, box_folders=True)
    assert plan.problem == quick_batch.BOX_FOLDER_TOO_LONG
    assert plan.export_dir is None
    assert plan_batch(tmp_path, tmp_path.parent / "w", "x" * 64, box_folders=True).problem == ""


def test_a_name_too_long_in_bytes_is_refused_before_the_disk_refuses_it(tmp_path):
    assert folder_problem("京" * 66) == ""  # 198 bytes
    assert folder_problem("京" * 66 + "ab") == ""
    assert folder_problem("京" * 67) == quick_batch.TOO_MANY_BYTES


@pytest.mark.parametrize("ch", ["\x7f", "\x85", "\u0090"])
def test_every_control_character_is_refused(ch):
    assert "control" in folder_problem(f"a{ch}b")


def test_a_decomposed_name_is_checked_and_filed_under_one_spelling(tmp_path):
    decomposed, composed = "a\u030arhus", "\u00e5rhus"
    (tmp_path / composed).mkdir()
    (tmp_path / composed / "1.jpg").write_bytes(b"x")
    assert "holds 1 file" in collection_folder_note(tmp_path, decomposed)
    plan = plan_batch(tmp_path, tmp_path.parent / "w", decomposed, box_folders=False)
    assert plan.export_dir == tmp_path / composed
    plan = plan_batch(tmp_path, tmp_path.parent / "w", decomposed, box_folders=True)
    assert plan.collection == composed


# --- review of #181: the disk is checked before Create and again at create ---


def test_surrounding_spaces_are_trimmed_once_for_every_use(tmp_path):
    base = _library(tmp_path)
    (base / "rome-72").mkdir()
    (base / "rome-72" / "1.jpg").write_bytes(b"x")
    plan = plan_batch(base, tmp_path / "scans", "  rome-72 ", box_folders=False)
    assert plan.folder == "rome-72" and plan.export_dir == base / "rome-72"
    assert plan.batch_dir.name == "rome-72"
    assert "holds 1 file" in collection_folder_note(base, "  rome-72 ")


def test_a_missing_base_blocks_create_and_says_so(tmp_path):
    mount = tmp_path / "drive"
    mount.mkdir()  # the empty mount point an unplugged drive leaves behind
    base = mount / "slides"
    note = collection_folder_note(base, "rome-72")
    assert note == place_problem(base, None, "rome-72")
    assert "is not there" in note and str(base) in note
    assert quick_batch.blocks(note)


def test_a_folder_of_box_folders_counts_its_pictures(tmp_path):
    base = _library(tmp_path)
    inner = base / "rome-72" / "box-1" / "a"
    inner.mkdir(parents=True)
    for n in range(3):
        (inner / f"{n:03d}.jpg").write_bytes(b"x")
    note = collection_folder_note(base, "rome-72")
    assert "3 pictures in its folders" in note and not quick_batch.blocks(note)


def test_a_huge_folder_is_counted_only_so_far(tmp_path, monkeypatch):
    base = _library(tmp_path)
    inner = base / "rome-72" / "box-1"
    inner.mkdir(parents=True)
    for n in range(5):
        (inner / f"{n}.jpg").write_bytes(b"x")
    monkeypatch.setattr(quick_batch, "MAX_LOOKED_AT", 3)
    assert "more than" in collection_folder_note(base, "rome-72")


@pytest.mark.skipif(os.getuid() == 0, reason="root reads every folder")
def test_an_unreadable_folder_never_looks_like_nothing_there(tmp_path):
    base = _library(tmp_path)
    folder = base / "rome-72"
    folder.mkdir()
    folder.chmod(0o300)
    try:
        note = collection_folder_note(base, "rome-72")
    finally:
        folder.chmod(0o700)
    assert "cannot be read" in note and quick_batch.blocks(note)


def test_a_decomposed_twin_on_disk_is_noticed(tmp_path):
    base = _library(tmp_path)
    (base / "a\u030arhus").mkdir()  # a folder another program named in decomposed form
    note = collection_folder_note(base, "\u00e5rhus")
    assert "different" in note and quick_batch.blocks(note)


def test_a_linked_collection_folder_is_refused(tmp_path):
    base = _library(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    (base / "rome-72").symlink_to(tmp_path / "elsewhere")
    note = collection_folder_note(base, "rome-72")
    assert "link" in note and quick_batch.blocks(note)


def test_working_scans_reached_through_a_link_into_the_library_are_refused(tmp_path):
    base = _library(tmp_path)
    (base / "w").mkdir()
    (tmp_path / "scans").symlink_to(base / "w")
    assert place_problem(base, tmp_path / "scans", "rome") == quick_batch.INSIDE_LIBRARY


def _real_place_check(monkeypatch, table: str) -> None:
    """The work area's real check (conftest stubs it), with this mount table; pytest's own
    folders are under /tmp, which the real check refuses for a reason of its own."""
    monkeypatch.setattr(places, "mounts", lambda: table)
    monkeypatch.setattr(work_area, "CLEANED_BY_THE_SYSTEM", ())
    real = work_area.unsafe_reason
    monkeypatch.setattr(
        work_area, "place_problem", lambda path: real(path, {}, Path("/nonexistent"), table)
    )


def test_working_scans_on_a_memory_file_system_are_refused(tmp_path, monkeypatch):
    base = _library(tmp_path)
    (tmp_path / "mem").mkdir()
    _real_place_check(monkeypatch, f"tmpfs {tmp_path / 'mem'} tmpfs rw 0 0")
    problem = place_problem(base, tmp_path / "mem" / "working-scans", "x")
    assert "lost at restart" in problem and "app's work area" in problem


def test_a_drive_under_run_media_works_as_base_and_for_working_scans(tmp_path, monkeypatch):
    """/run is tmpfs, but a drive mounted under /run/media/<user>/ is a real drive."""
    run, drive = tmp_path / "run", tmp_path / "run" / "media" / "me" / "USB"
    (drive / "slides").mkdir(parents=True)
    _real_place_check(monkeypatch, f"tmpfs {run} tmpfs rw 0 0\n/dev/sdb1 {drive} vfat rw 0 0")
    assert place_problem(drive / "slides", None, "rome") == ""  # the app's own work area
    assert place_problem(drive / "slides", drive / "scans", "rome") == ""
    assert "lost at restart" in place_problem(drive / "slides", run / "scans", "rome")


def test_a_work_area_lost_at_restart_is_refused(tmp_path, monkeypatch):
    base = _library(tmp_path)
    monkeypatch.setattr(work_area, "place_problem", lambda path: f"{path} is kept in memory.")
    problem = place_problem(base, tmp_path / "scans", "x")
    assert "app's work area" in problem and "kept in memory" in problem
    assert quick_batch.blocks(problem)


def test_an_unreadable_mount_table_keeps_create_off_with_a_reason(tmp_path, monkeypatch):
    """A check that cannot be made says so and blocks; it never lets Create through silently."""

    def unreadable():
        raise PermissionError(13, "Permission denied", "/proc/self/mounts")

    monkeypatch.setattr(places, "mounts", unreadable)
    monkeypatch.setattr(work_area, "place_problem", REAL_PLACE_PROBLEM)  # conftest stubs it
    base = _library(tmp_path)
    problem = place_problem(base, tmp_path / "scans", "rome")
    assert "could not be checked" in problem and "Permission denied" in problem
    assert quick_batch.blocks(problem)
    assert collection_folder_note(base, "rome", tmp_path / "scans") == problem


@pytest.mark.skipif(os.getuid() == 0, reason="root writes everywhere")
def test_working_scans_where_nothing_can_be_written_are_refused(tmp_path):
    base = _library(tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        problem = place_problem(base, locked / "scans", "x")
    finally:
        locked.chmod(0o700)
    assert "cannot be written" in problem and "permissions" in problem


def test_an_existing_folder_note_asks_but_does_not_block(tmp_path):
    base = _library(tmp_path)
    (base / "rome-72").mkdir()
    assert not quick_batch.blocks(collection_folder_note(base, "rome-72"))
    assert not quick_batch.blocks("")
