"""Immutable records describing a batch of trays and the slides in them."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

from opticfilm_linux.batch.metadata import MetaOverride
from opticfilm_linux.model import ALL_POSITIONS
from opticfilm_linux.output import Format, JpegSize

if TYPE_CHECKING:
    from opticfilm_linux.provenance import ScanEvidence

ROTATIONS = (0, 90, 180, 270)
BRIGHTNESS_RANGE = (-2.0, 2.0)

Mode = Literal["positive", "negative"]
SlideKey = tuple[int, int]  # (tray number, 1-based holder position)


class TrayStage(StrEnum):
    SCANNING = "scanning"
    SCANNED = "scanned"  # raw saved, waiting for enhancement
    ENHANCING = "enhancing"
    REVIEW = "review"
    EXPORTED = "exported"
    FAILED = "failed"


class SlideStatus(StrEnum):
    PENDING = "pending"
    NEEDS_LOOK = "needs_look"
    ACCEPTED = "accepted"
    BLANK = "blank"  # detected as a clear window in the raw scan (has a fingerprint)
    SKIPPED = "skipped"  # left out of the scan on purpose: no raw data, never exported


# Openings that never deliver an export: their slide number stays free.
NO_DELIVERY = frozenset({SlideStatus.BLANK, SlideStatus.SKIPPED})


class Flag(StrEnum):
    TOO_DARK = "too_dark"
    TOO_BRIGHT = "too_bright"
    CLIPPING = "clipping"
    DUST = "dust"


# Flags that only describe the picture (the enhancement itself succeeded): such slides are
# exported like the rest and listed for a later look instead of holding the tray. Dust is
# advisory because the infrared mask routinely covers more than DUST_FRACTION on real slides
# and the dust filter already cleans them. Dark, bright and clipped can mean a lamp or
# exposure fault, so they still wait for the owner.
ADVISORY_FLAGS = frozenset({Flag.DUST})


def advisory_only(flags: tuple[Flag, ...]) -> bool:
    return bool(flags) and all(f in ADVISORY_FLAGS for f in flags)


def _check_orientation(rotation: int, mirror: bool) -> None:
    if type(rotation) is not int or rotation not in ROTATIONS:
        raise ValueError(f"rotation must be one of {ROTATIONS}, got {rotation!r}")
    if type(mirror) is not bool:
        raise ValueError(f"mirror must be true or false, got {mirror!r}")


@dataclass(frozen=True)
class SlideSettings:
    """Per-slide overrides on top of the batch defaults; ``None`` means use the default."""

    rotation: int = 0
    brightness_ev: float = 0.0
    color_strength: float | None = None
    grain_strength: float | None = None
    sharpen_amount: float | None = None
    mirror: bool = False  # flipped left-right after turning, on top of the batch default

    def __post_init__(self) -> None:
        _check_orientation(self.rotation, self.mirror)
        low, high = BRIGHTNESS_RANGE
        if not low <= self.brightness_ev <= high:
            raise ValueError(f"brightness_ev must be between {low} and {high}")
        if self.color_strength is not None and not 0.0 <= self.color_strength <= 1.0:
            raise ValueError("color_strength must be between 0 and 1")
        for name in ("grain_strength", "sharpen_amount"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValueError(f"{name} must not be negative")


@dataclass(frozen=True)
class ExportRecord:
    path: str
    width: int
    height: int
    scan_dpi: int
    delivered_dpi: int
    scan_token: str
    raw_sha256: str = ""
    export_path: str = ""
    size_bytes: int = 0
    sha256: str = ""
    render_signature: str = ""
    meta_signature: str = ""  # what the JPEG says about description and date; "" = nothing
    # Written before a metadata rewrite replaces the file: the hash and size the file will have,
    # so a crash between the rename and saving the new receipt can be told from a foreign edit.
    pending_sha256: str = ""
    pending_size: int = 0


@dataclass(frozen=True)
class EmptyConfirmation:
    sweep_version: int
    fingerprint: str

    def __post_init__(self) -> None:
        if type(self.sweep_version) is not int or self.sweep_version < 1:
            raise ValueError("empty confirmation needs a positive sweep version")
        if not isinstance(self.fingerprint, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.fingerprint
        ):
            raise ValueError("empty confirmation needs a SHA-256 fingerprint")


@dataclass(frozen=True)
class SlideRecord:
    position: int  # 1-based holder position
    status: SlideStatus = SlideStatus.PENDING
    flags: tuple[Flag, ...] = ()
    settings: SlideSettings = field(default_factory=SlideSettings)
    owner_decided: bool = False
    auto_accepted: bool = False
    blank_fingerprint: str = ""
    empty_confirmed: EmptyConfirmation | None = None
    exported: bool = False
    preview_stale: bool = False  # settings changed but the preview was not redone yet
    export_path: str = ""
    export_size: tuple[int, ...] = ()
    export_sha256: str = ""
    exports: tuple[ExportRecord, ...] = ()
    meta: MetaOverride = MetaOverride()


def _check_location(collection: str, box: int, section: str) -> str:
    if not isinstance(collection, str):
        raise ValueError("collection must be a string")
    collection = unicodedata.normalize("NFC", collection)
    if (
        (collection and not collection.strip())
        or collection.lstrip().startswith(".")
        or any(c in collection for c in ("/", "\\"))
        or any(unicodedata.category(c) in ("Cc", "Cs") for c in collection)
    ):
        raise ValueError(
            "collection must be a nonblank folder name "
            "without a leading dot, separators or controls"
        )
    if len(collection) > 64 or len(collection.encode("utf-8")) > 200:
        raise ValueError("collection must be at most 64 characters and 200 UTF-8 bytes")
    if type(box) is not int or box < 1:
        raise ValueError("box must be a positive integer")
    if not isinstance(section, str) or re.fullmatch(r"[a-f]|0[1-9]|[1-9][0-9]", section) is None:
        raise ValueError("section must be a-f or 01-99")
    return collection


@dataclass(frozen=True)
class TrayLocation:
    collection: str
    box: int
    section: str
    start: int
    capacity: int

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "collection", _check_location(self.collection, self.box, self.section)
        )
        if not self.collection:
            raise ValueError("a tray location needs a collection")
        if type(self.start) is not int or not 1 <= self.start <= 999:
            raise ValueError("start must be between 1 and 999")
        if type(self.capacity) is not int or self.capacity not in (4, 6):
            raise ValueError("capacity must be 4 or 6")


AutoState = Literal[
    "", "pending", "exported", "verified", "freed", "held", "failed", "off", "blocked"
]


@dataclass(frozen=True)
class TrayRecord:
    number: int
    stage: TrayStage
    mode: Mode = "positive"
    sweep_version: int = 1
    slides: tuple[SlideRecord, ...] = ()
    error: str | None = None
    raw_removed: bool = False
    cleanup_sweeps: tuple[int, ...] = ()
    auto: AutoState = ""
    auto_error: str = ""
    auto_failed: tuple[int, ...] = ()
    auto_flagged: tuple[int, ...] = ()
    location: TrayLocation | None = None
    evidence: ScanEvidence | None = None
    meta: MetaOverride = MetaOverride()
    skipped: tuple[int, ...] = ()  # holder openings not scanned on purpose, ascending
    # The owner finished the collection with this tray in it: finishing is the approval to remove
    # its working scans (batch/finish.py). Only ever set in a work-area batch.
    finished: bool = False
    base_sweep: int = 1  # a later sweep replaced an earlier one: see ``rescan.needs_approval``
    before_rescan: TrayRecord | None = None  # until a re-scan is ready to review

    def __post_init__(self) -> None:
        check_skipped(self.skipped)
        _check_skipped_records(self.skipped, self.slides)


def check_skipped(skipped: tuple[int, ...]) -> None:
    """Refuse a skipped-openings list that is not ascending and unique within 1-4, or all four."""
    if (
        type(skipped) is not tuple
        or any(type(p) is not int or p not in ALL_POSITIONS for p in skipped)
        or list(skipped) != sorted(set(skipped))
        or len(skipped) >= len(ALL_POSITIONS)
    ):
        raise ValueError(
            f"skipped openings must be ascending, unique, within 1-4 and not all four, "
            f"got {skipped!r}"
        )


def _check_skipped_records(skipped: tuple[int, ...], slides: tuple[SlideRecord, ...]) -> None:
    """A skipped opening has a SKIPPED record from the moment its scan starts, and only it."""
    recorded = sorted(s.position for s in slides if s.status is SlideStatus.SKIPPED)
    if recorded != list(skipped):
        raise ValueError(f"skipped openings {skipped} but skipped slide records at {recorded}")


@dataclass(frozen=True)
class SlotOrientation:
    """How the slide in one holder slot of every tray is turned, on top of the batch's own.

    Slots are often loaded the same way tray after tray, so this saves fixing each slide by hand.
    It is applied when a slide is rendered, never copied into the slide's own settings.
    """

    position: int  # 1-based holder slot
    rotation: int = 0
    mirror: bool = False

    def __post_init__(self) -> None:
        if type(self.position) is not int or self.position < 1:
            raise ValueError(f"slot numbers start at 1, got {self.position!r}")
        _check_orientation(self.rotation, self.mirror)
        if self.rotation == 0 and not self.mirror:
            raise ValueError(f"slot {self.position} would not change anything; leave it out")


def _check_slots(slots: object) -> None:
    if type(slots) is not tuple or not all(type(s) is SlotOrientation for s in slots):
        raise ValueError("slots must be a tuple of SlotOrientation")
    positions = [s.position for s in slots]
    if any(a >= b for a, b in zip(positions, positions[1:], strict=False)):
        raise ValueError(f"slots must be in order, each slot only once, got {positions}")


@dataclass(frozen=True)
class BatchDefaults:
    dpi: int = 3600
    infrared: bool = True
    mode: Mode = "positive"
    skip_blank: bool = True
    remove_dust: bool = True
    color_strength: float = 1.0
    grain_strength: float = 0.3
    sharpen_amount: float = 0.5
    rotation: int = 0  # how every slide of the batch is turned (see ``options_for``)
    mirror: bool = False  # whether every slide of the batch is flipped left-right
    slots: tuple[SlotOrientation, ...] = ()  # per holder slot, applied after the above

    export_dir: str = ""
    export_format: Format = "jpeg"
    jpeg_size: JpegSize = "full"
    auto_export: bool = False
    keep_raw: bool = False

    def __post_init__(self) -> None:
        _check_orientation(self.rotation, self.mirror)
        _check_slots(self.slots)
        for name in ("auto_export", "keep_raw"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be a boolean")
        if not isinstance(self.export_dir, str):
            raise ValueError("export_dir must be a string")
        if self.export_format not in ("tiff16", "png8", "jpeg"):
            raise ValueError("export_format must be tiff16, png8 or jpeg")
        if self.jpeg_size not in ("full", "3600"):
            raise ValueError("jpeg_size must be full or 3600")


@dataclass(frozen=True)
class BatchManifest:
    name: str
    album: str = ""
    date: str | None = None
    defaults: BatchDefaults = field(default_factory=BatchDefaults)
    trays: tuple[TrayRecord, ...] = ()
    version: int = 1
    first_tray_released: bool = False
    released_render: BatchDefaults | None = None
    collection: str = ""
    box: int = 1
    section: str = "a"
    section_size: int = 140
    description: str = ""
    # A quick-path batch (in its collection folder's working-scans subfolder, or in the app's
    # old work area): its working scans are removed when the owner finishes the collection
    # (batch/finish.py). Such a batch is manifest version 2, which older app versions
    # refuse to open instead of dropping these fields.
    work_area: bool = False
    finished: bool = False  # the owner ended the collection; it takes no new scan

    def __post_init__(self) -> None:
        if type(self.first_tray_released) is not bool:
            raise ValueError("first_tray_released must be a boolean")
        if type(self.work_area) is not bool or type(self.finished) is not bool:
            raise ValueError("work_area and finished must be booleans")
        if self.finished and not self.work_area:
            raise ValueError("only a work-area batch can be finished")
        if not self.finished and any(t.finished for t in self.trays):
            raise ValueError("a tray is finished only with its whole collection")
        object.__setattr__(
            self, "collection", _check_location(self.collection, self.box, self.section)
        )
        if type(self.section_size) is not int or not 1 <= self.section_size <= 999:
            raise ValueError("section_size must be between 1 and 999")
