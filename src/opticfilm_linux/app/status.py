"""Scanner status without ever blocking the app.

The status is asked for on a short-lived daemon thread and cached. A backend that hangs is
reported as an error once it has not answered for ``timeout_s``; everything else (the window
state, the runner's readiness check, shutdown) reads the cache and so cannot hang with it.
"""

import threading
from collections.abc import Callable

from opticfilm_linux.model import RawSweep, ScanSettings
from opticfilm_linux.scanner.base import (
    BUTTON_STATUSES,
    FAULT_STATUSES,
    Scanner,
    ScannerStatus,
    StatusReading,
)

PRESS_TTL_S = 2.0  # a press not taken within a few polls is stale: a paused UI must not act later


class StatusPoller:
    def __init__(
        self,
        scanner: Scanner,
        clock: Callable[[], float],
        timeout_s: float,
        on_problem: Callable[[str, str], None],
        press_ttl_s: float = PRESS_TTL_S,
        begin_operation: Callable[[], int] = lambda: 0,
        on_reading: Callable[[ScannerStatus, int], None] = lambda _status, _sequence: None,
    ) -> None:
        self._begin_operation = begin_operation
        self._on_reading = on_reading
        self._request_sequence = 0
        self._status_sequence = 0
        self._scanner = scanner
        self._clock = clock
        self._timeout_s = timeout_s
        self._on_problem = on_problem
        self._lock = threading.Lock()
        self._status = ScannerStatus.UNKNOWN
        self._cold: bool | None = None  # from the same answer as _status
        self._started: float | None = None  # set while a request is out
        self._reported_error = False
        self._closed = False
        self._idle = threading.Event()  # set while no request is out
        self._idle.set()
        self._button: bool | None = None  # last eject-button reading; None: no baseline yet
        self._press_at: float | None = None  # when a new press was seen, until it is taken
        self._press_ttl_s = press_ttl_s

    def close(self) -> None:
        """The batch is gone: a request still out must not report to whatever is open next."""
        with self._lock:
            self._closed = True

    def wait_idle(self, timeout_s: float) -> bool:
        """Wait until no request is out; False if one is still out after ``timeout_s``."""
        return self._idle.wait(timeout_s)

    def poll(self) -> None:
        """Ask the scanner in the background, unless an earlier request is still out."""
        with self._lock:
            if self._closed or self._started is not None:
                return  # closed: the batch is gone, its scanner must not be asked again
            self._request_sequence = self._begin_operation()
            self._started = self._clock()
            self._idle.clear()
        threading.Thread(target=self._ask, name="app-scanner-status", daemon=True).start()

    def take_eject_press(self) -> bool:
        """True once per new press of the Eject button. The first reading after a start, and the
        first after any poll that read nothing, only set the baseline: it may be a stale press."""
        with self._lock:
            seen, self._press_at = self._press_at, None
            return seen is not None and self._clock() - seen <= self._press_ttl_s

    def current(self) -> ScannerStatus:
        return self.snapshot()[0]

    def peek(self) -> ScannerStatus:
        """``current()`` without the lock or a report, for a caller holding the controller's lock:
        ``_report`` takes that one under this one, so this one is never taken under it. ``_ask``
        stores the status before it clears ``_started``, so this order reads no older answer."""
        started = self._started
        if started is not None and self._clock() - started > self._timeout_s:
            return ScannerStatus.ERROR
        return self._status

    def peek_cold(self) -> bool | None:
        """Whether the last answer showed a scanner just switched on; None when it did not say.
        Lock-free like ``peek``, for a caller holding the controller's lock."""
        return self._cold

    def snapshot(self) -> tuple[ScannerStatus, int]:
        """Cached status and the generation of the request that observed it."""
        with self._lock:
            started, status = self._started, self._status
            sequence = self._status_sequence
            request_sequence = self._request_sequence
        if started is None or self._clock() - started <= self._timeout_s:
            return status, sequence
        self._report("Scanner not responding", "the scanner did not answer a status request")
        return ScannerStatus.ERROR, request_sequence

    def _ask(self) -> None:
        pressed: bool | None = None
        cold: bool | None = None
        try:
            ask = getattr(self._scanner, "status_reading", None)
            reading = ask() if callable(ask) else StatusReading(self._scanner.status())
            status, problem, cold = reading.status, None, reading.cold
            if status in BUTTON_STATUSES:  # a press beside any other status is not acted on
                pressed = reading.eject_pressed
        except Exception as exc:  # the backend may raise anything; show it, keep polling
            status, problem = ScannerStatus.ERROR, f"{type(exc).__name__}: {exc}"
        self._tell_reading(status)  # before it shows: no later answer can be seen ahead of it
        with self._lock:
            self._status_sequence = self._request_sequence
            self._status, self._cold, self._started = status, cold, None
            self._idle.set()
            if pressed is not None and self._button is not None and pressed and not self._button:
                self._press_at = self._clock()
            self._button = pressed  # None (no usable reading) also drops the baseline
            if status is not ScannerStatus.ERROR:
                self._reported_error = False
        if problem is not None:
            self._report("Scanner error", problem)

    def _tell_reading(self, status: ScannerStatus) -> None:
        """Hand on every answer: a refresh may never sample one that a later answer replaces."""
        started = self._started
        overdue = started is not None and self._clock() - started > self._timeout_s
        if overdue and status not in BUTTON_STATUSES + FAULT_STATUSES:
            status = ScannerStatus.ERROR  # it was shown as an error while it was out
        self._on_reading(status, self._request_sequence)

    def _report(self, message: str, detail: str) -> None:
        # The callback runs under the lock, so ``close()`` cannot return while one is in progress
        # and nothing reaches the callback afterwards.
        with self._lock:
            if self._closed or self._reported_error:
                return
            self._reported_error = True
            self._on_problem(message, detail)


class CachedStatusScanner:
    """The scanner as the runner sees it: ``status()`` is the cached value, never a USB call."""

    def __init__(self, scanner: Scanner, poller: StatusPoller) -> None:
        self._scanner = scanner
        self._poller = poller

    def status(self) -> ScannerStatus:
        return self._poller.current()

    def scan_holder(self, settings: ScanSettings) -> RawSweep:
        return self._scanner.scan_holder(settings)

    @property
    def scan_exit_code(self) -> int | None:
        """The last scan's driver exit code, read by the runner right after that scan."""
        return getattr(self._scanner, "scan_exit_code", None)

    def eject(self) -> None:
        self._scanner.eject()
