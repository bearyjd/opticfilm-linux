"""When the scanner calls the owner: a holder is done, or something needs their hands.

Qt-free. ``HolderAlerts.observe`` compares each published state with the one before it and
returns at most one ``Alert``. Only new conditions count (edge-triggered), only within the same
open batch, and never once the window is closing. Banners are never read, so a refusal of the
owner's own click never calls anyone. A fault calls only while a scan or a holder movement runs:
with nothing running, a scanner switched off is the owner's doing.
"""

from dataclasses import dataclass

from opticfilm_linux.app.state import AppState, LoadScanStop, ScanEnd
from opticfilm_linux.scanner.base import FAULT_STATUSES, ScannerStatus

DONE = "done"
HELP = "help"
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
    if end.ejected is False:
        body = (
            f"Holder {end.number} is scanned, but the automatic eject did not finish. "
            "Open the app and follow what it says."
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
SCAN_REFUSED = Alert(
    HELP,
    HELP_TITLE,
    "The next holder is loaded, but its scan did not start. Open the app to see why.",
)
# Load & scan stops that call; a close request or a press refused at once finds the owner there.
LOAD_SCAN_ALERTS = {"load": LOAD_FAILED, "scan": SCAN_REFUSED}


class HolderAlerts:
    """Remembers the last state it saw; call ``observe`` with every published state."""

    def __init__(self) -> None:
        self._previous: AppState | None = None
        self._closed = False
        self._help_sent = False  # in this scan episode (from a scan's start to the next one's)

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
            self._help_sent = False  # a batch opened: only its baseline
            return None
        if _began(before, state):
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
        return end

    def _scan_help(self, before: AppState, state: AppState, end: ScanEnd | None) -> list[Alert]:
        """Calls for help about the scan itself: at most one per scan."""
        found = []
        if end is not None and (ended := scan_end_alert(end, state.scanner)).kind == HELP:
            found.append(ended)
        if self._fault_began(before, state):
            found.append(Alert(HELP, HELP_TITLE, FAULT_TEXT[state.scanner]))
        if (stop := _new_stop(before, state)) is not None and stop.reason in LOAD_SCAN_ALERTS:
            found.append(LOAD_SCAN_ALERTS[stop.reason])
        return found

    @staticmethod
    def _fault_began(before: AppState, state: AppState) -> bool:
        """A new fault while a scan or a holder movement (an automatic eject, a load) runs."""
        if state.scanner not in FAULT_STATUSES or before.scanner in FAULT_STATUSES:
            return False
        return any(s.scan_pending or s.holder_busy for s in (before, state))


def _began(before: AppState, state: AppState) -> bool:
    """A new episode: a scan, or a Load & scan press, has just started."""
    if state.scan_pending and not before.scan_pending:
        return True
    return state.load_scan_phase == "loading" and before.load_scan_phase != "loading"


def _new_stop(before: AppState, state: AppState) -> LoadScanStop | None:
    stop = state.load_scan_stop
    if stop is None or stop == before.load_scan_stop or stop.batch_session != state.batch_session:
        return None
    return stop
