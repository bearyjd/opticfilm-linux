"""Finish box and Next section queued for the next holder (one-screen design, Step 1).

While a scan, repair (enhancement) or export runs, a section change cannot be written at once.
It is kept here instead, shown as "Next holder → Box 3", and can be cancelled until the next scan
press. That press takes it, and the scan job writes it just before the new holder's tray is made,
so that holder is filed under the new box or section. A holder already scanned or scanning keeps
the place it was pressed into. One change at most: a later press replaces it, so a double press
never skips a box. It is also kept in the batch file (``queued_layout``), so closing, quitting or
a crash keeps it: the batch shows it again when it is opened.
"""

from __future__ import annotations

import dataclasses

from opticfilm_linux.app.holder import WAIT_BATCH
from opticfilm_linux.batch.layout import (
    NO_COLLECTION,
    advance_section,
    next_place,
    queued_change,
    section_change_refusal,
    store_queued_change,
)
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchError

WAIT_SECTION = "Wait for the section change to finish"
NOT_KEPT = (
    "The queued box or section change could not be saved with the batch; it applies to the "
    "next holder now, but closing the batch or the window would lose it"
)


class QueuedLayoutCommands:
    """Mixed into ``Controller``; every ``_`` method here runs under its lock unless it says so."""

    _queued_layout: bool | None  # next_box of the queued change; None: nothing queued
    _layout_in_flight: bool | None  # taken by a scan press, not yet written
    _queue_place: tuple[int, str] | None  # (box, section) the batch file is at now

    def cancel_queued_layout(self) -> None:
        """Forget the queued change; after the scan press that took it, this changes nothing."""
        with self._lock:
            queued, self._queued_layout = self._queued_layout, None
            self._state = dataclasses.replace(self._state, queued_layout="")
        if queued is not None:
            self._keep_queued_layout(None)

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
        """Queue (or replace) the change; the refusal if it could never apply. It is checked
        against the place the batch is really at (``_queue_place``), which the header may not
        show yet."""
        session = self._session
        if session is None:
            return "no batch is open"
        if session.runner is None:
            return "this batch is open read-only"
        if self._layout_in_flight is not None or self._queue_place is None:
            return WAIT_SECTION  # a taken change not written yet: the next place is not known
        if not self._state.collection:
            return NO_COLLECTION
        try:
            text = _place_text(*self._queue_place, next_box)
        except BatchError as error:
            return str(error)
        self._queued_layout = next_box
        self._state = dataclasses.replace(self._state, queued_layout=text)
        return None

    def _keep_queued_layout(self, next_box: bool | None) -> None:
        """Store the queued change with the batch, on the writer, in press order. Never dropped
        on quit; if it fails the owner is told at once, before any close."""
        self._run_writer(lambda runner: store_queued_change(runner.store, next_box), NOT_KEPT)

    def _take_queued_layout(self) -> bool | None:
        """At a new holder's scan press: the change that scan applies, no longer cancellable."""
        layout, self._queued_layout = self._queued_layout, None
        if layout is not None:
            self._layout_in_flight = layout
            self._state = dataclasses.replace(self._state, queued_layout="")
        return layout

    def _restore_queued_layout(self, manifest) -> None:
        """When a batch is attached or detached (``manifest`` None): what the batch file keeps."""
        writable = manifest is not None and self._session is not None and self._session.runner
        self._queued_layout = queued_change(manifest) if writable else None
        self._layout_in_flight = None
        self._queue_place = (manifest.box, manifest.section) if writable else None

    def _queued_layout_refusal(self, session) -> str | None:
        """Outside the lock, before Load & scan moves the holder: why the queued change could
        not be applied to the holder it is about to load. Reads the last refreshed manifest
        (never waits for a write) at the batch's real place; the scan job checks again."""
        with self._lock:
            next_box, manifest, place = self._queued_layout, self._manifest, self._queue_place
        if next_box is None or session is None or session.runner is None or manifest is None:
            return None
        if place is not None:
            manifest = dataclasses.replace(manifest, box=place[0], section=place[1])
        refusal = section_change_refusal(session.store, manifest, next_box)
        if refusal is None:
            return None
        return f"{refusal} Or cancel “Next holder → {_shown_text(manifest, next_box)}”."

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
                self._layout_in_flight = None

    def _queued_layout_fields(self, session, manifest) -> dict:
        """The two ``AppState`` fields, on every published refresh."""
        text = ""
        if self._queued_layout is not None and manifest is not None:
            text = _shown_text(manifest, self._queued_layout)
        can_queue = bool(
            session is not None
            and session.runner is not None
            and manifest is not None
            and manifest.collection
            and self._section_hard_refusal() is None
            and self._layout_in_flight is None
            and (self._queued_layout is not None or self._section_refusal() is not None)
        )
        return {"queued_layout": text, "can_queue_section": can_queue}


def _place_text(box: int, section: str, next_box: bool) -> str:
    new_box, new_section = next_place(box, section, next_box=next_box)
    return f"Box {new_box}" if next_box else f"Section {new_section}"


def _shown_text(manifest, next_box: bool) -> str:
    """Never empty while a change is queued, so its row and Cancel always show."""
    try:
        return _place_text(manifest.box, manifest.section, next_box)
    except BatchError:
        return "next box" if next_box else "next section"
