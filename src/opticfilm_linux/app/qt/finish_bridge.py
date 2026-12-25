"""Finish collection in the window: the check, the owner's go, and what finishing did.

A work-area batch only (``batch/finish.py``). The dialog shows the reasons the check found, or
the removal it would do, and after finishing what was removed and anything kept.
"""

from PySide6.QtCore import Property, Signal, Slot

from opticfilm_linux.app.finish_commands import GO_PAUSE_S
from opticfilm_linux.app.messages import bytes_text
from opticfilm_linux.app.qt.workflow_bridge import WorkflowBridge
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
        return " ".join((DONE.format(size=bytes_text(view.freed)), *view.kept))
    if view.checking:
        return CHECKING
    if view.running:
        return "Removing the working scans…"
    if view.problems:
        return "Nothing was removed:\n" + "\n".join(f"• {p}" for p in view.problems)
    lead = REMAINING if view.remaining else _ready_text(view.unlooked)
    note = CHANGED if view.changed else ""
    return note + lead + _rejected_text(view.rejected) + _rescanned_text(view.rescanned)


def _ready_text(unlooked: tuple[tuple[int, int], ...]) -> str:
    if not unlooked:
        return READY
    return READY_UNLOOKED.format(count=len(unlooked), named=_by_tray(unlooked))


def _rescanned_text(rescanned: tuple[tuple[int, int], ...]) -> str:
    """The re-scanned trays whose new scan the go approves, so their earlier raw goes too."""
    if not rescanned:
        return ""
    names = ", ".join(str(number) for number, _ in rescanned)
    return (
        f"\n\nScanned again: tray {names}. Finishing approves the new scan, and the earlier "
        "scan's raw is removed with it."
    )


def _go_pause_ms(controller) -> int:
    pause = getattr(controller, "_go_pause", GO_PAUSE_S)
    seconds = pause if isinstance(pause, int | float) else GO_PAUSE_S
    return int(seconds * 1000) + 300


class FinishBridge(WorkflowBridge):
    """Mixin base of Bridge, which emits ``finishChanged`` with every new state."""

    finishChanged = Signal()  # noqa: N815

    def _finish(self):
        return self._state.finish

    workArea = Property(bool, lambda self: self._state.work_area, notify=finishChanged)  # noqa: N815
    collectionFinished = Property(  # noqa: N815
        bool, lambda self: self._state.finished, notify=finishChanged
    )
    # finished, but a cut-off or refused removal left working scans: Finish may run again
    finishLeft = Property(bool, lambda self: self._state.finish_left, notify=finishChanged)  # noqa: N815
    hasFinish = Property(bool, lambda self: self._finish() is not None, notify=finishChanged)  # noqa: N815
    finishReady = Property(  # noqa: N815
        bool,
        lambda self: bool(
            (v := self._finish())
            and not (v.checking or v.problems or v.running)
            and v.freed is None
        ),
        notify=finishChanged,
    )
    finishChecking = Property(  # noqa: N815
        bool, lambda self: bool((v := self._finish()) and v.checking), notify=finishChanged
    )
    finishRunning = Property(  # noqa: N815
        bool, lambda self: bool((v := self._finish()) and v.running), notify=finishChanged
    )
    finishDone = Property(  # noqa: N815
        bool, lambda self: bool((v := self._finish()) and v.freed is not None), notify=finishChanged
    )
    # How long the Finish button stays off after the text changes: a little longer than the
    # controller's pause, so a click on the enabled button is always taken (review of #183)
    finishGoPauseMs = Property(int, lambda self: _go_pause_ms(self._controller), constant=True)  # noqa: N815
    finishText = Property(  # noqa: N815
        str,
        lambda self: finish_text(self._state) if self._finish() is not None else CHECKING,
        notify=finishChanged,
    )

    @Slot()
    def requestFinishCollection(self) -> None:  # noqa: N802
        self._flush_now()
        self._controller.request_finish_collection()

    @Slot()
    def confirmFinishCollection(self) -> None:  # noqa: N802
        """The go for the check this window shows: its token goes with it. Pending edits are
        saved first; with no check shown the controller refuses the go (token -1 never matches)."""
        view = self._finish()
        self._flush_now()
        self._controller.confirm_finish_collection(-1 if view is None else view.token)

    @Slot()
    def dismissFinishCollection(self) -> None:  # noqa: N802
        self._controller.dismiss_finish_collection()
