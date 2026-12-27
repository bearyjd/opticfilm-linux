"""Review, export and automatic-job commands for the window controller."""

from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from opticfilm_linux.app.batch_rules import check_export_directory
from opticfilm_linux.app.holder import WAIT_BATCH
from opticfilm_linux.app.messages import meta_update_text
from opticfilm_linux.app.raw import cleanup_pending
from opticfilm_linux.app.state import Banner
from opticfilm_linux.batch.export import clear_exported
from opticfilm_linux.batch.layout import advance_section
from opticfilm_linux.batch.meta_sync import (
    MetaUpdateProgress,
    out_of_date_keys,
    update_exported_metadata,
)
from opticfilm_linux.batch.model import Mode, SlideSettings, SlideStatus
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchError, BatchStore
from opticfilm_linux.output import Format, JpegSize

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from opticfilm_linux.app.controller import _Session


# The window's actions that would reach the next section before the owner has seen it.
OFF_WHILE_CLOSING = {"can_finish_box": False, "can_scan": False, "can_load_and_scan": False}


class ReviewCommands:
    def scan(self) -> None:
        with self._lock:
            runner = self._session.runner if self._session is not None else None
            if self._scans_queued or (runner is not None and runner.scan_pending()):
                self._banner = Banner("Wait for the scan or section change to finish")
                return  # a second press (a key, a double click) while one is queued or running
            skipped = self._take_scan_openings()  # fixed now: a later choice cannot change it
        self._reserved_scan(
            lambda runner: runner.scan_tray(skipped=skipped), "Could not start a scan"
        )

    def rescan(self, number: int) -> None:
        def job(runner: BatchRunner) -> None:
            with self._lock:
                if number in self._auto_active:
                    raise BatchError("Wait for this tray’s automatic export to finish")
            self._drop_progress(number)
            return runner.rescan_tray(number)

        self._reserved_scan(job, f"Could not re-scan tray {number}")

    def set_tray_mode(self, number: int, mode: Mode) -> None:
        def job(runner: BatchRunner) -> None:
            with self._lock:
                if number in self._auto_active:
                    raise BatchError("Wait for this tray’s automatic export to finish")
            self._note_edit((number,))
            runner.set_tray_mode(number, mode)

        self._run_writer(job, f"Could not change mode of tray {number}")

    def _section_refusal(self, reserved: bool = False) -> str | None:
        """Called under the controller lock before reserving the transition."""
        if self._lifecycle_pending or self._closing.is_set():
            return WAIT_BATCH
        session = self._session
        runner = session.runner if session is not None else None
        if self._holder_busy:
            return "Wait for the eject/load to finish"
        if self._scans_queued > int(reserved) or (runner is not None and runner.scan_pending()):
            return "Wait for the scan or section change to finish"
        if self._long_jobs or self._job_futures:
            return "Wait for the export or disk-space job to finish"
        if self._updating or self._enhancing or (runner is not None and runner.work_pending()):
            return "Wait for enhancement to finish"
        return None

    def finish_box(self, next_box: bool = True) -> None:
        with self._lock:
            refusal = self._section_refusal()
            if refusal is None:
                self._scans_queued += 1  # reserve while queued, including against holder moves
                self._section_pending = True
                # Shown off at once: no refresh publishes while the section is written.
                self._state = dataclasses.replace(self._state, **OFF_WHILE_CLOSING)
        if refusal is not None:
            self._set(_banner=Banner(refusal))
            return
        reserved, advanced = True, False

        def release() -> None:
            nonlocal reserved
            with self._lock:
                if reserved:
                    self._scans_queued -= 1
                    if advanced:
                        self._selected = None  # also drops a tray clicked while closing
                        self._section_revision += 1
                    self._section_closing = False  # one lock: shown only once it is all done
                    self._section_pending = False
                    reserved = False

        def job(_runner: BatchRunner) -> None:
            nonlocal advanced
            try:
                with self._lock:
                    refusal = self._section_refusal(reserved=True)
                    session = self._session
                if refusal is not None:
                    raise BatchError(refusal)
                if session is None:
                    raise BatchError("no batch is open")
                # No refresh until the job ends: the new section never shows the old tray or
                # still-disabled buttons. A refused advance leaves the selection alone.
                self._set(_section_closing=True)
                advance_section(session.store, next_box=next_box)
                advanced = True
                self._commit_layout(session.store)
            finally:
                release()

        future = None
        try:
            future = self._run_writer(job, "Could not finish the section")
        finally:
            self._track(future, release)  # also release when writer validation skips the job

    def select_tray(self, number: int) -> None:
        self._set(_selected=number)

    # -- review --------------------------------------------------------------------------

    def set_status(self, number: int, position: int, status: SlideStatus) -> None:
        def job(runner: BatchRunner) -> None:
            self._note_edit((number,))
            runner.set_slide_status(number, position, status)
            session = self._session
            if session is not None:
                with self._lock:
                    self._auto_due.add(number)
                self._submit_auto_due()

        self._run_writer(job, f"Could not change slide {position} of tray {number}")

    def confirm_empty_frames(
        self, number: int, expected_positions, *, expected_fingerprints, expected_sweep_version: int
    ) -> None:
        expected_positions = tuple(expected_positions)
        expected_fingerprints = dict(expected_fingerprints)

        def job(runner: BatchRunner) -> None:
            from opticfilm_linux.batch.review import confirm_empty_frames

            session = self._session
            if session is None:
                return
            confirm_empty_frames(
                session.store,
                number,
                expected_positions,
                expected_fingerprints=expected_fingerprints,
                expected_sweep_version=expected_sweep_version,
            )
            with self._lock:
                self._auto_due.add(number)
            self._submit_auto_due()

        self._run_writer(job, f"Could not confirm empty frames of tray {number}")

    def edit_slide(self, number: int, position: int, settings: SlideSettings) -> None:
        self._run_writer(
            lambda runner: self._edit(runner, number, position, settings),
            f"Could not adjust slide {position} of tray {number}",
        )

    def adjust_slide(
        self, number: int, position: int, changes: Mapping[str, float | int | None]
    ) -> None:
        """Change only the named ``SlideSettings`` fields, merged with what is stored now."""

        def job(runner: BatchRunner) -> None:
            current = self._slide_settings(number, position)
            self._edit(runner, number, position, dataclasses.replace(current, **changes))

        self._run_writer(job, f"Could not adjust slide {position} of tray {number}")

    def rotate(self, number: int, position: int, quarter_turns: int) -> None:
        def job(runner: BatchRunner) -> None:
            current = self._slide_settings(number, position)
            # the slide is flipped after it is turned: on screen, a flipped turn runs backwards
            step = -90 if current.mirror else 90
            turned = (current.rotation + step * quarter_turns) % 360
            self._edit(runner, number, position, dataclasses.replace(current, rotation=turned))

        self._run_writer(job, f"Could not rotate slide {position} of tray {number}")

    def mirror(self, number: int, position: int) -> None:
        """Flip the slide left-right, or back: toggles what is stored when the job runs."""

        def job(runner: BatchRunner) -> None:
            current = self._slide_settings(number, position)
            flipped = dataclasses.replace(current, mirror=not current.mirror)
            self._edit(runner, number, position, flipped)

        self._run_writer(job, f"Could not mirror slide {position} of tray {number}")

    def set_batch_orientation(self, rotation: int, mirror: bool) -> None:
        """Turn and flip every slide of the batch; trays that cannot follow are named."""
        from opticfilm_linux.app import controller

        def job(runner: BatchRunner) -> None:
            manifest = self._open_store().snapshot()
            defaults = manifest.defaults
            if (
                manifest.first_tray_released
                and self._automatic_batch(manifest)
                and (rotation, mirror) != (defaults.rotation, defaults.mirror)
            ):
                raise BatchError("Batch orientation cannot change after releasing the first tray")
            self._note_edit(t.number for t in manifest.trays)
            skipped = runner.set_batch_orientation(rotation, mirror)
            if skipped:
                self._set(_banner=Banner(controller._skipped_text(skipped)))

        self._run_writer(job, "Could not change the batch orientation")

    def reset_slide(self, number: int, position: int) -> None:
        self.edit_slide(number, position, SlideSettings())

    def accept_all(self) -> None:
        def job(runner: BatchRunner) -> None:
            runner.accept_all()
            session = self._session
            if session is not None:
                blocked = tuple(
                    t.number
                    for t in session.store.snapshot().trays
                    if t.auto == "blocked" and self._auto_pipeline(session.store)._eligible(t)
                )
                with self._lock:
                    self._auto_due.update(blocked)
                self._submit_auto_due()

        self._run_writer(job, "Could not accept all slides")

    def _edit(
        self, runner: BatchRunner, number: int, position: int, settings: SlideSettings
    ) -> None:
        key = (number, position)
        self._note_edit((number,))
        with self._lock:
            self._updating = self._updating | {key}
        try:
            runner.edit_slide(number, position, settings)
        except Exception:
            with self._lock:
                self._updating = self._updating - {key}
            raise

    def _slide_settings(self, number: int, position: int) -> SlideSettings:
        session = self._session
        if session is None:
            raise BatchError("no batch is open")
        for tray in session.store.snapshot().trays:
            for slide in tray.slides:
                if (tray.number, slide.position) == (number, position):
                    return slide.settings
        raise BatchError(f"no slide {position} in tray {number}")

    # -- export and free disk space ------------------------------------------------------

    def set_export_settings(self, directory: Path, fmt: Format, jpeg_size: JpegSize) -> None:
        def job(_runner: BatchRunner) -> None:
            self._save_export_settings(directory, fmt, jpeg_size)
            self._run_writer(retry, "Could not resume automatic export", pool=self._jobs)

        def retry(_runner: BatchRunner) -> None:
            # Finish any active automatic job before rearming its failed tray.
            session = self._session
            if session is not None and session.auto_export:
                retry = self._auto_pipeline(session.store).retry_missing_destination()
                with self._lock:
                    self._auto_due.update(retry)
                self._submit_auto_due()

        self._run_writer(job, "Could not save export settings")

    @staticmethod
    def _automatic_batch(manifest) -> bool:
        return manifest.defaults.auto_export or any(
            tray.auto not in ("", "off") for tray in manifest.trays
        )

    def _save_export_settings(self, directory: Path, fmt: Format, jpeg_size: JpegSize) -> None:
        store = self._open_store()
        check_export_directory(store.directory, directory)

        def change(manifest):
            defaults = dataclasses.replace(
                manifest.defaults, export_dir=str(directory), export_format=fmt, jpeg_size=jpeg_size
            )
            if (
                manifest.first_tray_released
                and self._automatic_batch(manifest)
                and defaults != manifest.defaults
            ):
                raise BatchError("Export settings cannot change after releasing the first tray")
            return dataclasses.replace(manifest, defaults=defaults)

        store.update(change)

    def export(self, directory: Path, fmt: Format, jpeg_size: JpegSize = "full") -> None:
        from opticfilm_linux.app import controller

        def job(_runner: BatchRunner) -> None:
            controller.run_export(
                self._open_store(),
                directory,
                fmt,
                self._cancel_export,
                lambda view: self._set(_export=view),
                jpeg_size=jpeg_size,
            )
            session = self._session
            if session is not None and session.auto_export and not self._cancel_export.is_set():
                retry = self._auto_pipeline(session.store).retry_completed_exports()
                with self._lock:
                    self._auto_due.update(retry)
                self._submit_auto_due()

        if not self._closing.is_set():
            self._cancel_export.clear()  # at submit: a queued job must not undo a later cancel
        self._after_pending_commands(
            job,
            "Could not export",
            prepare=lambda _runner: self._save_export_settings(directory, fmt, jpeg_size),
        )

    def reexport_all_accepted(self) -> None:
        """After confirmation, let the next export rewrite accepted slides."""

        def job(_runner: BatchRunner) -> None:
            clear_exported(self._open_store())
            self._set(_export=None)

        self._after_pending_commands(job, "Could not prepare re-export")

    def update_exported_metadata(self) -> None:
        """The owner's "Update JPEGs" button: put the current description and date into every
        exported JPEG that does not carry them yet, without re-encoding. It runs as a job like
        an export (it blocks scanning and holder moves until it ends) and can be stopped."""

        def progress(update: MetaUpdateProgress) -> None:
            self._set(_banner=Banner(f"Updating JPEGs: {update.done} of {update.total}"))
            self._rebuild()

        # made now, not when the job starts: a Stop pressed while it still waits is not lost
        cancel = self._manual_meta_cancel = threading.Event()

        def job(_runner: BatchRunner) -> None:
            if self._closing.is_set():
                cancel.set()
            self._set(
                _banner=Banner("Updating the description and date in exported JPEGs"),
                _manual_meta_running=True,
            )
            self._rebuild()
            try:
                result = update_exported_metadata(
                    self._open_store(), on_progress=progress, cancel=cancel
                )
            finally:
                self._set(_manual_meta_running=False)
            self._set(_banner=Banner(*meta_update_text(result)))
            self._rebuild()

        self._after_pending_commands(job, "Could not update the exported JPEGs")

    def cancel_metadata_update(self) -> None:
        """Stop an update of exported JPEGs after the file it is on. An automatic one then stays
        stopped until the next description or date edit."""
        with self._lock:
            self._meta_owner_stop = True
            self._manual_meta_cancel.set()
            self._meta_cancel.set()

    # -- the automatic update ------------------------------------------------------------
    # It is a low-priority job on its own worker, not counted as an export: it never makes
    # Load & scan, Eject, Scan or an export wait. Any of those cancels it after the file it is
    # on (``_pause_metadata_update``); it is then due again and resumes when nothing is using
    # the scanner or the jobs worker, rewriting only the files not yet done.

    def _queue_metadata_update_if_due(self) -> None:
        """After an edit (or turning the setting on): mark the update due if some exported
        JPEG is out of date, and start it if nothing is in the way."""
        with self._lock:
            session = self._session
            if not self._update_metadata or session is None or session.runner is None:
                return
        if out_of_date_keys(session.store.snapshot()):
            with self._lock:
                self._meta_update_due = True
                self._meta_owner_stop = False
            self._resume_metadata_update()

    def _resume_metadata_update(self) -> None:
        """Start the due update when idle. One update runs at a time; an edit made meanwhile
        only keeps it due, so any number of edits cost at most one more pass."""
        with self._lock:
            session = self._session
            runner = session.runner if session is not None else None
            if not self._meta_update_due or not self._update_metadata or runner is None:
                return
            if self._meta_update_active or self._closing.is_set() or self._meta_owner_stop:
                return
            if (
                self._holder_busy
                or self._lifecycle_pending
                or self._scans_queued
                or self._long_jobs
                or self._job_futures
                or runner.scan_pending()
            ):
                return  # stays due; the next drain asks again
            self._meta_update_due = False
            self._meta_update_active = True
            self._meta_idle.clear()  # before the job exists: a waiter can never miss it
            cancel = self._meta_cancel = threading.Event()
        future = self._run(
            lambda: self._run_automatic_metadata_update(session, cancel),
            "Could not update the exported JPEGs",
            pool=self._meta_pool,
        )
        if future is None:  # shut down meanwhile
            self._finish_metadata_update(cancel)
        else:  # a job cancelled before it started (shutdown) never reaches its own finish
            future.add_done_callback(
                lambda done: self._finish_metadata_update(cancel) if done.cancelled() else None
            )

    def _run_automatic_metadata_update(self, session, cancel: threading.Event) -> None:
        try:
            store = session.store
            if self._session is not session or not out_of_date_keys(store.snapshot()):
                return

            def progress(update: MetaUpdateProgress) -> None:
                self._meta_banner(
                    f"Updating metadata in exported JPEGs: {update.done} of {update.total}"
                )

            self._meta_banner("Updating metadata in exported JPEGs")
            result = update_exported_metadata(store, on_progress=progress, cancel=cancel)
            with self._lock:
                stopped_by_owner = self._meta_owner_stop
            if cancel.is_set() and stopped_by_owner and not result.failed:
                self._meta_banner("Metadata update stopped; press Update JPEGs to continue")
            elif cancel.is_set() and not result.failed:
                self._meta_banner(
                    "Metadata update paused; it continues when the scanner and exports are free"
                )
            else:
                message, detail = meta_update_text(result)
                self._meta_banner(message, detail, force=bool(result.failed))
        finally:
            self._finish_metadata_update(cancel)

    def _finish_metadata_update(self, cancel: threading.Event) -> None:
        with self._lock:
            self._meta_update_active = False
            self._meta_idle.set()
            if cancel.is_set() and not self._meta_owner_stop and not self._closing.is_set():
                self._meta_update_due = True  # stopped for something else: resume later
        self._rebuild()

    def _meta_banner(self, message: str, detail: str = "", force: bool = False) -> None:
        """A banner of the automatic update: it never hides another message unless it is a
        failure report."""
        with self._lock:
            current = self._banner
            ours = current is not None and current.message.startswith(
                ("Updating metadata", "Metadata update", "Description and date")
            )
            if force or current is None or ours:
                self._banner = Banner(message, detail)
        self._rebuild()

    def _pause_metadata_update(self, wait: bool = False) -> None:
        """Something that needs the scanner or the jobs worker was requested: stop the
        automatic update after its current file (it resumes later). ``wait``: until it ends."""
        with self._lock:
            if not self._meta_update_active:
                return
            self._meta_cancel.set()
        # Wait until it has really ended, however long its current file takes: an export or a
        # holder move must never run beside a rewrite. (``_meta_idle`` is cleared under the
        # lock together with ``_meta_update_active``, so no start can slip past this wait.)
        while wait and not self._meta_idle.wait(30):
            log.warning("still waiting for the metadata update to stop after its file")

    def cancel_export(self) -> None:
        self._cancel_export.set()

    def dismiss_export(self) -> None:
        self._set(_export=None)

    def request_free_space(self) -> None:
        from opticfilm_linux.app import controller

        self._after_pending_commands(
            lambda _runner: self._set(
                _free_space=controller.free_space_candidates(self._open_store())
            ),
            "Could not check disk space",
        )

    def confirm_free_space(self) -> None:
        """Remove the raw scans of exactly the trays the owner was shown, once."""
        from opticfilm_linux.app import controller

        def job(_runner: BatchRunner) -> None:
            view = self._free_space
            if view is None or not view.trays:
                raise BatchError("check which trays can be freed before removing anything")
            if view.running or view.freed is not None or view.message:
                return  # a second click: already running or done
            session = self._session
            try:
                controller.run_free_space(
                    self._open_store(),
                    self._cancel_free,
                    lambda update: self._set(_free_space=update),
                    tuple(number for number, _ in view.trays),
                    release_first=False,
                    sweeps=dict(view.sweeps),
                )
            finally:
                if session is not None:
                    self._resume_auto_backlog(session)

        if not self._closing.is_set():
            self._cancel_free.clear()
        self._after_pending_commands(job, "Could not free disk space")

    def _after_pending_commands(
        self,
        job: Callable[[BatchRunner], None],
        message: str,
        prepare: Callable[[BatchRunner], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        """Queue a long job behind every command already submitted (an edit made a moment
        ago must be stored before an export reads the slides), then run it on the jobs worker."""
        with self._lock:
            self._long_jobs += 1  # count the job before it reaches the jobs worker

        handed_over = threading.Event()

        def handover(runner: BatchRunner) -> None:
            self._pause_metadata_update(wait=True)  # never beside an export or other long job
            if prepare is not None:
                prepare(runner)
            future = self._run_writer(job, message, pool=self._jobs)
            handed_over.set()
            if on_finished is not None:
                self._track(future, on_finished)

        def finished() -> None:
            self._long_job_handed_over()
            if on_finished is not None and not handed_over.is_set():
                on_finished()

        future = self._run_writer(handover, message)
        self._track(future, finished)

    def _long_job_handed_over(self) -> None:
        with self._lock:
            self._long_jobs -= 1

    def cancel_free_space(self) -> None:
        self._cancel_free.set()

    def dismiss_free_space(self) -> None:
        self._set(_free_space=None)

    def _open_store(self) -> BatchStore:
        session = self._session
        if session is None:
            raise BatchError("no batch is open")
        return session.store

    def _auto_pipeline(self, store: BatchStore):
        from opticfilm_linux.app import controller

        return controller.AutoPipeline(store, cancel=self._cancel_auto, on_update=self._rebuild)

    def _submit_auto_due(self) -> None:
        """Leave the event lock before handing any job to the command/jobs workers."""
        with self._lock:
            session = self._session
            due, self._auto_due = self._auto_due, set()
            if session is None or session.runner is None or self._cancel_auto.is_set():
                return
            if not due:
                return
        if not session.auto_export:

            def filter_due(_runner: BatchRunner) -> None:
                eligible = {
                    t.number
                    for t in session.store.snapshot().trays
                    if t.raw_removed
                    and t.auto == "verified"
                    and not cleanup_pending(session.store, t)
                }
                self._schedule_auto(session, due & eligible)

            self._run_writer(filter_due, "Could not check automatic cleanup")
            return
        self._schedule_auto(session, due)

    def _init_auto_quiet(self, quiet_s: float, clock: Callable[[], float]) -> None:
        self._auto_quiet_s = quiet_s
        self._auto_clock = clock
        self._auto_quiet_until: dict[int, float] = {}  # tray: when its export may start again
        self._auto_quiet_due: set[int] = set()  # trays whose export waits for edits to pause

    def _note_edit(self, numbers) -> None:
        """An edit on these trays is about to be saved: the automatic re-export of those with
        an export waits until no edit has been made on them for the quiet period. Each edit
        starts the wait again. A tray never exported is not delayed."""
        session = self._session
        if session is None:
            return
        trays = session.store.snapshot().trays
        exported = {t.number for t in trays if any(s.exports for s in t.slides)}
        until = self._auto_clock() + self._auto_quiet_s
        with self._lock:
            for number in set(numbers) & exported:
                self._auto_quiet_until[number] = until

    def _hold_quiet(self, numbers) -> set[int]:
        """Called with the lock held: of ``numbers``, those edited too recently to export now.
        They are kept, and handed back to automatic work once their edits have paused."""
        now = self._auto_clock()
        quiet = {n for n in numbers if self._auto_quiet_until.get(n, now) > now}
        self._auto_quiet_due.update(quiet)
        return quiet

    def _release_quiet_trays(self) -> None:
        """On each tick: trays whose edits have paused go back to automatic work."""
        with self._lock:
            now = self._auto_clock()
            ready = {n for n in self._auto_quiet_due if self._auto_quiet_until.get(n, now) <= now}
            if not ready:
                return
            self._auto_quiet_due -= ready
            self._auto_due.update(ready)
        self._submit_auto_due()

    def _schedule_auto(self, session: _Session, due: set[int]) -> None:
        with self._lock:
            if self._session is not session or self._cancel_auto.is_set():
                return
            due = due - self._hold_quiet(due)
            self._auto_due.update(due & self._auto_active)
            due -= self._auto_active
            self._auto_active.update(due)
        for number in sorted(due):
            self._queue_auto(session, number)

    def _queue_auto(self, session: _Session, number: int, release: bool = False) -> None:
        started = threading.Event()

        def job(_runner: BatchRunner) -> None:
            started.set()
            if self._session is not session or self._cancel_auto.is_set():
                return
            if not release:
                with self._lock:
                    if self._hold_quiet((number,)):  # edited after this job was queued
                        return
            pipeline = self._auto_pipeline(session.store)
            if release:
                pipeline.confirm_free_held(number)
                self._resume_auto_backlog(session)
            else:
                pipeline.arm(number)
                pipeline.run(number)
            tray = next(t for t in session.store.snapshot().trays if t.number == number)
            self._retry_auto_cleanup(session, tray)
            if tray.auto == "failed":
                self._set(
                    _banner=Banner(
                        f"Tray {number}: automatic export failed; "
                        f"{tray.auto_error.partition('. ')[0]}",
                        tray.auto_error,
                    )
                )
            self._rebuild()

        def release_reservation() -> None:
            with self._lock:
                if self._session is session:
                    self._auto_active.discard(number)
            if started.is_set():
                self._submit_auto_due()

        self._after_pending_commands(
            job, "Could not complete automatic export", on_finished=release_reservation
        )

    def _retry_auto_cleanup(self, session, tray) -> None:
        """Retry one transient commit race per tray, leaving persistent errors visible."""
        retry = (
            tray.auto == "verified" and tray.auto_error and not cleanup_pending(session.store, tray)
        )
        with self._lock:
            if self._session is not session:
                return
            if retry:
                if tray.number not in self._auto_retried:
                    self._auto_retried.add(tray.number)
                    self._auto_due.add(tray.number)
            elif not tray.auto_error:
                self._auto_retried.discard(tray.number)

    def _resume_auto_backlog(self, session: _Session) -> None:
        if not session.store.snapshot().first_tray_released:
            return
        backlog = self._auto_pipeline(session.store).resume()
        with self._lock:
            if self._session is session:
                self._auto_due.update(backlog)
        self._submit_auto_due()

    def request_held_release(self, number: int, ready: Callable[[int], None]) -> None:
        """Prepare the raw-byte estimate on the controller worker before owner approval."""
        from opticfilm_linux.app.raw import raw_inventory

        def job(_runner: BatchRunner) -> None:
            store = self._open_store()
            if self.state().held_tray != number:
                return
            ready(sum(raw_inventory(store, (number,)).values()))

        self._after_pending_commands(job, f"Could not prepare raw cleanup of tray {number}")

    def confirm_free_held(self, number: int) -> None:
        """The owner's one explicit release of the checked first tray."""
        with self._lock:
            session = self._session
            if session is None or session.runner is None:
                return
            busy = number in self._auto_active
            if not busy:
                self._auto_active.add(number)
        if busy:
            self._set(
                _banner=Banner(
                    f"Tray {number}: wait for automatic export to finish, then free raw scans again"
                )
            )
            return
        self._queue_auto(session, number, release=True)

    def recover_interrupted_cleanup(self, number: int) -> None:
        """Restore intact raw scans to review after the owner's explicit confirmation."""

        def job(_runner: BatchRunner) -> None:
            from opticfilm_linux.batch.export import recover_interrupted_cleanup

            recover_interrupted_cleanup(self._open_store(), number)
            with self._lock:
                self._auto_due.add(number)
            self._submit_auto_due()
            self._rebuild()

        self._after_pending_commands(job, f"Could not recover raw scans of tray {number}")
