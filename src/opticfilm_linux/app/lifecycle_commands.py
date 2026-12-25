"""Opening, creating and closing a batch for the controller.

Kept apart from scans and long jobs. A change of batch reserves ownership under the
controller's lock (``_lifecycle_pending``), cancels a holder move that has not started, and runs
on the command worker without the state lock held.
"""

import dataclasses
import logging
from collections.abc import Callable
from pathlib import Path

from opticfilm_linux.app import quick_batch
from opticfilm_linux.app.auto import MISSING_DESTINATION
from opticfilm_linux.app.batch_rules import check_export_directory
from opticfilm_linux.app.prefs import remember_writable
from opticfilm_linux.app.selection import Selection
from opticfilm_linux.app.state import Banner, LayoutCommit, SwitchCarry
from opticfilm_linux.batch.metadata import checked_meta
from opticfilm_linux.batch.model import BatchDefaults, SlotOrientation
from opticfilm_linux.batch.store import MANIFEST_FILE, BatchError, BatchIdentity, BatchStore
from opticfilm_linux.output import Format, JpegSize
from opticfilm_linux.scanner.holder_latch import HolderLatch

log = logging.getLogger(__name__)

SLOT_ROWS = 4  # the new-batch form shows the first four holder slots


def _form_defaults(base: BatchDefaults | None, **form) -> BatchDefaults:
    """The form's values over ``base`` (a switch keeps every value the form does not show)."""
    if base is None:
        return BatchDefaults(**form)
    rows = {slot.position for slot in form["slots"]}
    kept = tuple(s for s in base.slots if s.position > SLOT_ROWS and s.position not in rows)
    slots = tuple(sorted((*form["slots"], *kept), key=lambda slot: slot.position))
    return dataclasses.replace(base, **{**form, "slots": slots})


def _check_destination(directory: Path, export_dir: str, auto_export: bool) -> None:
    if auto_export and not export_dir.strip():
        raise BatchError(MISSING_DESTINATION)
    if export_dir:
        check_export_directory(directory, Path(export_dir))


def _checked(date, description, directory: Path, export_dir: str, auto_export: bool):
    """The date and description as they will be stored; refuses a destination that cannot work."""
    meta = checked_meta(date, description)
    _check_destination(directory, export_dir, auto_export)
    return meta


def _check_library(library: Path | None, directory: Path) -> None:
    """On the worker, at create: the drive may have gone or the folder become a link since the
    form looked."""
    if library is not None:
        if directory != library / directory.parent.name / quick_batch.WORK_SUBFOLDER:
            raise BatchError(f"{directory} is not a collection folder's working scans")
        problem = quick_batch.place_problem(library, directory.parent.name)
        if problem:
            raise BatchError(problem)


def _target(directory: Path, library: Path | None) -> Path:
    """Where the batch goes, after the checks that must be made again at create."""
    _check_library(library, directory)
    return directory


def _layout(collection: str, box: int, section: str, section_size: int, work_area: bool) -> dict:
    """The filing fields of a new batch, and whether it is cleaned by finishing."""
    return {
        "collection": collection,
        "box": box,
        "section": section,
        "section_size": section_size,
        "work_area": work_area,
    }


def _marked(store: BatchStore, library: Path | None) -> BatchStore:
    """A quick-path batch's working-scans subfolder gets the photo managers' skip markers, before
    any preview is written."""
    if library is not None:
        quick_batch.mark_working_folder(store.directory)
    return store


class LifecycleCommands:
    """Mixed into ``Controller``, whose lock, session, workers and counters it uses."""

    def new_batch(
        self,
        directory: Path,
        name: str,
        album: str,
        date: str | None,
        dpi: int,
        rotation: int = 0,
        mirror: bool = False,
        slots: tuple[SlotOrientation, ...] = (),
        *,
        export_dir: str = "",
        export_format: Format = "jpeg",
        jpeg_size: JpegSize = "full",
        auto_export: bool = False,
        keep_raw: bool = False,
        collection: str = "",
        box: int = 1,
        section: str = "a",
        section_size: int = 140,
        description: str = "",
        base: BatchDefaults | None = None,
        library: Path | None = None,  # the quick path's base directory: see _check_library
        work_area: bool = False,  # a quick-path batch, cleaned by Finish collection
    ) -> int:
        def job() -> None:
            target = _target(directory, library)
            when, text = _checked(date, description, directory, export_dir, auto_export)
            layout = _layout(collection, box, section, section_size, work_area)
            defaults = _form_defaults(
                base,
                dpi=dpi,
                rotation=rotation,
                mirror=mirror,
                slots=slots,
                export_dir=export_dir,
                export_format=export_format,
                jpeg_size=jpeg_size,
                auto_export=auto_export,
                keep_raw=keep_raw,
            )
            store = self._replace_batch(
                lambda: BatchStore.create(
                    target, name, album, when, defaults, description=text, **layout
                )
            )
            self._commit_layout(_marked(store, library))

        return self._run_lifecycle(job, "Could not create the batch", created=True)

    def _commit_layout(self, store: BatchStore) -> None:
        """Publish the filing fields that a create or Finish box has just stored."""
        manifest = store.snapshot()
        with self._lock:
            previous = self._layout_commit
            self._layout_commit = LayoutCommit(
                previous.revision + 1 if previous else 1,
                manifest.collection,
                manifest.album,
                manifest.section,
                manifest.section_size,
                manifest.box,
            )

    def open_batch(self, directory: Path, readonly: bool = False) -> int:
        return self._run_lifecycle(
            lambda: self._open_directory(directory, readonly), "Could not open the batch"
        )

    def reopen_batch(self, directory: Path, identity: BatchIdentity | None = None) -> int:
        """Open the batch last written to again: never create one, never fall back to reading."""
        if not directory.is_absolute():
            return 0

        def job() -> None:
            if not (directory / MANIFEST_FILE).is_file():
                text = (
                    f"The last batch, {directory.name}, could not be found. "
                    "Open another or create one."
                )
                self._set(_banner=Banner(text))
                return
            if identity is None:
                raise BatchError(
                    f"the identity of the last batch, {directory.name}, could not be verified. "
                    "Open the batch manually."
                )
            self._replace_batch(lambda: BatchStore.open(directory, expected_identity=identity))

        return self._run_lifecycle(job, "Could not open the batch")

    def _open_directory(self, directory: Path, readonly: bool = False) -> None:
        """Runs on the command worker."""
        self._replace_batch(lambda: BatchStore.open(directory, readonly=readonly), readonly)

    def close_batch(self) -> int:
        return self._run_lifecycle(self._detach, "Could not close the batch")

    def _run_lifecycle(self, job: Callable[[], None], message: str, created: bool = False) -> int:
        """Reserve batch ownership until the queued change has completely finished.

        Returns the change's ticket, a counting number (0 when refused for a running holder
        move). ``created``: the job attaches a new batch, and says so once it has."""
        self._cancel_queued_holder()
        with self._lock:
            if self._holder_busy:
                ticket = 0
            else:
                self._lifecycle_pending += 1
                self._lifecycle_ticket += 1
                ticket = self._lifecycle_ticket

                def run() -> None:
                    job()
                    if created:
                        self._mark_created(ticket)

                # Submitted under the lock so queue order is ticket order. Only the queueing
                # happens here: the job runs on the worker, which waits for this lock if it needs
                # it, and submit() neither blocks nor calls back into the controller.
                future = self._run(run, message, droppable=True)
        if ticket == 0:
            self._set(_banner=Banner("Wait for the eject/load to finish"))
            return 0
        # Draining jobs and opening/closing hardware run without the state lock.
        self._track(future, self._lifecycle_finished)
        return ticket

    def _lifecycle_finished(self) -> None:
        with self._lock:
            self._lifecycle_pending -= 1
            self._lifecycle_done += 1

    def _replace_batch(
        self, make_store: Callable[[], BatchStore], readonly: bool = False
    ) -> BatchStore:
        """Close the open batch, open the next; the Eject-button watcher stays stopped between."""
        self._detach(restore_watch=False)  # the next open steps it aside again at once
        try:
            store = make_store()
        except BaseException:
            self._restore_eject_watch()
            raise
        self._attach(store, readonly)
        if not readonly and self._reopen_prefs is not None:
            remember_writable(self._reopen_prefs(), store.directory, store.identity)
        return store

    def _detach(self, restore_watch: bool = True, carry: SwitchCarry | None = None) -> None:
        """``carry`` is published with the session gone, never before it and never after."""
        self._stop_jobs()  # a job writes through the store, so it must finish before it closes
        current = self._session
        if current and current.runner and current.runner.scan_pending():
            self._remember_holder_latch(HolderLatch.UNKNOWN)
        with self._lock:
            session, self._session = self._session, None
            self._switch_carry = carry
            self._reset_load_phase()
            self._reset_load_scan()
            self._forget_scan_openings()
        if session is not None:
            if session.poller is not None:
                self._watch_poller = session.poller  # a read-only session keeps the earlier one
                session.poller.close()
            if session.runner is not None:
                session.runner.stop()
                self._drain_events(session)  # failed scans must persist before dropping the session
            session.store.close()
            if self._eject_watch is not None:
                self._wait_scanner_idle()
        try:
            self._latch_pool.submit(lambda: None).result()
        except Exception:
            log.exception("could not finish queued holder latch persistence")
        if restore_watch:
            self._restore_eject_watch()
        with self._lock:
            self._selected = None
            self._follow_pending = None
            self._selection = Selection()
            self._selection_order = ()
            self._manifest = None
            self._state = self._banner_only()
