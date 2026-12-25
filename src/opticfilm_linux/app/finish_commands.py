"""Finish collection for the controller: a check the owner reads, then the removal on their go.

The rules are in ``batch/finish.py``; this adds what only the app knows (a scan or holder move
running, a scan cut off) and runs both steps on the jobs worker, behind every command already
sent, so an edit made a moment ago is stored first and no export or cleaning runs beside it.
"""

import dataclasses

from opticfilm_linux.app.state import FinishView
from opticfilm_linux.batch import finish
from opticfilm_linux.batch.store import BatchError
from opticfilm_linux.scanner import interrupted
from opticfilm_linux.scanner.base import ScannerStatus


class FinishCommands:
    """Mixed into ``Controller``, whose lock, session, state and jobs worker it uses."""

    _finish: FinishView | None = None

    def _finish_busy(self) -> str:
        """Why the app may not finish now, in plain words, or "". Reads the interrupted marker."""
        cut_off = interrupted.is_pending()  # storage: read outside the lock
        with self._lock:
            session = self._session
            runner = session.runner if session is not None else None
            scanning = self._scans_queued or (runner is not None and runner.scan_pending())
            holder_busy = self._holder_busy
            status = self._state.scanner
        if scanning:
            return finish.SCANNING
        if holder_busy:
            return finish.HOLDER_MOVING
        if cut_off or status is ScannerStatus.INTERRUPTED:
            return finish.SCANNER_CUT_OFF
        return ""

    def request_finish_collection(self) -> None:
        """Check whether finishing may go ahead; the answer arrives in ``state().finish``."""

        def job(_runner) -> None:
            store = self._open_store()
            try:
                problems = finish.finish_problems(store, self._finish_busy())
            except Exception as exc:  # the dialog must say so, never wait forever
                self._set(_finish=FinishView((f"The collection could not be checked: {exc}",)))
                raise
            manifest = store.snapshot()
            self._set(
                _finish=FinishView(
                    problems,
                    rejected=finish.rejected_slides(manifest),
                    rescanned=finish.rescanned(manifest),
                    remaining=manifest.finished,
                )
            )

        self._after_pending_commands(job, "Could not check the collection")

    def confirm_finish_collection(self) -> None:
        """Finish and remove the working scans, only after a check that found nothing wrong."""

        def job(_runner) -> None:
            view = self._finish
            if view is None:
                raise BatchError("check the collection before finishing it")
            if view.problems or view.running or view.freed is not None:
                return  # refused, or a second click while running or done
            self._set(_finish=dataclasses.replace(view, running=True))
            try:
                result = finish.finish_collection(
                    self._open_store(), busy=self._finish_busy(), approved=dict(view.rescanned)
                )
            except finish.FinishRefused as exc:
                self._set(_finish=FinishView(exc.reasons))
                return
            except BaseException:
                self._set(_finish=view)
                raise
            self._set(_finish=FinishView((), freed=result.freed, kept=result.kept))

        self._after_pending_commands(job, "Could not finish the collection")

    def dismiss_finish_collection(self) -> None:
        self._set(_finish=None)
