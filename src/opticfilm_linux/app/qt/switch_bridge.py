"""Switch collection in the window: the form's carry, and the one scan a click may start.

The scan is a single-use token held on the Qt thread. Everything that can cancel it and the
handling of each new state run on that thread too, so a click either cancels the token or follows
a scan already reserved, exactly as after pressing Scan.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Property, QUrl, Signal, Slot

from opticfilm_linux.app.controller import STATUS_TIMEOUT_S
from opticfilm_linux.app.qt.selection import SelectionBridge
from opticfilm_linux.app.state import AppState, SwitchCarry
from opticfilm_linux.batch.model import BatchDefaults
from opticfilm_linux.scanner.base import ScannerStatus

NOT_SCANNED = (
    "Batch created. The scanner is not ready, so nothing was scanned. Press Scan when it is."
)
TOO_LATE = (
    "Batch created. Starting took too long, so nothing was scanned. Press Scan when the scanner "
    "is ready."
)


@dataclass(frozen=True)
class _ScanToken:
    ticket: int  # the lifecycle ticket of the create this click started
    clicked_at: float  # the controller clock at the click: the deadline runs from here


def _url(path: str) -> str:
    return QUrl.fromLocalFile(path).toString() if path else ""


def carry_map(carry: SwitchCarry | None) -> dict:
    """What the form reads: pure, no file access."""
    if carry is None:
        return {}
    defaults = carry.defaults
    return {
        "path": str(carry.path),
        "name": carry.path.name,
        "parent": _url(str(carry.path.parent)),
        "readonly": carry.readonly,
        "scanReady": carry.scan_ready,
        "sectionSize": carry.section_size,
        "dpi": defaults.dpi,
        "rotation": defaults.rotation,
        "mirror": defaults.mirror,
        "slots": [
            {"position": s.position, "rotation": s.rotation, "mirror": s.mirror}
            for s in defaults.slots
        ],
        "exportFolder": _url(defaults.export_dir),
        "exportFormat": defaults.export_format,
        "jpegSize": defaults.jpeg_size,
        "autoExport": defaults.auto_export,
        "keepRaw": defaults.keep_raw,
    }


class SwitchBridge(SelectionBridge):
    """Mixin base of Bridge: needs its _controller, _state, _flush_now() and scan()."""

    creatingChanged = Signal()  # noqa: N815
    switchCarryChanged = Signal()  # noqa: N815
    switchCarry = Property(  # noqa: N815
        "QVariantMap", lambda self: self._form_map, notify=switchCarryChanged
    )
    creating = Property(bool, lambda self: self._create_ticket is not None, notify=creatingChanged)

    def _init_switch(self, clock: Callable[[], float]) -> None:
        # Must be the controller's clock: the token's click time is read from it (both
        # time.monotonic in qt/app.py; the tests pass one shared clock to both).
        self._switch_clock = clock
        self._form_carry: SwitchCarry | None = None  # held until some batch attaches
        self._form_map: dict = {}
        self._armed = False  # a click on a button labelled Scan, not yet consumed by newBatch
        self._token: _ScanToken | None = None
        self._create_ticket: int | None = None

    def _drop_scan_intent(self) -> None:
        """Any other owner action: no switch scan follows it."""
        self._armed = False
        self._token = None

    @Slot()
    def switchCollection(self) -> None:  # noqa: N802
        self._drop_scan_intent()
        self._flush_now()
        self._controller.switch_close(self._state.batch_session)

    @Slot()
    def cancelSwitchCollection(self) -> None:  # noqa: N802
        """Open the batch that was closed, read-only if it was."""
        self._drop_scan_intent()
        carry = self._form_carry
        if carry is not None:
            self._pending.clear()
            self._controller.open_batch(Path(carry.path), readonly=carry.readonly)

    @Slot()
    def armSwitchScan(self) -> None:  # noqa: N802
        """The owner clicked a button labelled Scan; the next newBatch may carry a scan."""
        self._armed = True

    def _switch_base(self) -> BatchDefaults | None:
        return None if self._form_carry is None else self._form_carry.defaults

    def _create_started(self, ticket: int) -> None:
        """newBatch handed a create to the controller (ticket 0: it was refused)."""
        self._pending.clear()  # edits queued for a batch that is going away
        armed, self._armed = self._armed, False
        self._token = _ScanToken(ticket, self._switch_clock()) if armed and ticket else None
        if ticket:
            self._create_ticket = ticket
            self.creatingChanged.emit()

    def _create_running(self) -> bool:
        """newBatch while a create is running is ignored; only the click's arm is dropped."""
        if self._create_ticket is not None:
            self._armed = False
        return self._create_ticket is not None

    def _note_switch_state(self, state: AppState) -> None:
        """Before the window re-reads: the form's carry, and whether a create is still running."""
        carry = state.switch_carry
        if carry is not None and carry != self._form_carry:
            self._form_carry, self._form_map = carry, carry_map(carry)
            self.switchCarryChanged.emit()
        elif carry is None and state.batch_session != 0 and self._form_carry is not None:
            self._form_carry, self._form_map = None, {}
            self.switchCarryChanged.emit()
        ticket = self._create_ticket
        if ticket is not None and state.lifecycle_finished >= ticket:
            self._create_ticket = None
            self.creatingChanged.emit()

    def _run_scan_token(self, state: AppState) -> None:
        """After each state: start the click's scan once its batch can scan, or drop the token."""
        token = self._token
        if token is None or state.lifecycle_finished < token.ticket:
            return
        created = state.created
        if (
            created is None
            or created.ticket != token.ticket
            or state.batch_session != created.batch_session
            or state.readonly
            or state.scan_pending
        ):
            self._token = None  # a failed create shows its banner; another batch is not the click's
            return
        # From the click, not the attach: a create held up behind the old batch's last job must not
        # start the motor long after the owner clicked
        if self._switch_clock() > token.clicked_at + STATUS_TIMEOUT_S:
            self._token = None
            self._controller.show_notice(TOO_LATE)
        elif state.can_scan:
            self._token = None
            self.scan()
        elif state.scanner is not ScannerStatus.UNKNOWN:
            self._token = None
            self._controller.show_notice(NOT_SCANNED)
