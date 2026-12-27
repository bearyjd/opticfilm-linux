"""Finish a quick-path collection: the owner's approval to remove its working scans.

Finishing replaces the separate "free raw" approval for these batches. It removes nothing until
every slide is decided and every accepted slide's export has been read back and matches its
stored SHA-256; any doubt keeps everything and says why in plain words. The removal itself is the
existing verified cleanup (``export.cleanup_raw``): only the raw sweep folders the batch records
as its own, never the export folder, never by age, on start or for disk space. The batch file
(labels, settings, export checksums, scan evidence) stays for batches in the app's old work area.
A batch in its collection folder's working-scans subfolder (owner, 2026-12-25) then loses that
whole subfolder, keeping one hidden copy of the batch file (``batch/working_folder.py``).
"""

import dataclasses
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from opticfilm_linux.batch import export, working_folder
from opticfilm_linux.batch.cleanup_state import CleanupRefused
from opticfilm_linux.batch.empty import is_empty_confirmed
from opticfilm_linux.batch.export_contract import _unreviewed_flags
from opticfilm_linux.batch.metadata import without_meta
from opticfilm_linux.batch.model import BatchManifest, SlideStatus, TrayRecord, TrayStage
from opticfilm_linux.batch.rescan import needs_approval
from opticfilm_linux.batch.store import BatchError, BatchStore
from opticfilm_linux.model import ALL_POSITIONS
from opticfilm_linux.sweepstore import SweepFormatError, sweep_positions

FINISHED = "This collection is finished; start a new one to scan more."
NOT_WORK_AREA = (
    "Only collections made on the quick path are cleaned by finishing; this batch keeps its "
    "working scans."
)
KEEP_RAW = "Keep raw scans is on, so the working scans are kept."
CHANGED_DURING = (
    "Tray {names}: its working scans are kept: something changed since the check. Check the "
    "collection again, then finish again."
)
UNRECORDED = (
    "Tray {number}: {folders} was not part of this collection's check, so it was left. Remove "
    "it yourself if you do not need it."
)
EXPORT_GONE = (
    "Tray {number}: its working scans are kept: slide {position}'s exported file is changed or "
    "missing, and the tray's raw scans are already partly removed, so it cannot be exported "
    "again. Restore that file from a backup, or scan the holder again."
)
NOTHING_SCANNED = "Nothing has been scanned in this collection yet."
CHANGED = "The collection changed while it was being checked; try again."
SHOWN_CHANGED = (
    "Something changed since this check was shown, so nothing was removed. Read the new check "
    "below before finishing."
)
# Why the app refuses right now (its ``busy``); the texts live here beside the rest
SCANNING = "A scan is running; finish the collection after it."
HOLDER_MOVING = "The holder is moving; finish the collection after it."
SCANNER_CUT_OFF = "A scan was cut off; confirm the scanner reset first, then finish."


@dataclass(frozen=True)
class Shown:
    """What the owner reads before the go; the go removes nothing unless it is still so."""

    rejected: tuple[tuple[int, int], ...] = ()  # (tray, position) whose pictures go for good
    rescanned: tuple[tuple[int, int], ...] = ()  # (tray, sweep version) the go approves
    unlooked: tuple[tuple[int, int], ...] = ()  # (tray, slide) accepted by the app alone
    trays: tuple[int, ...] = ()  # trays whose working scans the go removes
    # (tray, slide) skipped by a re-scan, never exported, whose only picture is in an earlier
    # sweep the go removes: named, never lost unsaid (re-review of #183)
    only_earlier: tuple[tuple[int, int], ...] = ()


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


def _tray_problems(manifest: BatchManifest, tray: TrayRecord) -> list[str]:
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
    receipt = export.render_receipt_problem(manifest, tray)
    return [f"Tray {n}: {receipt}."] if receipt else []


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


def unlooked(manifest: BatchManifest) -> tuple[tuple[int, int], ...]:
    """(tray, slide) of each slide accepted by the app that the owner never decided on. Finishing
    keeps their exports and is not refused (owner, 2026-12-25: warn but allow); the dialog names
    them by holder and slide before the go."""
    return tuple(
        (t.number, s.position)
        for t in manifest.trays
        if not t.raw_removed
        for s in t.slides
        if s.status is SlideStatus.ACCEPTED and not s.owner_decided
    )


def shown(store: BatchStore) -> Shown:
    """The facts a check shows, read fresh: compared again at the go. Reads the tray folders."""
    manifest = store.snapshot()
    trays = tuple(t.number for t in manifest.trays if _needs_cleaning(store, t))
    # a tray marked removed whose sweeps are still there is named too: they go with the go
    with_sweeps = dataclasses.replace(
        manifest,
        trays=tuple(
            dataclasses.replace(t, raw_removed=False) for t in manifest.trays if t.number in trays
        ),
    )
    return Shown(
        rejected_slides(with_sweeps),
        rescanned(manifest),
        unlooked(with_sweeps),
        trays,
        only_in_earlier_scans(store, with_sweeps),
    )


def only_in_earlier_scans(
    store: BatchStore, manifest: BatchManifest
) -> tuple[tuple[int, int], ...]:
    """(tray, slide) of each slide the current sweep skipped, with no export, whose opening an
    earlier sweep on disk did scan: its only picture goes with that sweep. An earlier sweep whose
    metadata cannot be read counts as having scanned every opening. Reads the sweep folders."""
    found = []
    for tray in manifest.trays:
        bare = [
            s.position for s in tray.slides if s.status is SlideStatus.SKIPPED and not s.exports
        ]
        if bare:
            scanned = _earlier_openings(store, tray)
            found.extend((tray.number, p) for p in bare if p in scanned)
    return tuple(found)


def _earlier_openings(store: BatchStore, tray: TrayRecord) -> set[int]:
    openings: set[int] = set()
    for path in store.tray_dir(tray.number).glob("sweep-*"):
        version = path.name.removeprefix("sweep-")
        if not version.isdigit() or int(version) >= tray.sweep_version:
            continue
        try:
            openings.update(sweep_positions(path))
        except (OSError, SweepFormatError):
            openings.update(ALL_POSITIONS)
    return openings


def sweeps_left(store: BatchStore) -> bool:
    """A finished collection with recorded sweep folders still on disk (a removal cut off, even
    after its tray was marked removed), or a quick-path collection's working-scans folder still
    there: Finish is offered again. Reads the tray folders."""
    manifest = store.snapshot()
    if working_folder.folder_left(store):
        return True
    return (
        manifest.finished
        and not manifest.defaults.keep_raw
        and any(_needs_cleaning(store, t) for t in manifest.trays)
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
        found.extend(_tray_problems(manifest, tray))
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
    """Raw sweep folders still there: never cleaned, or a cleaning cut short. A committed removal
    counts only the folders it recorded: one that appeared later is never part of a check."""
    if tray.raw_removed and tray.cleanup_sweeps:
        return any(_lexists(store.sweep_dir(tray.number, s)) for s in tray.cleanup_sweeps)
    return any(store.tray_dir(tray.number).glob("sweep-*"))


def _lexists(path) -> bool:
    return path.exists() or path.is_symlink()


def _unrecorded(store: BatchStore, tray: TrayRecord) -> tuple[str, ...]:
    """Sweep folders of a committed removal that it did not record, by name: they are left."""
    if not (tray.raw_removed and tray.cleanup_sweeps):
        return ()
    recorded = {f"sweep-{s}" for s in tray.cleanup_sweeps}
    return tuple(
        sorted(
            p.name for p in store.tray_dir(tray.number).glob("sweep-*") if p.name not in recorded
        )
    )


def _for_trays(seen: Shown, numbers: set[int]) -> Shown:
    """Only the facts about ``numbers``: what is still to be removed."""
    return Shown(
        tuple(p for p in seen.rejected if p[0] in numbers),
        tuple(p for p in seen.rescanned if p[0] in numbers),
        tuple(p for p in seen.unlooked if p[0] in numbers),
        tuple(n for n in seen.trays if n in numbers),
        tuple(p for p in seen.only_earlier if p[0] in numbers),
    )


def _remove(store: BatchStore, tray: TrayRecord, approved: Mapping[int, int]) -> int:
    sweep = approved.get(tray.number, 0)
    if tray.raw_removed and tray.finished:  # committed earlier, cut off part way
        return export.finish_committed_removal(store, tray.number, approved_sweep=sweep)
    return export.cleanup_raw(store, tray.number, approved_sweep=sweep)


def _check_shown(store: BatchStore, expected: Shown | None) -> None:
    if expected is not None and shown(store) != expected:
        raise FinishRefused((SHOWN_CHANGED,))


def finish_collection(
    store: BatchStore,
    *,
    busy: str = "",
    approved: Mapping[int, int] | None = None,
    expected: Shown | None = None,
) -> FinishResult:
    """End the collection and remove its working scans; a second call finishes an interrupted one.

    ``busy`` is the app's plain reason why nothing may happen now (a scan, export or cleaning
    running, an interrupted scan), or "". ``approved`` maps each re-scanned tray the owner was
    shown to the sweep version shown; a re-scanned tray not named there, or scanned again since,
    keeps its raw. ``expected``: what the owner was shown; anything different refuses.
    Raises ``FinishRefused`` before removing anything."""
    evidence = store.snapshot()
    if not evidence.finished:
        problems = finish_problems(store, busy)
        if problems:
            raise FinishRefused(problems)
        _check_shown(store, expected)
        _mark_finished(store, evidence)
    elif busy or not evidence.work_area:
        raise FinishRefused((busy or NOT_WORK_AREA,))
    else:
        _check_shown(store, expected)
    manifest = store.snapshot()
    if manifest.defaults.keep_raw:
        return FinishResult(0, (KEEP_RAW,))
    freed, kept = _remove_trays(store, manifest, approved or {}, expected)
    for tray in manifest.trays:  # said once; Finish is not offered again for them
        if stray := _unrecorded(store, tray):
            kept.append(UNRECORDED.format(number=tray.number, folders=", ".join(stray)))
    return FinishResult(freed, tuple(kept))


def _remove_trays(
    store: BatchStore,
    manifest: BatchManifest,
    approved: Mapping[int, int],
    expected: Shown | None,
) -> tuple[int, list[str]]:
    """Each tray in turn; one tray's doubt keeps that tray and the others still go. What was
    shown is compared again before each tray, for the trays still to go (review of #183)."""
    todo = [t for t in manifest.trays if _needs_cleaning(store, t)]
    freed, kept = 0, []
    for index, tray in enumerate(todo):
        left = {t.number for t in todo[index:]}
        if expected is not None and _for_trays(shown(store), left) != _for_trays(expected, left):
            names = ", ".join(str(n) for n in sorted(left))
            kept.append(CHANGED_DURING.format(names=names))
            break
        try:
            freed += _remove(store, tray, approved)
        except export.ExportVerificationFailed as exc:
            kept.append(_export_kept(tray, exc.position))
        except (CleanupRefused, BatchError) as exc:
            kept.append(f"Tray {tray.number}: its working scans are kept: {exc}.")
    return freed, kept


def _export_kept(tray: TrayRecord, position: int) -> str:
    """What really helps: once the raw is partly removed, exporting again is refused."""
    if tray.raw_removed:
        return EXPORT_GONE.format(number=tray.number, position=position)
    return (
        f"Tray {tray.number}: its working scans are kept: slide {position}'s exported file is "
        "changed or missing; export it again, then finish again."
    )
