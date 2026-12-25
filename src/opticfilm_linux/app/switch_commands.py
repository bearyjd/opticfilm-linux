"""Switch collection for the controller: close the open batch and hand its settings on.

Mixed into ``Controller``. The carry is published in the same step that clears the session, so no
state ever shows no batch without it; a plain close, an open or a create clears it again.
"""

from opticfilm_linux.app.state import Banner, Created, SwitchCarry

BATCH_CHANGED = "The batch changed. Press Switch collection again."


class SwitchCommands:
    def _init_switch(self) -> None:
        self._switch_carry: SwitchCarry | None = None
        self._created: Created | None = None
        self._lifecycle_ticket = 0  # batch changes accepted; each one's number
        self._lifecycle_done = 0  # batch changes finished, in the same order

    def _switch_history(self) -> dict:
        """Part of every published state, with or without an open batch."""
        return {
            "switch_carry": self._switch_carry,
            "lifecycle_finished": self._lifecycle_done,
            "created": self._created,
        }

    def _mark_created(self, ticket: int) -> None:
        """Runs on the command worker once a create has attached its batch."""
        with self._lock:
            self._created = Created(ticket, self._batch_session, self._clock())

    def switch_close(self, expected_session: int) -> int:
        """Close the open batch for Switch collection and return the lifecycle ticket.

        Queued on the command worker, so edits queued earlier are committed first."""

        def job() -> None:
            with self._lock:
                session, current, state = self._session, self._batch_session, self._state
                queued = self._scans_queued
            if session is None and state.switch_carry is not None:
                return  # the second half of a double click: this batch is already closed
            if session is None or current != expected_session:
                self._set(_banner=Banner(BATCH_CHANGED))
                return
            manifest = session.store.snapshot()
            runner = session.runner
            # ready as it closed: no scan queued or running, whatever the last published state says
            idle = not queued and not (runner is not None and runner.scan_pending())
            self._detach(
                carry=SwitchCarry(
                    session.store.directory,
                    session.runner is None,
                    idle and state.can_scan and state.batch_session == expected_session,
                    manifest.defaults,
                    manifest.section_size,
                )
            )

        return self._run_lifecycle(job, "Could not close the batch")

    def show_notice(self, message: str) -> None:
        """Say something plain in the banner."""
        self._set(_banner=Banner(message))
