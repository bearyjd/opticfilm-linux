"""Whether a folder keeps its files across a restart: decided by its file system, not its path.

A drive mounted under /run/media/<user>/ is a real drive. A folder on tmpfs, ramfs or an overlay
(a container's or sandbox's own layer) is lost at restart, whatever its path. Inside a Flatpak, a
home folder that was not granted is such a layer; a folder chosen through the document portal
(/run/user/<uid>/doc/...) is kept by the portal.
"""

import os

import pytest

from opticfilm_linux.app import places

FOLDERS = ("tmp", "run/media/me/USB Drive", "run/user/1000/doc/ab12cd/Slides", "home/me/Pictures")


@pytest.fixture
def root(tmp_path):
    """A small file tree standing in for /; its mount table below."""
    for folder in FOLDERS + ("var/lib/box",):
        (tmp_path / folder).mkdir(parents=True)
    return tmp_path


def _table(root):
    def at(path):
        return str(root / path).replace(" ", "\\040")

    return "\n".join(
        [
            f"/dev/nvme0n1p3 {root} btrfs rw 0 0",
            f"tmpfs {at('tmp')} tmpfs rw 0 0",
            f"tmpfs {at('run')} tmpfs rw 0 0",
            f"/dev/sdb1 {at('run/media/me/USB Drive')} vfat rw 0 0",
            f"portal {at('run/user/1000/doc')} fuse.portal rw 0 0",
            f"tmpfs {at('home/me')} tmpfs rw 0 0",  # a sandbox's home outside its grants
            f"/dev/nvme0n1p3 {at('home/me/Pictures')} btrfs rw 0 0",  # the granted folder
            f"overlay {at('var/lib/box')} overlay rw 0 0",
        ]
    )


def test_a_drive_under_run_media_keeps_its_files(root):
    assert places.lost_at_restart(root / "run/media/me/USB Drive/scans", _table(root)) == ""


def test_tmpfs_is_lost_whatever_the_path(root):
    assert "tmpfs" in places.lost_at_restart(root / "tmp/scans", _table(root))
    assert "tmpfs" in places.lost_at_restart(root / "run/somewhere/scans", _table(root))


def test_a_sandbox_home_outside_the_granted_folders_is_lost(root):
    assert places.lost_at_restart(root / "home/me/Pictures-working-scans", _table(root)) != ""
    assert places.lost_at_restart(root / "home/me/Pictures/working-scans", _table(root)) == ""


def test_document_portal_folders_are_kept(root):
    assert places.lost_at_restart(root / "run/user/1000/doc/ab12cd/Slides", _table(root)) == ""


def test_an_overlay_is_lost(root):
    assert "overlay" in places.lost_at_restart(root / "var/lib/box/scans", _table(root))


def test_an_unreadable_mount_table_says_nothing(root):
    assert places.lost_at_restart(root / "tmp/scans", "") == ""


def test_the_nearest_existing_folder_is_judged_through_links(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    table = f"tmpfs {real} tmpfs rw 0 0"
    assert places.lost_at_restart(tmp_path / "link" / "not" / "yet", table) != ""


def test_a_mount_point_that_is_not_utf8_does_not_break_the_check(tmp_path, monkeypatch):
    """The table is read as bytes: one drive named in another encoding cannot stop Create."""
    (tmp_path / "mem").mkdir()
    table = b"/dev/sdc1 /media/caf\xe9 vfat rw 0 0\ntmpfs " + os.fsencode(tmp_path / "mem")
    table += b" tmpfs rw 0 0\n"
    source = tmp_path / "mounts"
    source.write_bytes(table)
    monkeypatch.setattr(places, "MOUNTS", source)
    assert "tmpfs" in places.lost_at_restart(tmp_path / "mem" / "scans")


@pytest.mark.parametrize("odd", ["\u00a0", "\u2028", "\u0085", "\x0c"])
def test_drive_names_with_unusual_spaces_or_breaks_are_one_mount_point(tmp_path, odd):
    """Only a newline ends an entry and only a space ends a field: a drive's name may hold a
    no-break space or a line separator."""
    drive = tmp_path / f"run/media/me/Slide{odd}Drive"
    drive.mkdir(parents=True)
    table = f"tmpfs {tmp_path / 'run'} tmpfs rw 0 0\n/dev/sdb1 {drive} vfat rw 0 0\n"
    assert places.lost_at_restart(drive / "scans", table) == ""


def test_a_mount_table_that_cannot_be_read_is_an_error(tmp_path, monkeypatch):
    """Nothing is judged from a missing table: the caller is told, never given a silent yes."""
    monkeypatch.setattr(places, "MOUNTS", tmp_path / "no-such-table")
    with pytest.raises(OSError):
        places.lost_at_restart(tmp_path)
