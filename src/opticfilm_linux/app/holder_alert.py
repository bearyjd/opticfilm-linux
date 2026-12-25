"""When the scanner calls the owner: a holder is done, or something needs their hands.

Qt-free. ``HolderAlerts.observe`` compares each published state with the one before it and
returns at most one ``Alert``. Only new conditions count (edge-triggered), only within the same
open batch, and never once the window is closing. Banners are never read, so a refusal of the
owner's own click never calls anyone.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass

from opticfilm_linux.app.state import AppState, ScanEnd
from opticfilm_linux.scanner.base import FAULT_STATUSES, ScannerStatus

DONE = "done"
HELP = "help"
# A fault this soon after a scan ended (an eject running, the driver tearing down) still calls.
FAULT_WINDOW_S = 60.0
HELP_TITLE = "The scanner needs you"
FAULT_TEXT = {
    ScannerStatus.INTERRUPTED: "The scanner was cut off. Open the app and follow what it says.",
    ScannerStatus.ERROR: "The scanner reported a problem. Open the app and follow what it says.",
    ScannerStatus.NOT_CONNECTED: (
        "The scanner stopped answering. Check its cable and power, then open the app."
    ),
}


@dataclass(frozen=True)
class Alert:
    kind: str  # DONE or HELP
    title: str
    body: str


def done_alert(number: int) -> Alert:
    return Alert(
        DONE,
        f"Holder {number} is done",
        f"Holder {number} is scanned. Take it out and put the next one in.",
    )


def scan_end_alert(end: ScanEnd, scanner: ScannerStatus) -> Alert:
    """What a scan that just ended asks of the owner."""
    if not end.ok:
        body = f"The scan of holder {end.number} did not finish. Open the app to see why."
        return Alert(HELP, HELP_TITLE, body)
    if end.driver_exit != 0:
        body = (
            f"Holder {end.number} is scanned, but the scanner reported a problem. "
            "Open the app before you take it out."
        )
        return Alert(HELP, HELP_TITLE, body)
    if scanner in FAULT_STATUSES:
        return Alert(HELP, HELP_TITLE, FAULT_TEXT[scanner])
    return done_alert(end.number)


def failed_exports(before: AppState, after: AppState) -> tuple[int, ...]:
    """Trays whose automatic export has just failed."""
    failed = {t.number for t in before.trays if t.auto == "failed"}
    return tuple(t.number for t in after.trays if t.auto == "failed" and t.number not in failed)


def export_alert(number: int) -> Alert:
    body = f"Automatic export of holder {number} failed. Open the app to see which slides."
    return Alert(HELP, HELP_TITLE, body)


LOAD_FAILED = Alert(
    HELP,
    HELP_TITLE,
    "Loading the next holder did not finish. Check that it is seated, then open the app.",
)


class HolderAlerts:
    """Remembers the last state it saw; call ``observe`` with every published state."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._previous: AppState | None = None
        self._closed = False
        self._help_sent = False  # in this scan episode (from a scan's start to the next one's)
        self._ended_at: float | None = None  # when the latest scan of this batch ended

    def close(self) -> None:
        """The window is closing: nothing more, whatever happens to the scan."""
        self._closed = True

    def observe(self, state: AppState) -> Alert | None:
        before, self._previous = self._previous, state
        if self._closed:
            return None
        if (
            before is None
            or state.batch_session == 0
            or state.batch_session != before.batch_session
        ):
            self._help_sent, self._ended_at = False, None  # a batch opened: only its baseline
            return None
        if state.scan_pending and not before.scan_pending:
            self._help_sent = False
        end = self._new_end(before, state)
        scan = self._scan_help(before, state, end)
        if scan and not self._help_sent:
            self._help_sent = True
            return scan[0]
        exports = failed_exports(before, state)
        if exports:
            return export_alert(exports[0])
        if end is not None and not scan:
            return done_alert(end.number)
        return None  # nothing new, or this scan already called for help once

    def _new_end(self, before: AppState, state: AppState) -> ScanEnd | None:
        end = state.scan_end
        if end is None or end == before.scan_end or end.batch_session != state.batch_session:
            return None
        self._ended_at = self._clock()
        return end

    def _scan_help(self, before: AppState, state: AppState, end: ScanEnd | None) -> list[Alert]:
        """Calls for help about the scan itself: at most one per scan."""
        found = []
        if end is not None and (ended := scan_end_alert(end, state.scanner)).kind == HELP:
            found.append(ended)
        if self._fault_began(before, state):
            found.append(Alert(HELP, HELP_TITLE, FAULT_TEXT[state.scanner]))
        if state.load_scan_phase == "failed" and before.load_scan_phase != "failed":
            found.append(LOAD_FAILED)
        return found

    def _fault_began(self, before: AppState, state: AppState) -> bool:
        if state.scanner not in FAULT_STATUSES or before.scanner in FAULT_STATUSES:
            return False
        if state.scan_pending or before.scan_pending:
            return True
        ended = self._ended_at
        return ended is not None and self._clock() - ended <= FAULT_WINDOW_S
