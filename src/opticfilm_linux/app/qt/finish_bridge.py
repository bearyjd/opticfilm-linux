"""Finish collection in the window: the check, the owner's go, and what finishing did.

A work-area batch only (``batch/finish.py``). The dialog shows the reasons the check found, or
the removal it would do, and after finishing what was removed and anything kept.
"""

from PySide6.QtCore import Property, Signal, Slot

from opticfilm_linux.app.finish_commands import GO_PAUSE_S
from opticfilm_linux.app.finish_text import CHECKING, finish_text
from opticfilm_linux.app.qt.workflow_bridge import WorkflowBridge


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
