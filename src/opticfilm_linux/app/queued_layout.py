"""Finish box and Next section queued for the next holder (one-screen design, Step 1).

While a scan, repair (enhancement) or export runs, a section change cannot be written at once.
It is kept here instead, shown as "Next holder → Box 3", and can be cancelled until the next scan
press. That press takes it, and the scan job writes it just before the new holder's tray is made,
so that holder is filed under the new box or section. A holder already scanned or scanning keeps
the place it was pressed into. One change at most: a later press replaces it, so a double press
never skips a box. It lives only in memory: closing or switching the batch drops it.
"""

from __future__ import annotations

import dataclasses

from opticfilm_linux.app.holder import WAIT_BATCH
from opticfilm_linux.batch.layout import NO_COLLECTION, advance_section, next_place
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchError


class QueuedLayoutCommands:
    """Mixed into ``Controller``; every ``_`` method here runs under its lock unless it says so."""

    _queued_layout: bool | None  # next_box of the queued change; None: nothing queued

    def cancel_queued_layout(self) -> None:
        """Forget the queued change; after the scan press that took it, this changes nothing."""
        with self._lock:
            self._queued_layout = None
            self._state = dataclasses.replace(self._state, queued_layout="")

    def _section_hard_refusal(self) -> str | None:
        """Why no section change can even be queued now."""
        if self._lifecycle_pending or self._closing.is_set():
            return WAIT_BATCH
        if self._holder_busy:
            return "Wait for the eject/load to finish"
        if self._section_pending:
            return "Wait for the scan or section change to finish"
        return None

    def _queue_layout(self, next_box: bool) -> str | None:
        """Queue (or replace) the change; the refusal if it could never apply."""
        session = self._session
        if session is None:
            return "no batch is open"
        if session.runner is None:
            return "this batch is open read-only"
        state = self._state
        if not state.collection:
            return NO_COLLECTION
        try:
            text = _place_text(state.box, state.section, next_box)
        except BatchError as error:
            return str(error)
        self._queued_layout = next_box
        self._state = dataclasses.replace(self._state, queued_layout=text)
        return None

    def _take_queued_layout(self) -> bool | None:
        """At a new holder's scan press: the change that scan applies, no longer cancellable."""
        layout, self._queued_layout = self._queued_layout, None
        if layout is not None:
            self._state = dataclasses.replace(self._state, queued_layout="")
        return layout

    def _apply_queued_layout(self, runner: BatchRunner, next_box: bool) -> None:
        """On the writer, outside the lock, before the scan makes its tray. If it cannot be
        written the scan does not start and the change is shown as queued again."""
        with self._lock:
            self._section_closing = True  # publish nothing half-written
        try:
            advance_section(runner.store, next_box=next_box, for_next_holder=True)
            self._commit_layout(runner.store)
        except BaseException:
            with self._lock:
                if self._queued_layout is None:
                    self._queued_layout = next_box
            raise
        finally:
            with self._lock:
                self._section_closing = False
                self._section_revision += 1  # a layout read before the change is dropped

    def _queued_layout_fields(self, session, manifest) -> dict:
        """The two ``AppState`` fields, on every published refresh."""
        text = ""
        if self._queued_layout is not None and manifest is not None:
            try:
                text = _place_text(manifest.box, manifest.section, self._queued_layout)
            except BatchError:
                text = ""
        can_queue = bool(
            session is not None
            and session.runner is not None
            and manifest is not None
            and manifest.collection
            and self._section_hard_refusal() is None
            and (self._queued_layout is not None or self._section_refusal() is not None)
        )
        return {"queued_layout": text, "can_queue_section": can_queue}


def _place_text(box: int, section: str, next_box: bool) -> str:
    new_box, new_section = next_place(box, section, next_box=next_box)
    return f"Box {new_box}" if next_box else f"Section {new_section}"
