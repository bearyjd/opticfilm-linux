"""The scanner interface the rest of the program depends on."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable

from opticfilm_linux.model import RawSweep, ScanSettings


class ScanError(RuntimeError):
    """A scan could not be carried out."""


class NotSupportedYet(ScanError):
    """The requested operation depends on driver support that does not exist yet."""


class ScannerNotReady(ScanError):
    """A scan was requested while the scanner was not ready."""


class ScannerStatus(StrEnum):
    NOT_CONNECTED = "not_connected"
    BUSY = "busy"
    NOT_READY = "not_ready"  # connected, but no tray loaded or not yet settled
    READY = "ready"
    ERROR = "error"
    UNKNOWN = "unknown"  # the backend cannot tell
    INTERRUPTED = "interrupted"  # a command was cut off: the owner must confirm a reset


# The only statuses in which an Eject press may be acted on (a holder may be absent, as in the UI).
BUTTON_STATUSES = (ScannerStatus.READY, ScannerStatus.NOT_READY)
# A fault: what the holder latch knew no longer holds, and an owner's move is refused.
FAULT_STATUSES = (ScannerStatus.INTERRUPTED, ScannerStatus.ERROR, ScannerStatus.NOT_CONNECTED)


@dataclass(frozen=True)
class StatusReading:
    """One status answer and, from the same read, whether the Eject button was pressed.

    ``eject_pressed`` is None when this answer read no button (busy, error, not asked).
    """

    status: ScannerStatus
    eject_pressed: bool | None = None
    # True: just switched on (only First load can load it); False: set up, the quick load will
    # do; None: the answer did not say. Extra information, not part of a reading's identity.
    cold: bool | None = field(default=None, compare=False)


@dataclass(frozen=True)
class DeviceInfo:
    vendor_id: int
    product_id: int
    name: str
    bus: int
    address: int


@runtime_checkable
class Scanner(Protocol):
    def scan_holder(self, settings: ScanSettings) -> RawSweep: ...

    def status(self) -> ScannerStatus: ...

    def eject(self) -> None: ...


@runtime_checkable
class HolderControl(Protocol):
    """A scanner that can move the holder: eject it, and load the next one without a terminal.

    Separate from ``Scanner`` so a backend without it is still a scanner; the app then simply
    disables its holder buttons.
    """

    def eject(self) -> None: ...

    def load_next_strip(self) -> None: ...
