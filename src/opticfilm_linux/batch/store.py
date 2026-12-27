"""The on-disk batch: an atomically written manifest plus the tray folder layout.

Every change to the manifest goes through ``BatchStore.update``, which holds one lock, writes a
temporary file, flushes it to disk and renames it into place, so a reader or a crash never sees
a partial manifest.
"""

import dataclasses
import fcntl
import os
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from opticfilm_linux.batch.manifest import (
    MANIFEST_VERSION,
    WORK_AREA_VERSION,
    from_json,
    to_json,
)
from opticfilm_linux.batch.metadata import validate_description
from opticfilm_linux.batch.model import BatchDefaults, BatchManifest, TrayRecord, TrayStage
from opticfilm_linux.batch.rescan import can_fall_back, fallen_back, set_aside_sweeps
from opticfilm_linux.scanner.interrupted import INTERRUPTED_TEXT

MANIFEST_FILE = "batch.json"
LOCK_FILE = "batch.lock"
INTERRUPTED_SCAN = INTERRUPTED_TEXT  # the flag of a tray whose scan was cut off
BatchIdentity = tuple[int, int]  # directory device and inode


class BatchError(ValueError):
    """A batch operation was refused or the batch is missing."""


class BatchLocked(BatchError):
    """Another program or window holds this batch open for writing."""

    def __init__(self, message: str, directory: Path) -> None:
        super().__init__(message)
        self.directory = directory


class BatchStore:
    """One batch folder. A writer holds an exclusive lock on the folder for as long as it is open,
    so two programs can never both change the manifest; readers open it ``readonly`` and always
    see the latest manifest on disk."""

    def __init__(
        self,
        directory: Path,
        manifest: BatchManifest,
        lock_file=None,
        identity: BatchIdentity | None = None,
    ) -> None:
        self.directory = directory
        self.identity = identity
        self._manifest = manifest
        self._lock_file = lock_file
        self._lock = threading.Lock()

    @property
    def readonly(self) -> bool:
        return self._lock_file is None

    @classmethod
    def create(
        cls,
        directory: Path,
        name: str,
        album: str = "",
        date: str | None = None,
        defaults: BatchDefaults | None = None,
        *,
        collection: str = "",
        box: int = 1,
        section: str = "a",
        section_size: int = 140,
        description: str = "",
        work_area: bool = False,
    ) -> "BatchStore":
        directory = directory.resolve()
        _refuse_existing(directory)
        manifest = BatchManifest(
            name=name,
            album=album,
            date=date,
            defaults=defaults or BatchDefaults(),
            collection=collection,
            box=box,
            section=section,
            section_size=section_size,
            description=validate_description(description),
            work_area=work_area,
            version=WORK_AREA_VERSION if work_area else MANIFEST_VERSION,
        )
        directory.mkdir(parents=True, exist_ok=True)
        identity = _directory_identity(directory)
        lock_file = _acquire_lock(directory)
        store = cls(directory, manifest, lock_file, identity)
        try:
            store.check_identity()
            _refuse_existing(directory)  # another creator may have finished before the lock
            store._write(manifest)
        except BaseException:
            store.close()
            raise
        return store

    @classmethod
    def open(
        cls,
        directory: Path,
        readonly: bool = False,
        *,
        expected_identity: BatchIdentity | None = None,
    ) -> "BatchStore":
        directory = directory.resolve()
        if not (directory / MANIFEST_FILE).is_file():
            raise BatchError(f"batch not found in {directory}")
        identity = None
        if not readonly:
            # Opening the lock file can already change the directory.
            if expected_identity is not None:
                _check_identity(directory, expected_identity)
                identity = expected_identity
            else:
                identity = _directory_identity(directory)
        lock_file = None if readonly else _acquire_lock(directory)
        try:
            if identity is not None:
                _check_identity(directory, identity)
                _check_writable(directory)
            return cls(directory, _read_manifest(directory), lock_file, identity)
        except BaseException:
            _release_lock(lock_file)
            raise

    def check_identity(self) -> None:
        """Verify the directory used to acquire the writer lock before starting recovery."""
        if self.identity is not None:
            _check_identity(self.directory, self.identity)

    def close(self) -> None:
        """Release the writer lock (a no-op for read-only stores)."""
        _release_lock(self._lock_file)
        self._lock_file = None

    def __enter__(self) -> "BatchStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def snapshot(self) -> BatchManifest:
        if self.readonly:
            return _read_manifest(self.directory)
        with self._lock:
            return self._manifest

    def update(self, change: Callable[[BatchManifest], BatchManifest]) -> BatchManifest:
        if self.readonly:
            raise BatchError("this batch is open read-only")
        with self._lock:
            new = _invalidate_changed_sweeps(self._manifest, change(self._manifest))
            if new != self._manifest:
                self._write(new)
                self._manifest = new
            return new

    def update_tray_if(
        self, number: int, condition: Callable[[TrayRecord], bool], **changes
    ) -> bool:
        """Change one tray only if ``condition`` holds for it *now* (checked under the lock)."""
        applied = False

        def change(manifest: BatchManifest) -> BatchManifest:
            nonlocal applied
            tray = next((t for t in manifest.trays if t.number == number), None)
            if tray is None:
                raise BatchError(f"no tray {number} in this batch")
            if not condition(tray):
                return manifest
            applied = True
            trays = tuple(
                dataclasses.replace(t, **changes) if t.number == number else t
                for t in manifest.trays
            )
            return dataclasses.replace(manifest, trays=trays)

        self.update(change)
        return applied

    def update_tray(self, number: int, **changes) -> BatchManifest:
        """Change fields of one tray (``dataclasses.replace`` semantics)."""
        self.update_tray_if(number, lambda _tray: True, **changes)
        return self.snapshot()

    def tray_dir(self, number: int) -> Path:
        return self.directory / "trays" / f"{number:04d}"

    def sweep_dir(self, number: int, version: int) -> Path:
        return self.tray_dir(number) / f"sweep-{version}"

    def sweep_tmp_dir(self, number: int, version: int) -> Path:
        return self.tray_dir(number) / f"sweep-{version}.tmp"

    def preview_path(self, number: int, position: int, kind: Literal["before", "after"]) -> Path:
        return self.tray_dir(number) / "previews" / f"{position:02d}-{kind}.jpg"

    def master_path(self, number: int, position: int) -> Path:
        """The lossless "after" of the last full render, which quick turns are made from."""
        return self.tray_dir(number) / "previews" / f"{position:02d}-master.png"

    def recover_interrupted(self) -> tuple[int, ...]:
        """Apply the crash-recovery rules; return the trays waiting for enhancement."""

        def recover(manifest: BatchManifest) -> BatchManifest:
            return dataclasses.replace(
                manifest,
                trays=tuple(
                    fallen_back(tray) if tray.number in returning else _recovered(tray)
                    for tray in manifest.trays
                ),
            )

        returning = set()
        for tray in self.snapshot().trays:
            cut_off = tray.stage in (TrayStage.SCANNING, TrayStage.FAILED)
            if cut_off and can_fall_back(self.tray_dir(tray.number), tray):
                set_aside_sweeps(self.tray_dir(tray.number), tray.before_rescan.sweep_version)
                returning.add(tray.number)
        manifest = self.update(recover)
        for tray in manifest.trays:
            self._remove_tmp_sweeps(tray.number)
        return tuple(t.number for t in manifest.trays if t.stage is TrayStage.SCANNED)

    def _remove_tmp_sweeps(self, number: int) -> None:
        tray_dir = self.tray_dir(number)
        if not tray_dir.is_dir():
            return
        for path in tray_dir.glob("sweep-*.tmp"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)

    def _write(self, manifest: BatchManifest) -> None:
        path = self.directory / MANIFEST_FILE
        tmp = path.with_name(MANIFEST_FILE + ".tmp")
        try:
            with open(tmp, "w") as handle:
                handle.write(to_json(manifest))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
            directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise


def _invalidate_changed_sweeps(before: BatchManifest, after: BatchManifest) -> BatchManifest:
    """A new raw payload cannot inherit or install an empty-frame confirmation."""
    versions = {tray.number: tray.sweep_version for tray in before.trays}
    trays = tuple(
        dataclasses.replace(
            tray,
            slides=tuple(
                dataclasses.replace(slide, empty_confirmed=None, blank_fingerprint="")
                for slide in tray.slides
            ),
        )
        if tray.number in versions and tray.sweep_version > versions[tray.number]
        else tray
        for tray in after.trays
    )
    return dataclasses.replace(after, trays=trays)


def _read_manifest(directory: Path) -> BatchManifest:
    try:
        return from_json((directory / MANIFEST_FILE).read_text())
    except FileNotFoundError as exc:
        raise BatchError(f"batch not found in {directory}") from exc


def _refuse_existing(directory: Path) -> None:
    if (directory / MANIFEST_FILE).exists():
        raise BatchError(f"a batch already exists in {directory}")


def _directory_identity(directory: Path) -> BatchIdentity:
    info = directory.stat()
    return info.st_dev, info.st_ino


def _check_identity(directory: Path, expected: BatchIdentity) -> None:
    if _directory_identity(directory) != expected:
        raise BatchError(f"the batch folder has changed ({directory}). Open the batch manually.")


def _check_writable(directory: Path) -> None:
    """A folder that refuses new files cannot take a manifest change or a scan."""
    try:
        handle, name = tempfile.mkstemp(dir=directory, prefix=".write-check-")
        try:
            os.close(handle)
        finally:
            os.unlink(name)
    except OSError as exc:
        raise BatchError(f"cannot write in the batch folder {directory}") from exc


def _acquire_lock(directory: Path):
    handle = open(directory / LOCK_FILE, "w")  # noqa: SIM115 - held until the store closes
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        message = f"this batch is in use by another program or window; close it first ({directory})"
        raise BatchLocked(message, directory) from exc
    return handle


def _release_lock(handle) -> None:
    if handle is not None:
        fcntl.flock(handle, fcntl.LOCK_UN)
        handle.close()


def is_interrupted(tray: TrayRecord) -> bool:
    """A tray whose scan was cut off: whatever it holds is partial, and only a rescan clears it."""
    return tray.stage is TrayStage.FAILED and (tray.error or "").startswith(INTERRUPTED_SCAN)


def _recovered(tray: TrayRecord) -> TrayRecord:
    if tray.stage is TrayStage.FAILED and tray.before_rescan is not None:
        return dataclasses.replace(tray, before_rescan=None)  # nothing earlier to return to
    if tray.stage is TrayStage.SCANNING:
        return dataclasses.replace(
            tray, stage=TrayStage.FAILED, error=INTERRUPTED_SCAN, before_rescan=None
        )
    if tray.stage is TrayStage.ENHANCING:
        return dataclasses.replace(tray, stage=TrayStage.SCANNED)
    return tray
