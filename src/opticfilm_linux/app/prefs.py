"""Remembered preferences and the recent-batches list, behind a tiny storage interface.

The Qt layer backs ``Prefs`` with ``QSettings``; tests use ``MemoryPrefs``.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from opticfilm_linux.batch.store import BatchIdentity
from opticfilm_linux.output import Format, JpegSize

DPI_CHOICES = (600, 1200, 2400, 3600, 7200)
DEFAULT_DPI = 3600  # owner decision 2026-11-07: never below 3600; 7200 is too slow for a big job
# Keep the raw scans after export. ONE switch for new batches: set False to let the app free each
# tray's raw scans after its export is verified (that path has not run on hardware yet).
DEFAULT_KEEP_RAW = True
MAX_RECENT = 10
RECENT_KEY = "recent_batches"
LAST_WRITABLE_KEY = "last_writable_batch"
FALLBACK_NAME = "batch"
THEME_KEY = "theme"
DEFAULT_THEME = "dark"
THEMES = ("dark", "light")
EXPORT_FOLDER_KEY = "export_folder"
EXPORT_FORMAT_KEY = "export_format"
EXPORT_JPEG_SIZE_KEY = "export_jpeg_size"
LAST_COLLECTION_KEY = "last_collection"
LAST_ALBUM_KEY = "last_album"
LAST_SECTION_KEY = "last_section"
LAST_SECTION_SIZE_KEY = "last_section_size"
LAST_BOX_KEY = "last_box"
MAX_BOX = 999999  # the New batch Box field's upper limit
MAX_SECTION_SIZE = 999  # and Slides per section's
AUTO_EJECT_KEY = "workflow/auto_eject"
SKIP_EMPTY_KEY = "workflow/skip_empty"
SKIP_GAPS_KEY = "workflow/skip_gaps"
AUTO_EXPORT_KEY = "workflow/auto_export_default"
LOAD_AND_SCAN_KEY = "workflow/load_and_scan"
UPDATE_METADATA_KEY = "workflow/update_exported_metadata_automatically"
HOLDER_ALERTS_KEY = "workflow/holder_alerts"  # a sound and notification when a holder is done
SWITCH_KEYS = (
    AUTO_EJECT_KEY,
    SKIP_EMPTY_KEY,
    SKIP_GAPS_KEY,
    AUTO_EXPORT_KEY,
    LOAD_AND_SCAN_KEY,
    UPDATE_METADATA_KEY,
    HOLDER_ALERTS_KEY,
)
_SWITCH_ON = ("1", "true")
# Starting value of a switch that was never saved. A saved "0" or "1" always wins over this.
SWITCH_DEFAULTS = {
    AUTO_EXPORT_KEY: True,
    SKIP_EMPTY_KEY: True,
    UPDATE_METADATA_KEY: True,
    HOLDER_ALERTS_KEY: True,  # owner decision 2026-12-25 (PR #182)
}


class Prefs(Protocol):
    def get(self, key: str, default: str | None = None) -> str | None: ...

    def set(self, key: str, value: str) -> None: ...


class MemoryPrefs:
    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._values.get(key, default)

    def set(self, key: str, value: str) -> None:
        self._values[key] = value


def read_theme(prefs: Prefs) -> str:
    """Old settings and unrecognized values start in the application's dark theme."""
    value = prefs.get(THEME_KEY, DEFAULT_THEME)
    return value if value in THEMES else DEFAULT_THEME


def remember_theme(prefs: Prefs, name: str) -> None:
    if name not in THEMES:
        raise ValueError(f"Unknown theme: {name}")
    prefs.set(THEME_KEY, name)


def read_switch(prefs: Prefs, key: str) -> bool:
    """A saved workflow switch; never saved: ``SWITCH_DEFAULTS`` (off if not listed there).

    A saved value that is malformed is off."""
    if key not in SWITCH_KEYS:
        return False
    saved = (prefs.get(key) or "").strip().lower()
    if not saved:
        return SWITCH_DEFAULTS.get(key, False)
    return saved in _SWITCH_ON


def remember_switch(prefs: Prefs, key: str, value: bool) -> None:
    if key not in SWITCH_KEYS:
        raise ValueError(f"Unknown workflow switch: {key}")
    prefs.set(key, "1" if value else "0")


@dataclass(frozen=True)
class RecentBatch:
    path: Path
    exists: bool


@dataclass(frozen=True)
class ExportDefaults:
    """Starting choices for a new batch; existing batches use their manifest."""

    folder: str = ""
    format: Format = "jpeg"
    jpeg_size: JpegSize = "3600"  # equals "full" at 3600 dpi; caps a 7200 dpi scan at 3600


def export_defaults(prefs: Prefs) -> ExportDefaults:
    fmt = prefs.get(EXPORT_FORMAT_KEY)
    size = prefs.get(EXPORT_JPEG_SIZE_KEY)
    return ExportDefaults(
        folder=prefs.get(EXPORT_FOLDER_KEY, "") or "",
        format=cast(Format, fmt) if fmt in ("jpeg", "png8", "tiff16") else "jpeg",
        jpeg_size=cast(JpegSize, size) if size in ("full", "3600") else "3600",
    )


@dataclass(frozen=True)
class LayoutDefaults:
    """Guesses for a new batch's filing fields from the previous batch; all editable."""

    collection: str = ""
    album: str = ""
    section: str = ""
    section_size: int = 0  # 0: none remembered, keep the form's own default
    next_box: int = 1


def _positive_int(text: str | None) -> int:
    try:
        value = int(text or "")
    except ValueError:
        return 0
    return max(value, 0)


def layout_defaults(prefs: Prefs) -> LayoutDefaults:
    return LayoutDefaults(
        collection=prefs.get(LAST_COLLECTION_KEY, "") or "",
        album=prefs.get(LAST_ALBUM_KEY, "") or "",
        section=prefs.get(LAST_SECTION_KEY, "") or "",
        section_size=min(_positive_int(prefs.get(LAST_SECTION_SIZE_KEY)), MAX_SECTION_SIZE),
        next_box=min(_positive_int(prefs.get(LAST_BOX_KEY)) + 1, MAX_BOX),
    )


def remember_layout(
    prefs: Prefs, collection: str, album: str, section: str, section_size: int, box: int
) -> None:
    prefs.set(LAST_COLLECTION_KEY, collection)
    prefs.set(LAST_ALBUM_KEY, album)
    prefs.set(LAST_SECTION_KEY, section)
    prefs.set(LAST_SECTION_SIZE_KEY, str(section_size))
    prefs.set(LAST_BOX_KEY, str(box))


def remember_export(prefs: Prefs, folder: str, fmt: Format, jpeg_size: JpegSize) -> None:
    prefs.set(EXPORT_FOLDER_KEY, folder)
    prefs.set(EXPORT_FORMAT_KEY, fmt)
    prefs.set(EXPORT_JPEG_SIZE_KEY, jpeg_size)


def _stored(prefs: Prefs) -> list[str]:
    try:
        data = json.loads(prefs.get(RECENT_KEY, "[]") or "[]")
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, str)]


def recent_batches(prefs: Prefs) -> tuple[RecentBatch, ...]:
    return tuple(RecentBatch(Path(p), Path(p).exists()) for p in _stored(prefs))


def remember_batch(prefs: Prefs, path: Path) -> None:
    kept = [p for p in _stored(prefs) if p != str(path)]
    prefs.set(RECENT_KEY, json.dumps([str(path), *kept][:MAX_RECENT]))


def forget_batch(prefs: Prefs, path: Path) -> None:
    prefs.set(RECENT_KEY, json.dumps([p for p in _stored(prefs) if p != str(path)]))
    if last_writable(prefs) == path:
        prefs.set(LAST_WRITABLE_KEY, "")


def remember_writable(prefs: Prefs, path: Path, identity: BatchIdentity | None = None) -> None:
    dev, ino = identity if identity is not None else (None, None)
    prefs.set(LAST_WRITABLE_KEY, json.dumps({"path": str(path), "dev": dev, "ino": ino}))


def last_writable(prefs: Prefs) -> Path | None:
    """The saved absolute folder, including legacy settings without an identity."""
    record = last_writable_record(prefs)
    return record[0] if record is not None else None


def last_writable_record(prefs: Prefs) -> tuple[Path, BatchIdentity | None] | None:
    """Read the saved path and identity together, without accessing the batch folder."""
    saved = prefs.get(LAST_WRITABLE_KEY) or ""
    identity = None
    try:
        record = json.loads(saved)
    except ValueError:
        path_text = saved  # legacy preference
    else:
        if not isinstance(record, dict) or not isinstance(record.get("path"), str):
            return None
        path_text = record["path"]
        dev, ino = record.get("dev"), record.get("ino")
        if type(dev) is int and type(ino) is int and dev >= 0 and ino >= 0:
            identity = (dev, ino)
    path = Path(path_text)
    return (path, identity) if path.is_absolute() else None


def batch_subfolder(parent: Path, name: str) -> Path:
    """The folder a new batch named ``name`` is created in; never leaves ``parent``."""
    last = name.replace("\\", "/").split("/")[-1].strip().lstrip(".").strip()
    return parent / (last or FALLBACK_NAME)
