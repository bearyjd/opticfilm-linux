"""The words of the Finish collection dialog (Qt-free, so they can be tested without a window).

What the check found, what the go removes, and what finishing did. The owner decided on
2026-12-25 that slides nobody has looked at are a warning, never a refusal: every text that
offers the go names them by holder and slide.
"""

from opticfilm_linux.app.messages import bytes_text
from opticfilm_linux.app.state import AppState

READY = (
    "Every slide is decided and every exported file matches what was written. Finishing "
    "removes this collection's working scans (raw scans and full-size previews); the exported "
    "files and the batch file stay. After that a slide can only be changed by scanning it again."
)
READY_UNLOOKED = (
    "Every exported file matches what was written, but nobody has looked at {count} of the "
    "slides the app accepted ({named}). Their exports stay. Finishing removes this collection's "
    "working scans (raw scans and full-size previews); the exported files and the batch file "
    "stay. After that a slide can only be changed by scanning it again."
)
DONE = (
    "Collection finished. Removed {size} of working scans. A slide can now only be changed by "
    "scanning it again."
)
# A quick-path batch: its whole working-scans folder goes, only the pictures remain
READY_FOLDER = (
    "Every slide is decided and every exported file matches what was written. Finishing "
    "removes this collection's working-scans folder (raw scans, previews and the batch file), "
    "so only the pictures remain, with a small hidden record of the batch "
    "(.opticfilm-batch.json). After that a slide can only be changed by scanning it again."
)
REMAINING_FOLDER = (
    "This collection is finished, but its working-scans folder is still there. This removes "
    "it, so only the pictures remain, with a small hidden record of the batch."
)
DONE_FOLDER = (
    "Collection finished. Removed {size} of working scans. The working-scans folder goes next "
    "and the collection closes."
)
FOLDER_KEPT_AFTER = "The working-scans folder stays until then."
FOLDER_GONE = (
    "Collection finished: only the pictures remain in {collection}, with a small hidden record "
    "of the batch (.opticfilm-batch.json)."
)
FOLDER_KEPT = (
    "The collection is finished, but its working-scans folder {folder} was kept: {reason}. "
    "Open the batch and choose Finish collection again once that is sorted out."
)
CHECKING = "Checking every slide and exported file…"
REMAINING = (
    "This collection is finished, but some of its working scans are still there. This removes "
    "them; the exported files and the batch file stay."
)
CHANGED = "Something changed since the last check, so nothing was removed. Read this again.\n\n"


def _by_tray(slides: tuple[tuple[int, int], ...]) -> str:
    """(tray, slide) pairs said by tray: "tray 1: slide 1, 3; tray 2: slide 4"."""
    trays: dict[int, list[str]] = {}
    for number, position in slides:
        trays.setdefault(number, []).append(str(position))
    return "; ".join(f"tray {n}: slide {', '.join(p)}" for n, p in trays.items())


def _rejected_text(rejected: tuple[tuple[int, int], ...]) -> str:
    """Each slide counted as rejected, by tray: Pending that the owner decided on."""
    if not rejected:
        return ""
    named = _by_tray(rejected)
    return f"\n\nRejected, so nothing of them is kept ({named}). Accept any you want to keep first."


def finish_text(state: AppState) -> str:
    view = state.finish
    if view is None:
        return ""
    if view.freed is not None:
        return _done_text(view)
    if view.checking:
        return CHECKING
    if view.running:
        return "Removing the working scans…"
    if view.problems:
        return "Nothing was removed:\n" + "\n".join(f"• {p}" for p in view.problems)
    lead = _remaining_text(view) if view.remaining else _ready_text(view.unlooked, view.folder)
    note = CHANGED if view.changed else ""
    lists = _rejected_text(view.rejected) + _only_earlier_text(view.only_earlier)
    return note + lead + lists + _rescanned_text(view.rescanned)


def _only_earlier_text(only_earlier: tuple[tuple[int, int], ...]) -> str:
    """Skipped by a re-scan and never exported: the earlier scan the go removes is all there is."""
    if not only_earlier:
        return ""
    return (
        "\n\nNot scanned again and never exported, so the picture is only in the earlier scan, "
        f"which finishing removes ({_by_tray(only_earlier)}). Re-scan that opening first to keep "
        "it."
    )


def _unlooked_note(unlooked: tuple[tuple[int, int], ...]) -> str:
    """The same warning for what an earlier finish left: a warning, never a refusal."""
    if not unlooked:
        return ""
    named = _by_tray(unlooked)
    return (
        f"\n\nNote: nobody has looked at {len(unlooked)} of the slides the app accepted "
        f"({named}). Their exports stay."
    )


def _ready_text(unlooked: tuple[tuple[int, int], ...], folder: bool = False) -> str:
    if folder:
        return READY_FOLDER + _unlooked_note(unlooked)
    if not unlooked:
        return READY
    return READY_UNLOOKED.format(count=len(unlooked), named=_by_tray(unlooked))


def _remaining_text(view) -> str:
    return (REMAINING_FOLDER if view.folder else REMAINING) + _unlooked_note(view.unlooked)


def _done_text(view) -> str:
    size = bytes_text(view.freed)
    if not view.folder:
        return " ".join((DONE.format(size=size), *view.kept))
    if view.kept:
        return " ".join((DONE.format(size=size), *view.kept, FOLDER_KEPT_AFTER))
    return DONE_FOLDER.format(size=size)


def _rescanned_text(rescanned: tuple[tuple[int, int], ...]) -> str:
    """The re-scanned trays whose new scan the go approves, so their earlier raw goes too."""
    if not rescanned:
        return ""
    names = ", ".join(str(number) for number, _ in rescanned)
    return (
        f"\n\nScanned again: tray {names}. Finishing approves the new scan, and the earlier "
        "scan's raw is removed with it."
    )
