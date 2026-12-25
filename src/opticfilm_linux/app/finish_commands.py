"""Finish collection for the controller: a check the owner reads, then the removal on their go.

The rules are in ``batch/finish.py``; this adds what only the app knows (a scan or holder move
running, a scan cut off) and runs both steps on the jobs worker, behind every command already
sent, so an edit made a moment ago is stored first and no export or cleaning runs beside it.
"""

import dataclasses
import time

from opticfilm_linux.app.finish_text import FOLDER_GONE, FOLDER_KEPT
from opticfilm_linux.app.prefs import forget_batch
from opticfilm_linux.app.state import Banner, FinishView
from opticfilm_linux.batch import finish, working_folder
from opticfilm_linux.batch.store import BatchError
from opticfilm_linux.scanner import interrupted
from opticfilm_linux.scanner.base import ScannerStatus

# A go sooner than this after a check is shown is the second half of a double click, not a read
# of it: it does nothing. The window keeps the button off a little longer (FinishCollectionDialog)
# so a click on an enabled button is always taken.
GO_PAUSE_S = 0.8


class FinishCommands:
    """Mixed into ``Controller``, whose lock, session, state and jobs worker it uses."""

    _finish: FinishView | None = None
    _finish_token = 0
    _finish_sweeps_left = False
    _go_pause = GO_PAUSE_S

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
        token = self._new_finish_check()

        def job(_runner) -> None:
            self._show_check(token)

        self._after_pending_commands(job, "Could not check the collection")

    def _new_finish_check(self) -> int:
        """A new token, shown at once as "checking": every check shown gets its own, so a go for
        an earlier one can never approve it (review of #183)."""
        with self._lock:
            self._finish_token += 1
            token = self._finish_token
        self._set(_finish=FinishView((), checking=True, token=token))
        return token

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
        view = FinishView(
            problems,
            remaining=manifest.finished,
            token=token,
            changed=changed,
            shown_at=time.monotonic(),
            folder=working_folder.collection_folder(store) is not None,
        )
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

        pressed = time.monotonic()

        def job(_runner) -> None:
            view = self._finish
            if view is None or view.token != token:
                raise BatchError("check the collection before finishing it")
            if view.checking or view.problems or view.running or view.freed is not None:
                return  # not ready, refused, or a second click while running or done
            if pressed - view.shown_at < self._go_pause:
                return  # pressed before the text could be read: the click that opened it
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
                self._show_check(self._new_finish_check(), changed=True)  # a new check to read
            else:
                self._set(_finish=FinishView(exc.reasons, token=view.token))
            return
        except BaseException as exc:
            # a problem, never an empty view: that would count as ready with nothing listed
            stopped = f"Finishing stopped: {exc or type(exc).__name__}. Check the collection again."
            self._set(_finish=FinishView((stopped,), token=view.token))
            self._note_sweeps_left(store)
            raise
        done = FinishView(
            (), freed=result.freed, kept=result.kept, token=view.token, folder=view.folder
        )
        self._set(_finish=done)
        self._note_sweeps_left(store)
        if not result.kept and working_folder.collection_folder(store) is not None:
            self._remove_working_folder(store.directory)

    def _remove_working_folder(self, directory) -> None:
        """After the go: close the finished batch and remove its working-scans folder, queued
        behind every batch change already asked for, on the command worker (``_detach`` waits
        for this jobs worker, so it cannot run here)."""

        def job() -> None:
            with self._lock:
                session = self._session
            if session is not None and session.store.directory == directory:
                self._detach()  # another batch opened meanwhile stays open
            try:
                working_folder.remove(directory)
            except working_folder.FolderKept as exc:
                text = FOLDER_KEPT.format(folder=directory, reason=exc)
            else:
                text = FOLDER_GONE.format(collection=directory.parent)
                if self._reopen_prefs is not None:  # nothing to reopen or list any more
                    forget_batch(self._reopen_prefs(), directory)
            self._set(_banner=Banner(text))

        self._run_lifecycle(job, "Could not remove the working-scans folder")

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
        only_earlier=seen.only_earlier,
    )


def _shown_of(view: FinishView) -> finish.Shown:
    return finish.Shown(view.rejected, view.rescanned, view.unlooked, view.trays, view.only_earlier)
