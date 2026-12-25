"""Where the app keeps working scans: its own folder on persistent disk, chosen by the app."""

from pathlib import Path

import pytest

from opticfilm_linux.app import places, work_area

REAL_PLACE_PROBLEM = work_area.place_problem  # before conftest replaces it for each test

HOME = Path("/home/someone")
MOUNTS = (
    "sysfs /sys sysfs rw 0 0\n"
    "/dev/nvme0n1p3 / btrfs rw 0 0\n"
    "/dev/nvme0n1p3 /var/home btrfs rw 0 0\n"
    "tmpfs /tmp tmpfs rw 0 0\n"
    "tmpfs /run/user/1000 tmpfs rw 0 0\n"
    "tmpfs /home/someone/ram tmpfs rw 0 0\n"
    "/dev/sdb1 /media/usb\\040stick vfat rw 0 0\n"
)


def test_the_work_area_is_in_the_users_data_folder():
    assert work_area.work_root({}, HOME) == HOME / ".local/share/opticfilm-linux/work"
    env = {"XDG_DATA_HOME": "/data/me"}
    assert work_area.work_root(env, HOME) == Path("/data/me/opticfilm-linux/work")


def test_a_relative_data_home_is_ignored_as_the_spec_says():
    assert work_area.work_root({"XDG_DATA_HOME": "rel"}, HOME) == (
        HOME / ".local/share/opticfilm-linux/work"
    )


@pytest.mark.parametrize("place", ["/tmp/x", "/var/tmp/x", "/home/someone/.cache/opticfilm"])
def test_places_the_system_or_a_cleaner_empties_are_refused(place):
    assert work_area.unsafe_reason(Path(place), {}, HOME, MOUNTS) != ""


@pytest.mark.parametrize("kind", ["tmpfs", "ramfs", "overlay"])
def test_a_memory_file_system_is_refused_wherever_it_is(tmp_path, monkeypatch, kind):
    """Decided by the file system (``places``), not the path: /run/user/1000, /dev/shm or a
    tmpfs mounted in the home folder alike."""
    monkeypatch.setattr(work_area, "CLEANED_BY_THE_SYSTEM", ())  # pytest's folders are in /tmp
    (tmp_path / "ram").mkdir()
    table = f"/dev/sda1 / btrfs rw 0 0\n{kind} {tmp_path / 'ram'} {kind} rw 0 0"
    reason = work_area.unsafe_reason(tmp_path / "ram" / "work", {}, HOME, table)
    assert "lost at restart" in reason


def test_a_drive_under_run_media_is_fine(tmp_path, monkeypatch):
    monkeypatch.setattr(work_area, "CLEANED_BY_THE_SYSTEM", ())
    run, drive = tmp_path / "run", tmp_path / "run" / "media" / "me" / "USB"
    drive.mkdir(parents=True)
    table = f"tmpfs {run} tmpfs rw 0 0\n/dev/sdb1 {drive} vfat rw 0 0"
    assert work_area.unsafe_reason(drive / "work", {}, HOME, table) == ""
    assert work_area.unsafe_reason(run / "user" / "work", {}, HOME, table) != ""


def test_the_cache_folder_from_the_environment_is_refused_too():
    env = {"XDG_CACHE_HOME": "/fast/cache"}
    assert "cache" in work_area.unsafe_reason(Path("/fast/cache/o/w"), env, HOME, MOUNTS)


def test_a_place_on_disk_is_fine():
    assert work_area.unsafe_reason(HOME / ".local/share/o/work", {}, HOME, MOUNTS) == ""


def test_each_batch_gets_a_folder_of_its_own(tmp_path):
    assert work_area.batch_folder(tmp_path, "jul-81-bergen") == tmp_path / "jul-81-bergen"
    (tmp_path / "jul-81-bergen").mkdir()
    (tmp_path / "jul-81-bergen-2").mkdir()
    assert work_area.batch_folder(tmp_path, "jul-81-bergen") == tmp_path / "jul-81-bergen-3"


def test_the_size_counts_files_and_never_follows_a_link(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f").write_bytes(b"12345")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"x" * 1000)
    (tmp_path / "link").symlink_to(outside, target_is_directory=True)
    assert work_area.folder_size(tmp_path) == 5
    assert work_area.folder_size(tmp_path / "missing") == 0


def test_the_size_is_said_plainly():
    assert work_area.size_text(0) == "empty"
    assert work_area.size_text(5_300_000) == "5.3 MB"
    assert work_area.size_text(12_400_000_000) == "12.4 GB"


def test_a_link_to_a_cache_folder_is_judged_by_where_it_leads(tmp_path, monkeypatch):
    monkeypatch.setattr(work_area, "CLEANED_BY_THE_SYSTEM", ())  # pytest's folders are in /tmp
    home = tmp_path / "home"
    (home / ".cache" / "x").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "work").symlink_to(home / ".cache" / "x")
    reason = work_area.unsafe_reason(tmp_path / "data" / "work" / "trip", {}, home, "")
    assert "cache folder" in reason


def test_a_home_reached_through_a_link_is_still_recognised(tmp_path, monkeypatch):
    monkeypatch.setattr(work_area, "CLEANED_BY_THE_SYSTEM", ())  # pytest's folders are in /tmp
    real = tmp_path / "var-home"
    (real / ".cache").mkdir(parents=True)
    (tmp_path / "home").symlink_to(real)
    reason = work_area.unsafe_reason(real / ".cache" / "w", {}, tmp_path / "home", "")
    assert "cache folder" in reason


def test_a_drive_list_that_cannot_be_read_refuses_the_place_with_a_reason(tmp_path, monkeypatch):
    """Create, the work area's size and a new batch's folder all refuse it: never a silent yes."""

    def unreadable():
        raise PermissionError(13, "Permission denied", "/proc/self/mounts")

    monkeypatch.setattr(places, "mounts", unreadable)
    reason = REAL_PLACE_PROBLEM(tmp_path)
    assert "could not be checked" in reason and "Permission denied" in reason
