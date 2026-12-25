"""The working-scans subfolder of a quick-path collection, and its removal after Finish.

The owner, 2026-12-25: "export should be in the main folder. the rest of the data should just
exist during the scan. do it all in a sub-folder and then clean it up". A quick-path batch lives
in ``<collection>/working-scans/``; Finish collection first removes its raw scans with every
safeguard (``batch/finish.py``), then this removes the rest of the subfolder, so only the
pictures remain, with one small hidden record of the batch (``RECORD``, a copy of the finished
batch file: labels, settings, export checksums).

Never on its own: only after the owner's Finish, for a finished batch whose raw scans are all
gone, whose exports read back against their SHA-256, holding only what the app made. Anything
else keeps the folder and says why. Crash-safe: the record is written first and batch.json goes
last, so a cut-off removal leaves a finished batch that opens (and offers Finish again), or at
worst an empty folder, never a lost picture.
"""

import os
import shutil
from pathlib import Path

from opticfilm_linux.batch import export
from opticfilm_linux.batch.store import LOCK_FILE, MANIFEST_FILE, BatchError, BatchStore

WORK_SUBFOLDER = "working-scans"  # the one subfolder of a collection folder for working data
RECORD = ".opticfilm-batch.json"  # what stays of the batch in the collection folder
# Files telling photo managers to skip the subfolder, so its previews are never taken for the
# owner's pictures: GNOME LocalSearch (Tracker) and Nextcloud Memories honour .nomedia,
# PhotoPrism .ppignore. digiKam and Immich honour no marker.
SKIP_MARKERS = ((".nomedia", ""), (".ppignore", "*\n"))
_SMALL = (*(name for name, _ in SKIP_MARKERS), MANIFEST_FILE + ".tmp", LOCK_FILE)
_KNOWN = {*_SMALL, MANIFEST_FILE, "trays"}

NOT_FINISHED = "the collection is not finished"
KEEP_RAW = "Keep raw scans is on"
SCANS_LEFT = "some of its raw scans are still there"


class FolderKept(BatchError):
    """Nothing of the folder was removed; the message says why in plain words."""


def collection_folder(store: BatchStore) -> Path | None:
    """The collection folder holding this batch's working-scans subfolder; None for any other
    batch (the app's old work area, a separate export folder), which Finish treats as before."""
    manifest = store.snapshot()
    directory = store.directory
    if not manifest.work_area or directory.name != WORK_SUBFOLDER:
        return None
    export_dir = manifest.defaults.export_dir
    if not export_dir:
        return None
    expected = Path(export_dir) / manifest.collection if manifest.collection else Path(export_dir)
    if os.path.abspath(expected) != os.path.abspath(directory.parent):
        return None
    return directory.parent


def folder_left(store: BatchStore) -> bool:
    """A finished quick-path collection whose working-scans folder is still there: Finish is
    offered again, and its go removes it."""
    manifest = store.snapshot()
    return (
        manifest.finished
        and not manifest.defaults.keep_raw
        and collection_folder(store) is not None
        and store.directory.is_dir()
    )


def leftovers(directory: Path) -> tuple[str, ...]:
    """What in the folder the app would not remove: anything it did not make, every link, and
    raw scans (``sweep-*``, set-aside ``unused-sweep-*``). Reads the folder, never follows."""
    found = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_symlink() or entry.name not in _KNOWN:
                found.append(entry.name)
            elif entry.name == "trays":
                found.extend(_tray_leftovers(Path(entry.path)))
    return tuple(sorted(found))


def _tray_leftovers(trays: Path) -> list[str]:
    found = []
    for tray in sorted(trays.iterdir()):
        name = f"trays/{tray.name}"
        if tray.is_symlink() or not tray.is_dir():
            found.append(name)
            continue
        for entry in sorted(tray.iterdir()):
            if entry.name != "previews" or entry.is_symlink() or not entry.is_dir():
                found.append(f"{name}/{entry.name}")
                continue
            found.extend(
                f"{name}/previews/{p.name}"
                for p in sorted(entry.iterdir())
                if p.is_symlink() or not p.is_file()
            )
    return found


def _check(store: BatchStore) -> None:
    """Raises FolderKept unless the subfolder may go now. Reads every export back."""
    manifest = store.snapshot()
    if collection_folder(store) is None:
        raise FolderKept(f"{store.directory} is not a collection folder's working scans")
    if not manifest.finished:
        raise FolderKept(NOT_FINISHED)
    if manifest.defaults.keep_raw:
        raise FolderKept(KEEP_RAW)
    if any(not t.raw_removed for t in manifest.trays):
        raise FolderKept(SCANS_LEFT)
    if found := leftovers(store.directory):
        raise FolderKept(f"it holds what the app does not remove: {', '.join(found)}")
    for tray in manifest.trays:
        try:
            export._verify_export(tray, jpeg_only=False)
        except export.ExportVerificationFailed as exc:
            raise FolderKept(
                f"tray {tray.number}, slide {exc.position}: its exported file is changed or missing"
            ) from exc


def remove(directory: Path) -> None:
    """Remove a finished collection's working-scans folder, leaving the hidden record. The batch
    must be closed: its writer lock is taken here. Raises FolderKept, removing nothing, unless
    every check passes; an OSError part way leaves a state ``remove`` completes later."""
    try:
        store = BatchStore.open(directory)
    except BatchError as exc:
        raise FolderKept(str(exc)) from exc
    try:
        _check(store)
        collection = directory.parent
        _write_record(directory / MANIFEST_FILE, collection / RECORD)
        _remove_trays(directory / "trays")
        _remove_small(directory)
        (directory / MANIFEST_FILE).unlink()  # last: until now the finished batch opens
    finally:
        store.close()
    _remove_folder(directory)
    _sync(collection)


def _write_record(manifest: Path, record: Path) -> None:
    """A durable copy of the finished batch file, written before anything of the folder goes."""
    tmp = record.with_name(record.name + ".tmp")
    tmp.write_bytes(manifest.read_bytes())
    with open(tmp, "rb") as handle:
        os.fsync(handle.fileno())
    os.replace(tmp, record)
    _sync(record.parent)


def _remove_trays(trays: Path) -> None:
    if trays.exists():
        shutil.rmtree(trays)  # links were refused above; rmtree never follows one anyway


def _remove_small(directory: Path) -> None:
    """The markers, a stray temporary batch file and the lock file (still held: that is fine)."""
    for name in _SMALL:
        (directory / name).unlink(missing_ok=True)


def _remove_folder(directory: Path) -> None:
    directory.rmdir()  # empty by now; the one step after batch.json is gone


def _sync(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
