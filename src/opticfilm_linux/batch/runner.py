"""Drives scanning and background enhancement for a batch.

One worker scans (the hardware can do one thing at a time) and one worker enhances, so a tray
is enhanced while the next one scans. The caller never blocks: it asks for a scan, then reads
the manifest or the event queue. Everything the workers do ends in the manifest, so a crash
loses at most the tray being scanned. Every state change is a conditional update, so a late or
stale job can never overwrite what happened meanwhile, and a job that dies unexpectedly always
ends as a visible FAILED tray plus a ``TrayFailed`` event.
"""

import dataclasses
import logging
import os
import queue
import shutil
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from functools import partial

from opticfilm_linux.batch import export, review
from opticfilm_linux.batch.cleanup_state import CLEANUP_LOCK
from opticfilm_linux.batch.enhance import enhance_tray, reenhance_slide
from opticfilm_linux.batch.events import (
    BatchEvent,
    ScanFinished,
    SlideUpdated,
    TrayFailed,
    TrayStageChanged,
)
from opticfilm_linux.batch.finish import check_not_finished
from opticfilm_linux.batch.layout import allocate_location, location_is_active
from opticfilm_linux.batch.metadata import without_meta
from opticfilm_linux.batch.model import (
    BatchManifest,
    Mode,
    SlideKey,
    SlideRecord,
    SlideSettings,
    SlideStatus,
    TrayRecord,
    TrayStage,
)
from opticfilm_linux.batch.reorient import publish_turns, reorient_preview, stage_turn
from opticfilm_linux.batch.rescan import (
    FELL_BACK,
    can_fall_back,
    fallen_back,
    replaces_a_scan,
    set_aside_sweeps,
    to_fall_back_on,
)
from opticfilm_linux.batch.skipped import (
    check_scanned_positions,
    drop_skipped_previews,
    mark_skipped,
    scan_positions,
)
from opticfilm_linux.batch.store import INTERRUPTED_SCAN, BatchError, BatchStore
from opticfilm_linux.model import ScanSettings
from opticfilm_linux.scanner import interrupted
from opticfilm_linux.scanner.base import Scanner, ScannerNotReady, ScannerStatus
from opticfilm_linux.scanner.interrupted import ScanInterrupted
from opticfilm_linux.sweepstore import save_sweep
from opticfilm_linux.worker import lower_worker_priority

# An exported tray keeps its slide numbers, labels and delivery history; the files already
# exported stay, and exporting again writes new ones beside them (never over them). A tray whose
# raw scans a cleanup removed can be scanned again too; the new sweep is then its only raw scan.
RESCANNABLE = (TrayStage.REVIEW, TrayStage.FAILED, TrayStage.EXPORTED)
IN_FLIGHT = (TrayStage.SCANNING, TrayStage.SCANNED, TrayStage.ENHANCING)
TURN_GROUP = 8  # background turns published per manifest write

log = logging.getLogger(__name__)


def _restart_rescan(
    manifest: BatchManifest,
    tray: TrayRecord,
    skipped: tuple[int, ...] = (),
    *,
    replaces_scan: bool = True,
    fall_back_on: TrayRecord | None = None,
) -> BatchManifest:
    number = tray.number
    check_not_finished(manifest)  # under the store lock: a finish cannot slip in between
    current = next(t for t in manifest.trays if t.number == number)
    if current.raw_removed and not current.cleanup_sweeps:
        review._require_raw(current)
    if not location_is_active(manifest, current):
        raise BatchError("This tray belongs to a closed section; scan a fresh tray.")
    if without_meta(current) != without_meta(tray):  # a description edit is no reason to refuse
        raise BatchError(f"tray {number} changed meanwhile; try again")
    updated = dataclasses.replace(
        current,
        stage=TrayStage.SCANNING,
        sweep_version=current.sweep_version + 1,
        slides=mark_skipped(
            tuple(
                SlideRecord(position=s.position, exports=s.exports, meta=s.meta)
                for s in current.slides
            ),
            skipped,
        ),
        error=None,
        raw_removed=False,
        cleanup_sweeps=(),
        auto=("pending" if manifest.defaults.auto_export else "held")
        if current.auto not in ("", "off")
        else current.auto,
        auto_error="",
        auto_failed=(),
        auto_flagged=(),
        skipped=skipped,
        base_sweep=current.base_sweep if replaces_scan else current.sweep_version + 1,
        before_rescan=fall_back_on,
    )
    return dataclasses.replace(
        manifest,
        first_tray_released=(False if current.raw_removed else manifest.first_tray_released),
        released_render=None if current.raw_removed else manifest.released_render,
        trays=tuple(updated if t.number == number else t for t in manifest.trays),
    )


class BatchRunner:
    def __init__(self, store: BatchStore, scanner: Scanner) -> None:
        self._store = store
        self._scanner = scanner
        self.events: queue.Queue[BatchEvent] = queue.Queue()
        self._scan_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scan")
        self._enhance_pool = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="enhance", initializer=lower_worker_priority
        )
        self._turn_pool = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="turn", initializer=lower_worker_priority
        )
        self._turning: Counter = Counter()  # slides waiting for a turn: no re-enhance meanwhile
        self._turn_base: dict[SlideKey, BatchManifest] = {}
        self._pending: set[Future] = set()
        self._scans: set[Future] = set()
        self._lock = threading.Lock()
        self._scan_guard = threading.Lock()
        self.operation_sequence = 0
        self._operation = threading.local()
        self._stale_drain_queued = False
        self._stale_requested = False
        self._stopping = False

    @property
    def store(self) -> BatchStore:
        """For edits that need no scanner, preview or turn (description and date)."""
        return self._store

    # -- requests from the caller (never block) ------------------------------------------

    def scan_tray(self, skipped: tuple[int, ...] = ()) -> int:
        """Start scanning a new tray; the scanner must be ready and no scan pending.

        ``skipped`` holder openings are not scanned; their slide numbers stay reserved.
        """
        scan_positions(skipped)
        self._require_ready()
        defaults = self._store.snapshot().defaults

        def add(manifest: BatchManifest) -> BatchManifest:
            check_not_finished(manifest)
            tray = TrayRecord(
                number=len(manifest.trays) + 1,
                stage=TrayStage.SCANNING,
                mode=defaults.mode,
                location=allocate_location(manifest, 4),
                skipped=skipped,
                slides=mark_skipped((), skipped),
            )
            return dataclasses.replace(manifest, trays=manifest.trays + (tray,))

        with self._scan_guard:
            self._require_no_scan_pending()
            number = self._store.update(add).trays[-1].number
            self._emit(TrayStageChanged(number, TrayStage.SCANNING))
            self._submit(self._scan_pool, self._scan_job, number, scan=True)
        return number

    def rescan_tray(self, number: int, skipped: tuple[int, ...] = ()) -> int:
        """Scan a tray again, retaining any remaining old sweeps; ``skipped`` as for a scan."""
        scan_positions(skipped)
        manifest = self._store.snapshot()
        tray = next((t for t in manifest.trays if t.number == number), None)
        if tray is None:
            raise BatchError(f"no tray {number} in this batch")
        if tray.raw_removed and not tray.cleanup_sweeps:
            review._require_raw(tray)
        if not location_is_active(manifest, tray):
            raise BatchError(
                "This tray belongs to a closed section; scan a fresh tray in the current section."
            )
        if tray.stage not in RESCANNABLE:
            raise BatchError(
                f"tray {number} is {tray.stage}; wait until it is in review, exported or failed"
            )
        self._require_ready()

        with self._scan_guard:
            self._require_no_scan_pending()
            if not CLEANUP_LOCK.acquire(blocking=False):
                raise BatchError("raw scans are being removed; try rescan after cleanup finishes")
            try:
                export.retry_cleanup_resets(self._store)
                tray_dir = self._store.tray_dir(number)
                restart = partial(
                    _restart_rescan,
                    tray=tray,
                    skipped=skipped,
                    replaces_scan=replaces_a_scan(tray_dir, tray),
                    fall_back_on=to_fall_back_on(tray_dir, tray),
                )
                self._store.update(restart)
                drop_skipped_previews(self._store, number, skipped)
                self._emit(TrayStageChanged(number, TrayStage.SCANNING))
                self._submit(self._scan_pool, self._scan_job, number, scan=True)
            finally:
                CLEANUP_LOCK.release()
        return number

    def resume(self) -> None:
        """Apply crash recovery and queue enhancement for every tray still waiting for it."""
        for number in self._store.recover_interrupted():
            self._submit(self._enhance_pool, self._enhance_job, number)
        self._queue_stale_previews()  # edits whose preview was never redone

    def set_batch_orientation(self, rotation: int, mirror: bool) -> tuple[int, ...]:
        """Turn and flip the whole batch at once; previews follow in the background: current
        ones are turned (a ``SlideUpdated`` each), the others re-enhanced.

        Returns the trays left as they were because their raw scans were removed.
        """
        old = self._store.snapshot()
        keys = tuple((t.number, s.position) for t in old.trays for s in t.slides)
        return self._edit_then_turn(
            old, keys, lambda: review.set_batch_orientation(self._store, rotation, mirror)
        )

    def _edit_then_turn(self, old: BatchManifest, keys: tuple[SlideKey, ...], edit):
        """Apply ``edit`` now (one manifest write), then turn the previews of ``keys`` in the
        background; the stale drain is queued for whatever cannot be turned."""
        bases = self._hold_turns(keys, old)  # before the edit marks them stale: no drain takes them
        try:
            result = edit()
            self._submit(self._turn_pool, self._turn_job, 0, bases, keys)
        except BaseException:
            self._release_turns(keys)
            raise
        self._queue_stale_previews()
        return result

    def edit_slide(self, number: int, position: int, settings: SlideSettings) -> None:
        """Apply per-slide settings now; the slide is re-enhanced in the background, unless
        only its turn or flip changed and its preview could be turned at once."""
        old = self._store.snapshot()
        with self._turns_held([(number, position)], old) as bases:
            review.apply_slide_settings(self._store, number, position, settings)
            turned = self._turn_previews(old, [(number, position)], bases)
        if not turned:
            self._submit(self._enhance_pool, self._reenhance_job, number, position)

    def edit_many(self, keys, changes=None, *, status=None) -> review.BulkEditResult:
        """Apply one atomic bulk edit and queue a yielding preview drain.

        The result contains skipped reasons and the inverse snapshot for undo.
        """
        if status is not None:
            if changes is not None:
                raise ValueError("provide settings or status, not both")
            result = review.set_status_many(self._store, keys, status)
            self._queue_stale_previews()
            for number, position in result.before:
                self._emit(SlideUpdated(number, position))
            return result
        keys = tuple(keys)
        return self._edit_then_turn(
            self._store.snapshot(),
            keys,
            lambda: review.apply_settings_many(self._store, keys, changes),
        )

    def restore_many(self, before, sweeps=None) -> review.BulkEditResult:
        """Undo a bulk edit at once; previews are turned back in the background, or re-rendered.
        Slides scanned again since (``sweeps``: tray to sweep version) are skipped."""
        before = dict(before)
        result = self._edit_then_turn(
            self._store.snapshot(),
            tuple(before),
            lambda: review.restore_many(self._store, before, sweeps),
        )
        for number, position in result.before:  # status and choices show now, previews follow
            self._emit(SlideUpdated(number, position))
        return result

    def toggle_many_accepted(self, keys) -> review.BulkEditResult:
        result = review.toggle_accepted_many(self._store, keys)
        self._queue_stale_previews()
        for number, position in result.before:
            self._emit(SlideUpdated(number, position))
        return result

    def set_slide_status(self, number: int, position: int, status: SlideStatus) -> None:
        review.set_slide_status(self._store, number, position, status)
        self._queue_stale_previews()
        self._emit(SlideUpdated(number, position))

    def accept_all(self) -> None:
        review.accept_all(self._store)
        for tray in self._store.snapshot().trays:
            if tray.stage is TrayStage.REVIEW:
                for slide in tray.slides:
                    self._emit(SlideUpdated(tray.number, slide.position))

    def set_tray_mode(self, number: int, mode: Mode) -> None:
        """Change a tray's mode; the whole tray is re-enhanced, keeping the owner's choices."""
        review.set_tray_mode(self._store, number, mode)
        self._submit(self._enhance_pool, self._enhance_job, number)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Block until all queued and running work is finished; False if the timeout hit first."""
        return self._wait_for(self._pending, timeout)

    def wait_scans_idle(self, timeout: float | None = None) -> bool:
        """Block until no scan is pending (enhancement may still be running)."""
        return self._wait_for(self._scans, timeout)

    def scan_pending(self) -> bool:
        with self._lock:
            return bool(self._scans)

    def work_pending(self) -> bool:
        """Whether scanning or any preview enhancement is queued or running."""
        with self._lock:
            return bool(self._pending)

    def stop(self) -> None:
        """Stop soon: drop jobs that have not started, finish the one running now.

        Trays left half-done are picked up by ``resume()`` the next time the batch is opened.
        """
        with self._lock:
            self._stopping = True
        self._scan_pool.shutdown(wait=True, cancel_futures=True)
        self._turn_pool.shutdown(wait=True, cancel_futures=True)
        self._enhance_pool.shutdown(wait=True, cancel_futures=True)

    def close(self) -> None:
        """Finish running work, then stop both workers. Queued enhancement still runs."""
        self._scan_pool.shutdown(wait=True)
        self.wait_idle()
        self._turn_pool.shutdown(wait=True)
        self._enhance_pool.shutdown(wait=True)

    # -- worker jobs ---------------------------------------------------------------------

    def _scan_job(self, number: int) -> int | None:
        """The driver's exit code once the sweep is saved and the tray is SCANNED; None if the
        scan failed (``ScanFinished``)."""
        tray = self._tray(number)
        defaults = self._store.snapshot().defaults
        settings = ScanSettings(
            dpi=defaults.dpi,
            mode=tray.mode,
            infrared=defaults.infrared,
            positions=scan_positions(tray.skipped),
        )
        tmp = self._store.sweep_tmp_dir(number, tray.sweep_version)
        final = self._store.sweep_dir(number, tray.sweep_version)
        try:
            sweep = self._scanner.scan_holder(settings)
            exit_code = getattr(self._scanner, "scan_exit_code", None) or 0  # this scan's own
            check_scanned_positions(sweep, settings)
            save_sweep(sweep, tmp)
            os.replace(tmp, final)
        except BaseException as exc:  # a failed scan must end as a visible FAILED tray
            if tmp.is_dir() and not tmp.is_symlink():
                shutil.rmtree(tmp, ignore_errors=True)  # a partial payload never stays
            if not isinstance(exc, Exception):
                raise  # cut off (Ctrl-C): _report_crash flags the tray as interrupted
            message = str(exc) if isinstance(exc, ScanInterrupted) else _describe(exc)
            self._fail(number, message, (TrayStage.SCANNING,))
            return None
        self._store.update_tray(number, stage=TrayStage.SCANNED, evidence=sweep.evidence)
        self._emit(TrayStageChanged(number, TrayStage.SCANNED))
        self._submit(self._enhance_pool, self._enhance_job, number)
        return exit_code

    def _enhance_job(self, number: int) -> None:
        self._emit(TrayStageChanged(number, TrayStage.ENHANCING))
        try:
            enhance_tray(
                self._store,
                number,
                on_progress=lambda done, _total: self._emit(SlideUpdated(number, done)),
            )
        except Exception as exc:
            self._fail(number, _describe(exc), (TrayStage.SCANNED, TrayStage.ENHANCING))
            return
        tray = self._tray(number)
        failed = tray.stage is TrayStage.FAILED
        if failed and self._fall_back(number, tray.error or "", (TrayStage.FAILED,)):
            return
        self._emit(TrayStageChanged(number, tray.stage))
        if failed:
            self._emit(TrayFailed(number, tray.error or "enhancement failed"))

    def _turn_job(self, _number: int, bases: Mapping, keys: tuple[SlideKey, ...]) -> None:
        """Turn previews in groups; whatever is left stale goes to the drain.

        A crash here is the batch's, not a tray's: it is logged, never a ``TrayFailed``, and the
        normal re-render takes over the slides still stale.
        """
        try:
            for start in range(0, len(keys), TURN_GROUP):
                group = keys[start : start + TURN_GROUP]
                for key in sorted(self._turn_group(bases, group)):
                    self._emit(SlideUpdated(*key))
        except Exception:
            log.exception("turning previews failed; the slides left stale are re-rendered")
        finally:
            self._release_turns(keys)
            self._queue_stale_previews()

    def _turn_group(self, bases: Mapping, keys: Iterable[SlideKey]) -> frozenset:
        new = self._store.snapshot()  # newest settings: a later turn is folded in, not undone
        staged = {}
        try:
            for key in keys:
                try:
                    turn = stage_turn(self._store, bases[key], new, key)
                except Exception:
                    log.warning("could not turn the preview of slide %s", key, exc_info=True)
                    continue
                if turn is not None:
                    staged[key] = turn
            return publish_turns(self._store, new, staged) if staged else frozenset()
        except Exception:
            log.warning("could not publish turned previews %s", sorted(staged), exc_info=True)
            return frozenset()
        finally:
            for turn in staged.values():
                turn.discard()

    def _reenhance_job(self, number: int, position: int) -> None:
        try:
            reenhance_slide(self._store, number, position)
        except Exception as exc:  # the tray stays in review; the problem is reported as an event
            self._emit(TrayFailed(number, _describe(exc)))
            return
        self._emit(SlideUpdated(number, position))

    # -- helpers -------------------------------------------------------------------------

    def _turn_previews(self, old: BatchManifest, keys, bases: Mapping | None = None) -> frozenset:
        """Turn the preview of each slide whose only change since ``old`` is its orientation.

        Returns the keys done (each with a ``SlideUpdated``); the others stay stale. A failure
        leaves the previous preview in place and is only logged: the slide stays stale, so the
        full re-enhance takes over and reports its own failure if it has one.
        """
        new = self._store.snapshot()
        done = set()
        for key in keys:
            try:
                base = old if bases is None else bases.get(key, old)
                turned = reorient_preview(self._store, base, new, key)
            except Exception:
                log.warning("could not turn the preview of slide %s", key, exc_info=True)
                continue
            if turned:
                done.add(key)
                self._emit(SlideUpdated(*key))
        return frozenset(done)

    def _hold_turns(self, keys: Iterable[SlideKey], old: BatchManifest) -> dict:
        """Mark ``keys`` as waiting for a turn; returns, per key, the manifest its preview was
        last shown in: ``old``, or the one an earlier turn still waiting for it started from,
        so overlapping turns fold into one instead of leaving the slide to a re-render."""
        with self._lock:
            for key in keys:
                if not self._turning[key]:
                    self._turn_base[key] = old
                self._turning[key] += 1
            return {key: self._turn_base[key] for key in keys}

    def _release_turns(self, keys: Iterable[SlideKey]) -> None:
        with self._lock:
            self._turning.subtract(keys)
            self._turning = +self._turning  # drop the keys no longer waiting
            for key in [k for k in self._turn_base if not self._turning[k]]:
                del self._turn_base[key]

    @contextmanager
    def _turns_held(self, keys: Iterable[SlideKey], old: BatchManifest):
        keys = tuple(keys)
        bases = self._hold_turns(keys, old)
        try:
            yield bases
        finally:
            self._release_turns(keys)

    def _queue_stale_previews(self) -> None:
        with self._lock:
            if self._stopping:
                return
            self._stale_requested = True
            if self._stale_drain_queued:
                return
            self._stale_drain_queued = True
        self._submit_stale_drain(frozenset())

    def _submit_stale_drain(self, attempted: frozenset) -> None:
        with self._lock:
            if self._stopping:
                self._stale_drain_queued = False
                return
        try:
            self._submit(self._enhance_pool, self._drain_stale_job, 0, attempted)
        except RuntimeError:
            with self._lock:
                self._stale_drain_queued = False
                stopping = self._stopping
            if not stopping:
                raise
        except BaseException:
            with self._lock:
                self._stale_drain_queued = False
            raise

    def _drain_stale_job(self, _number: int, attempted: frozenset) -> None:
        try:
            self._drain_stale_step(attempted)
        except BaseException:
            with self._lock:
                self._stale_drain_queued = False
            raise

    def _drain_stale_step(self, attempted: frozenset) -> None:
        """Render once, then yield to tray enhancement already waiting in the pool.

        Failed slides remain stale for resume, but are attempted only once per drain.
        A request arriving during a render starts a fresh pass, including newer edits.
        """
        with self._lock:
            if self._stale_requested:
                attempted = frozenset()
            self._stale_requested = False
            stopping = self._stopping
        key = None if stopping else self._next_stale(attempted)
        if key is not None:
            self._reenhance_job(*key)
            self._submit_stale_drain(attempted | {key})
            return
        with self._lock:
            self._stale_drain_queued = False
            requested = self._stale_requested and not self._stopping
        if requested:
            self._queue_stale_previews()

    def _next_stale(self, attempted: frozenset) -> tuple[int, int] | None:
        with self._lock:
            turning = frozenset(self._turning)
        for tray in self._store.snapshot().trays:
            if tray.stage not in (TrayStage.REVIEW, TrayStage.EXPORTED) or tray.raw_removed:
                continue
            for slide in tray.slides:
                key = (tray.number, slide.position)
                if slide.preview_stale or (
                    slide.status is SlideStatus.BLANK and not slide.blank_fingerprint
                ):
                    if key not in attempted and key not in turning:
                        return key
        return None

    def _require_ready(self) -> None:
        status = self._scanner.status()
        if status is ScannerStatus.INTERRUPTED:
            raise interrupted.ScannerInterrupted(interrupted.refusal_text())
        if status is not ScannerStatus.READY:
            raise ScannerNotReady(f"the scanner is not ready ({status})")

    def _require_no_scan_pending(self) -> None:
        with self._lock:
            busy = bool(self._scans)
        if busy:
            raise BatchError("a scan is already in progress; wait until it has finished")

    def _tray(self, number: int) -> TrayRecord:
        for tray in self._store.snapshot().trays:
            if tray.number == number:
                return tray
        raise BatchError(f"no tray {number} in this batch")

    def _fail(self, number: int, message: str, expected: tuple[TrayStage, ...]) -> None:
        """Mark a tray FAILED, but only from a stage the failing job owns. A failed re-scan
        returns to the earlier scan instead."""
        if self._fall_back(number, message, expected):
            return
        applied = self._store.update_tray_if(
            number, lambda t: t.stage in expected, stage=TrayStage.FAILED, error=message
        )
        if applied:
            self._emit(TrayStageChanged(number, TrayStage.FAILED))
        self._emit(TrayFailed(number, message))

    def _fall_back(
        self, number: int, message: str, expected: tuple[TrayStage, ...], sequence: int = 0
    ) -> bool:
        tray = self._tray(number)
        tray_dir = self._store.tray_dir(number)
        if tray.stage not in expected or tray.before_rescan is None:
            return False
        if not can_fall_back(tray_dir, tray):  # the new sweep is all there is: it stays
            self._store.update_tray_if(
                number,
                lambda t: t.stage in expected and t.sweep_version == tray.sweep_version,
                before_rescan=None,
            )
            return False
        version, applied = tray.sweep_version, False
        try:
            set_aside_sweeps(tray_dir, tray.before_rescan.sweep_version)
        except OSError:  # stays failed; reopening the batch tries again
            log.exception("could not return tray %s to its earlier scan", number)
            return False

        def change(manifest: BatchManifest) -> BatchManifest:
            nonlocal applied
            now = next(t for t in manifest.trays if t.number == number)
            applied = now.stage in expected and now.sweep_version == version
            if not applied:
                return manifest
            trays = (fallen_back(t) if t is now else t for t in manifest.trays)
            return dataclasses.replace(manifest, trays=tuple(trays))

        self._store.update(change)
        if not applied:
            return False
        self._emit(TrayStageChanged(number, tray.before_rescan.stage))
        self._emit(TrayFailed(number, f"{message.rstrip('.')}. {FELL_BACK}", sequence))
        self._queue_stale_previews()
        return True

    def _emit(self, event: BatchEvent) -> None:
        if isinstance(event, TrayFailed) and not event.operation_sequence:
            event = dataclasses.replace(
                event, operation_sequence=getattr(self._operation, "sequence", 0)
            )
        self.events.put(event)

    def _submit(
        self,
        pool: ThreadPoolExecutor,
        job: Callable[..., None],
        number: int,
        *args,
        scan: bool = False,
    ) -> None:
        sequence = getattr(self._operation, "sequence", self.operation_sequence)

        def sequenced_job():
            self._operation.sequence = sequence
            try:
                return job(number, *args)
            finally:
                del self._operation.sequence

        future = pool.submit(sequenced_job)
        with self._lock:
            self._pending.add(future)
            if scan:
                self._scans.add(future)
        future.add_done_callback(lambda f: self._finished(f, number, sequence))

    def _finished(self, future: Future, number: int, sequence: int = 0) -> None:
        # Report a crash BEFORE leaving the pending sets, so wait_idle() never returns while a
        # failure is still unreported.
        try:
            error = None if future.cancelled() else future.exception()
            if error is not None:
                with self._lock:
                    scan = future in self._scans
                self._report_crash(number, error, scan, sequence)
        finally:
            with self._lock:
                scan = future in self._scans
                self._scans.discard(future)
                stopping = self._stopping
            if scan:  # after leaving _scans, before _pending: wait_idle() sees it queued
                code = _scan_exit(future)
                self._emit(ScanFinished(number, not stopping and code is not None, code or 0))
            with self._lock:
                self._pending.discard(future)

    def _report_crash(
        self, number: int, error: BaseException, scan: bool = False, sequence: int = 0
    ) -> None:
        """A job died outside its own error handling: never leave the tray stuck or silent."""
        cut_off = scan and not isinstance(error, Exception)  # a scan stopped by Ctrl-C
        message = INTERRUPTED_SCAN if cut_off else _describe(error)
        log.error("job for tray %s crashed: %s", number, message)
        try:
            if self._fall_back(number, message, IN_FLIGHT, sequence):
                return
            applied = self._store.update_tray_if(
                number, lambda t: t.stage in IN_FLIGHT, stage=TrayStage.FAILED, error=message
            )
            if applied:
                self._emit(TrayStageChanged(number, TrayStage.FAILED))
        except Exception:  # the manifest itself may be unwritable (disk full); still report it
            log.exception("could not record the failure of tray %s", number)
        self._emit(TrayFailed(number, message, sequence))

    def _wait_for(self, futures: set[Future], timeout: float | None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._lock:
                pending = list(futures)
            if not pending:
                return True
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            _done, not_done = wait(pending, timeout=remaining)
            if not_done:
                return False


def _scan_exit(future: Future) -> int | None:
    """The exit code a scan job returned; None if it failed, crashed or never ran."""
    if future.cancelled() or future.exception() is not None:
        return None
    result = future.result()
    return result if type(result) is int else None


def _describe(exc: BaseException) -> str:
    text = str(exc)
    return text if text and not isinstance(exc, RuntimeError) else f"{type(exc).__name__}: {text}"
