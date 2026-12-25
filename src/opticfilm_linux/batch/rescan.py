"""What a re-scan must never cost: the earlier scan it was meant to improve on.

The earlier record travels in the tray until the new scan is ready for review, so a failed or
interrupted re-scan puts it back. Once the new scan is there, no raw scan of the tray is deleted
until the owner approves that very sweep: matching the new export only proves it was written."""

import dataclasses
import os
from pathlib import Path

from opticfilm_linux.batch.model import SlideStatus, TrayRecord, TrayStage

FELL_BACK = "The re-scan failed; the earlier scan is back in use."
SET_ASIDE = "unused-"  # prefix that takes a sweep folder out of the tray's own ``sweep-*``


def needs_approval(tray: TrayRecord) -> bool:
    """Whether the current sweep replaced an earlier one, so only the owner may free the raw."""
    return tray.sweep_version > tray.base_sweep


def _sweep_saved(tray_dir: Path, tray: TrayRecord) -> bool:
    return (tray_dir / f"sweep-{tray.sweep_version}").is_dir()


def unusable_rescan(tray_dir: Path, tray: TrayRecord) -> bool:
    """A re-scan whose raw was saved but never became pictures: only another re-scan helps."""
    return tray.stage is TrayStage.FAILED and needs_approval(tray) and _sweep_saved(tray_dir, tray)


def replaces_a_scan(tray_dir: Path, tray: TrayRecord) -> bool:
    """Whether ``tray`` ever had pictures: raw scans on disk or removed, or an export. Only a
    tray whose first scans all failed may be scanned again as if it were new."""
    return (
        tray.raw_removed
        or bool(tray.cleanup_sweeps)
        or any(s.exports for s in tray.slides)
        or any(p.is_dir() and p.suffix != ".tmp" for p in tray_dir.glob("sweep-*"))
    )


def to_fall_back_on(tray_dir: Path, tray: TrayRecord) -> TrayRecord | None:
    """The record a re-scan of ``tray`` returns to if it fails: the last one with a scan."""
    earlier = tray.before_rescan
    if earlier is not None and not earlier.raw_removed and _sweep_saved(tray_dir, earlier):
        return earlier
    if tray.raw_removed or _sweep_saved(tray_dir, tray):
        return dataclasses.replace(tray, before_rescan=None)
    return earlier


def can_fall_back(tray_dir: Path, tray: TrayRecord) -> bool:
    """False without an earlier record, and when the new sweep is the only sure raw scan: the
    earlier raw was removed, at least in part, so the new one stays even if it failed later."""
    earlier = tray.before_rescan
    return earlier is not None and (not earlier.raw_removed or not _sweep_saved(tray_dir, tray))


def fallen_back(tray: TrayRecord) -> TrayRecord:
    """The earlier scan again, with descriptions and dates as they are now.

    Previews the failed re-scan removed or may have replaced are marked for a new render.
    The render defaults and the tray's mode cannot change meanwhile (see ``review``).
    """
    before = tray.before_rescan
    if before is None:
        return tray
    metas = {s.position: s.meta for s in tray.slides}
    only_scanning = tray.stage is TrayStage.SCANNING
    slides = tuple(
        dataclasses.replace(
            s,
            meta=metas.get(s.position, s.meta),
            preview_stale=s.preview_stale
            or (
                s.status is not SlideStatus.SKIPPED
                and (not only_scanning or s.position in tray.skipped)
            ),
        )
        for s in before.slides
    )
    return dataclasses.replace(before, meta=tray.meta, slides=slides)


def set_aside_sweeps(tray_dir: Path, after: int) -> None:
    """Rename the sweeps newer than ``after``: never deleted, but no longer the tray's own."""
    for path in sorted(tray_dir.glob("sweep-*")):
        version = path.name.removeprefix("sweep-")
        if version.isdigit() and int(version) > after and path.is_dir() and not path.is_symlink():
            target, copy = path.with_name(SET_ASIDE + path.name), 1
            while target.exists():
                copy += 1
                target = path.with_name(f"{SET_ASIDE}{path.name}-{copy}")
            os.rename(path, target)
