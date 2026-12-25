"""Finish a collection in the app's work area: the owner's approval to remove its working scans.

Finishing replaces the separate "free raw" approval for these batches. It removes nothing until
every slide is decided and every accepted slide's export has been read back and matches its
stored SHA-256; any doubt keeps everything and says why in plain words. The removal itself is the
existing verified cleanup (``export.cleanup_raw``): only the raw sweep folders the batch records
as its own, never the export folder, never by age, on start or for disk space. The batch file
(labels, settings, export checksums, scan evidence) stays.
"""

import dataclasses
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from opticfilm_linux.batch import export
from opticfilm_linux.batch.cleanup_state import CleanupRefused
from opticfilm_linux.batch.empty import is_empty_confirmed
from opticfilm_linux.batch.export_contract import _unreviewed_flags
from opticfilm_linux.batch.metadata import without_meta
from opticfilm_linux.batch.model import BatchManifest, SlideStatus, TrayRecord, TrayStage
from opticfilm_linux.batch.rescan import needs_approval
from opticfilm_linux.batch.store import BatchError, BatchStore

FINISHED = "This collection is finished; start a new one to scan more."
NOT_WORK_AREA = (
    "Only collections in the app's work area are cleaned by finishing; this batch keeps its "
    "working scans."
)
KEEP_RAW = "Keep raw scans is on, so the working scans are kept."
NOTHING_SCANNED = "Nothing has been scanned in this collection yet."
CHANGED = "The collection changed while it was being checked; try again."
# Why the app refuses right now (its ``busy``); the texts live here beside the rest
SCANNING = "A scan is running; finish the collection after it."
HOLDER_MOVING = "The holder is moving; finish the collection after it."
SCANNER_CUT_OFF = "A scan was cut off; confirm the scanner reset first, then finish."


@dataclass(frozen=True)
class FinishResult:
    freed: int  # bytes removed
    kept: tuple[str, ...]  # why some working scans stayed, in plain words


class FinishRefused(BatchError):
    """Nothing was removed; ``reasons`` say why, one plain sentence each."""

    def __init__(self, reasons: Iterable[str]) -> None:
        self.reasons = tuple(reasons)
        super().__init__(" ".join(self.reasons))


def check_not_finished(manifest: BatchManifest) -> None:
    """A finished collection takes no new scan or re-scan."""
    if manifest.finished:
        raise FinishRefused((FINISHED,))


def _slide_problems(tray: TrayRecord) -> list[str]:
    n, found = tray.number, []
    for slide in tray.slides:
        p = slide.position
        if slide.status is SlideStatus.SKIPPED:
            continue
        if slide.status is SlideStatus.BLANK:
            if not is_empty_confirmed(tray, slide):
                found.append(f"Tray {n}, slide {p} looks empty: confirm that it is empty first.")
        elif slide.status is SlideStatus.NEEDS_LOOK:
            found.append(f"Tray {n}, slide {p} needs a look.")
        elif slide.status is SlideStatus.PENDING and not slide.owner_decided:
            found.append(f"Tray {n}, slide {p} has not been looked at yet.")
        elif slide.status is SlideStatus.ACCEPTED:
            if needs_approval(tray) and not slide.owner_decided:
                found.append(
                    f"Tray {n} was scanned again: look at its new pictures and accept them first."
                )
            elif not slide.exported or slide.preview_stale:
                found.append(f"Tray {n}, slide {p} is accepted but not exported yet.")
    if _unreviewed_flags(tray):
        found.append(f"Tray {n} has a flagged slide to look at.")
    return list(dict.fromkeys(found))  # "scanned again" once per tray


def _tray_problems(tray: TrayRecord) -> list[str]:
    n = tray.number
    if tray.stage is TrayStage.FAILED:
        return [f"Tray {n} failed ({tray.error or 'no reason given'}); scan it again first."]
    if tray.stage in (TrayStage.SCANNING, TrayStage.SCANNED, TrayStage.ENHANCING):
        return [f"Tray {n} is still being scanned or prepared."]
    found = _slide_problems(tray)
    if found or tray.raw_removed:
        return found
    try:  # read every export back and compare it with its stored SHA-256
        export._verify_export(dataclasses.replace(tray, finished=True), jpeg_only=False)
    except export.ExportVerificationFailed as exc:
        return [
            f"Tray {n}, slide {exc.position}: its exported file is changed or missing; "
            "export it again first."
        ]
    except BatchError as exc:
        return [f"Tray {n}: {exc}."]
    return []


def rejected_slides(manifest: BatchManifest) -> tuple[tuple[int, int], ...]:
    """(tray, position) of each slide finishing treats as rejected: its pictures go for good.

    Rejected is Pending that the owner decided on, so the dialog names each one before the go."""
    return tuple(
        (tray.number, slide.position)
        for tray in manifest.trays
        if not tray.raw_removed
        for slide in tray.slides
        if slide.status is SlideStatus.PENDING and slide.owner_decided
    )


def rescanned(manifest: BatchManifest) -> tuple[tuple[int, int], ...]:
    """(tray, sweep version) of each re-scanned tray whose earlier raw is still there. The owner
    approves exactly these sweeps by finishing after seeing them named (rescan.needs_approval)."""
    return tuple(
        (t.number, t.sweep_version)
        for t in manifest.trays
        if not t.raw_removed and needs_approval(t)
    )


def remaining(manifest: BatchManifest) -> bool:
    """A finished collection whose removal was cut off or refused for some trays."""
    return (
        manifest.finished
        and not manifest.defaults.keep_raw
        and any(not t.raw_removed for t in manifest.trays)
    )


def finish_problems(store: BatchStore, busy: str = "") -> tuple[str, ...]:
    """Why finishing would keep everything now; empty when it may go ahead. Reads every export."""
    manifest = store.snapshot()
    if not manifest.work_area:
        return (NOT_WORK_AREA,)
    found = [busy] if busy else []
    if manifest.finished:
        return tuple(found)
    if not manifest.trays:
        found.append(NOTHING_SCANNED)
    for tray in manifest.trays:
        found.extend(_tray_problems(tray))
    return tuple(found)


def _mark_finished(store: BatchStore, evidence: BatchManifest) -> None:
    """The approval, durable before anything is removed: a crash then resumes, never re-asks."""
    checked = {t.number: without_meta(t) for t in evidence.trays}

    def change(manifest: BatchManifest) -> BatchManifest:
        now = {t.number: without_meta(t) for t in manifest.trays}
        if now != checked or manifest.defaults != evidence.defaults:
            raise FinishRefused((CHANGED,))  # a label edited meanwhile is fine
        trays = tuple(dataclasses.replace(t, finished=True) for t in manifest.trays)
        return dataclasses.replace(manifest, finished=True, trays=trays)

    store.update(change)


def _needs_cleaning(store: BatchStore, tray: TrayRecord) -> bool:
    """Raw sweep folders still there: never cleaned, or a cleaning cut short."""
    return any(store.tray_dir(tray.number).glob("sweep-*"))


def finish_collection(
    store: BatchStore, *, busy: str = "", approved: Mapping[int, int] | None = None
) -> FinishResult:
    """End the collection and remove its working scans; a second call finishes an interrupted one.

    ``busy`` is the app's plain reason why nothing may happen now (a scan, export or cleaning
    running, an interrupted scan), or "". ``approved`` maps each re-scanned tray the owner was
    shown to the sweep version shown; a re-scanned tray not named there, or scanned again since,
    keeps its raw. Raises ``FinishRefused`` before removing anything."""
    evidence = store.snapshot()
    if not evidence.finished:
        problems = finish_problems(store, busy)
        if problems:
            raise FinishRefused(problems)
        _mark_finished(store, evidence)
    elif busy or not evidence.work_area:
        raise FinishRefused((busy or NOT_WORK_AREA,))
    manifest = store.snapshot()
    if manifest.defaults.keep_raw:
        return FinishResult(0, (KEEP_RAW,))
    freed, kept = 0, []
    for tray in manifest.trays:
        if not _needs_cleaning(store, tray):
            continue
        try:
            sweep = (approved or {}).get(tray.number, 0)
            freed += export.cleanup_raw(store, tray.number, approved_sweep=sweep)
        except CleanupRefused as exc:
            kept.append(f"Tray {tray.number}: its working scans are kept: {exc}.")
    return FinishResult(freed, tuple(kept))
