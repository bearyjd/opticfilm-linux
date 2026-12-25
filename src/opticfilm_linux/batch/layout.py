"""Pure physical position allocation, independent of review and export order."""

from dataclasses import replace
from pathlib import Path

from opticfilm_linux.batch.model import BatchManifest, TrayLocation, TrayRecord, TrayStage
from opticfilm_linux.batch.rescan import unusable_rescan
from opticfilm_linux.batch.store import BatchError, BatchStore


def allocate_location(manifest: BatchManifest, capacity: int) -> TrayLocation | None:
    if type(capacity) is not int or capacity not in (4, 6):
        raise ValueError("capacity must be 4 or 6")
    if not manifest.collection:
        return None
    ends = [
        t.location.start + t.location.capacity - 1
        for t in manifest.trays
        if t.location is not None
        and (t.location.collection, t.location.box, t.location.section)
        == (manifest.collection, manifest.box, manifest.section)
    ]
    start = 1 + max(ends, default=0)
    if start > manifest.section_size:
        raise BatchError("This section is full; choose Next section or Finish box before scanning.")
    return TrayLocation(manifest.collection, manifest.box, manifest.section, start, capacity)


def slide_number(location: TrayLocation, position: int) -> int:
    if type(position) is not int or not 1 <= position <= location.capacity:
        raise ValueError("position must be within the holder capacity")
    return location.start + position - 1


def section_directory(root: Path, location: TrayLocation) -> Path:
    return root / location.collection / f"box-{location.box}" / location.section


def location_is_active(manifest: BatchManifest, tray: TrayRecord) -> bool:
    location = tray.location
    return location is None or (location.collection, location.box, location.section) == (
        manifest.collection,
        manifest.box,
        manifest.section,
    )


NO_COLLECTION = "This batch has no collection; create a collection batch first."
LAST_SECTION = "This is the last section; choose Finish box to start another box."


def next_place(box: int, section: str, *, next_box: bool) -> tuple[int, str]:
    """The box and section after ``box``/``section``; the last section has no next one."""
    numeric = section.isdigit()
    if next_box:
        return box + 1, "01" if numeric else "a"
    if section in ("f", "99"):
        raise BatchError(LAST_SECTION)
    return box, f"{int(section) + 1:02d}" if numeric else chr(ord(section) + 1)


def advance_section(store: BatchStore, *, next_box: bool, for_next_holder: bool = False) -> None:
    """Close the current section atomically; every subsequent scan starts a new tray. A change
    queued for the next holder is consumed in the same write.

    ``for_next_holder``: a change queued during work, applied as the next holder's scan is pressed.
    Earlier holders still being repaired keep their own place and carry on; a scan still running,
    or a re-scan not yet back, still refuses it.
    """

    def change(manifest: BatchManifest) -> BatchManifest:
        box, section = _checked_change(store, manifest, next_box, for_next_holder)
        return replace(manifest, box=box, section=section, queued_layout="")

    store.update(change)


def section_change_refusal(
    store: BatchStore, manifest: BatchManifest, next_box: bool
) -> str | None:
    """Why a change queued for the next holder could not be applied to ``manifest`` now; reads
    tray folders, writes nothing. Load & scan asks before it moves the holder."""
    try:
        _checked_change(store, manifest, next_box, for_next_holder=True)
    except BatchError as error:
        return str(error)
    return None


def store_queued_change(store: BatchStore, next_box: bool | None) -> None:
    """Keep the queued change (``None``: none) in the batch file, so a close or quit keeps it."""
    value = "" if next_box is None else QUEUED_FIELD[next_box]
    store.update(lambda manifest: replace(manifest, queued_layout=value))


def queued_change(manifest: BatchManifest) -> bool | None:
    """The ``next_box`` of the change kept in ``manifest``; ``None`` if none is queued."""
    return {"box": True, "section": False}.get(manifest.queued_layout)


QUEUED_FIELD = {True: "box", False: "section"}


def _checked_change(
    store: BatchStore, manifest: BatchManifest, next_box: bool, for_next_holder: bool
) -> tuple[int, str]:
    """The box and section the change leads to; ``BatchError`` if it may not happen now."""
    if not manifest.collection:
        raise BatchError(NO_COLLECTION)
    working = (TrayStage.SCANNING,) if for_next_holder else _WORKING
    if any(t.stage in working for t in manifest.trays):
        raise BatchError("Wait for scanning and enhancement to finish before closing a section.")
    _check_rescans(store, manifest, for_next_holder)
    return next_place(manifest.box, manifest.section, next_box=next_box)


_WORKING = (TrayStage.SCANNING, TrayStage.SCANNED, TrayStage.ENHANCING)


def _check_rescans(store: BatchStore, manifest: BatchManifest, for_next_holder: bool) -> None:
    if stranded := [t for t in manifest.trays if t.before_rescan is not None]:
        if for_next_holder and stranded[0].stage in _WORKING:
            raise BatchError(
                f"Wait for the re-scan of tray {stranded[0].number} to finish; the next holder "
                "then goes to the new section."
            )
        raise BatchError(
            f"Tray {stranded[0].number} has not returned to its earlier scan yet; close and reopen "
            "the batch before closing the section."
        )
    for tray in manifest.trays:
        if location_is_active(manifest, tray) and unusable_rescan(
            store.tray_dir(tray.number), tray
        ):
            raise BatchError(
                f"The re-scan of tray {tray.number} was saved but could not be processed; "
                "re-scan it before closing the section."
            )
