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
    _finish_token = 0
    _finish_sweeps_left = False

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
        """Check whether finishing may go ahead; the answer arrives in ``state().finish``. The
        earlier answer goes at once, so nothing can be approved until this check is shown."""
        with self._lock:
            self._finish_token += 1
            token = self._finish_token
        self._set(_finish=FinishView((), checking=True, token=token))

        def job(_runner) -> None:
            self._show_check(token)

        self._after_pending_commands(job, "Could not check the collection")

    def _show_check(self, token: int, changed: bool = False) -> None:
        """Run the check and show it, unless its dialog was closed or a newer check began."""
        store = self._open_store()
        try:
            problems = finish.finish_problems(store, self._finish_busy())
            seen = finish.shown(store)
        except Exception as exc:  # the dialog must say so, never wait forever
            failed = FinishView((f"The collection could not be checked: {exc}",), token=token)
            self._show_if_current(token, failed)
            raise
        manifest = store.snapshot()
        view = FinishView(problems, remaining=manifest.finished, token=token, changed=changed)
        self._show_if_current(token, _with_shown(view, seen))

    def _show_if_current(self, token: int, view: FinishView) -> None:
        with self._lock:
            current = self._finish
            if current is None or current.token != token:
                return  # closed meanwhile, or replaced by a newer check: drop it
            self._finish = view
        self._rebuild()

    def confirm_finish_collection(self, token: int) -> None:
        """Finish and remove the working scans: only the check named by ``token``, as shown, and
        only if a fresh look finds it unchanged. Otherwise nothing goes and a new check shows."""

        def job(_runner) -> None:
            view = self._finish
            if view is None or view.token != token:
                raise BatchError("check the collection before finishing it")
            if view.checking or view.problems or view.running or view.freed is not None:
                return  # not ready, refused, or a second click while running or done
            self._set(_finish=dataclasses.replace(view, running=True))
            self._finish_as_shown(view)

        self._after_pending_commands(job, "Could not finish the collection")

    def _finish_as_shown(self, view: FinishView) -> None:
        store = self._open_store()
        try:
            result = finish.finish_collection(
                store,
                busy=self._finish_busy(),
                approved=dict(view.rescanned),
                expected=_shown_of(view),
            )
        except finish.FinishRefused as exc:
            if exc.reasons == (finish.SHOWN_CHANGED,):
                self._show_check(view.token, changed=True)  # the same dialog, read again
            else:
                self._set(_finish=FinishView(exc.reasons, token=view.token))
            return
        except BaseException:
            self._set(_finish=FinishView((), token=view.token))  # never "ready" again unchecked
            self._note_sweeps_left(store)
            raise
        self._set(_finish=FinishView((), freed=result.freed, kept=result.kept, token=view.token))
        self._note_sweeps_left(store)

    def _note_sweeps_left(self, store) -> None:
        """Whether recorded working scans are still on disk; reads the tray folders."""
        left = finish.sweeps_left(store)
        with self._lock:
            self._finish_sweeps_left = left

    def _with_finish_left(self, state):
        """Under the lock: also offer Finish while recorded sweep folders remain on disk."""
        if state.finished and self._finish_sweeps_left and not state.finish_left:
            return dataclasses.replace(state, finish_left=True)
        return state

    def dismiss_finish_collection(self) -> None:
        self._set(_finish=None)


def _with_shown(view: FinishView, seen: finish.Shown) -> FinishView:
    return dataclasses.replace(
        view,
        rejected=seen.rejected,
        rescanned=seen.rescanned,
        unlooked=seen.unlooked,
        trays=seen.trays,
    )


def _shown_of(view: FinishView) -> finish.Shown:
    return finish.Shown(view.rejected, view.rescanned, view.unlooked, view.trays)
