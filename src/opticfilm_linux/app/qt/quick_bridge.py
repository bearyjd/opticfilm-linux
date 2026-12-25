"""The new-batch form's quick path in the window: a base directory picked once and one
description that names the collection folder (see ``app/quick_batch.py``).

Everything here is pure except the folder note, which a ``DestinationCheck`` asks on a worker.
Demo mode has no base directory: its fake scans must never land in the owner's library.
"""

from pathlib import Path

from PySide6.QtCore import Property, QUrl, Signal, Slot

from opticfilm_linux.app import quick_batch
from opticfilm_linux.app.qt.destination import DestinationCheck
from opticfilm_linux.app.qt.switch_bridge import SwitchBridge
from opticfilm_linux.batch.folder_name import FolderReading, read_folder
from opticfilm_linux.batch.metadata import EstimatedDate

# Shown while the folder is being looked at: Create waits, so an existing folder is never used
# without the owner seeing the note first
CHECKING = "Checking the folder…"
NAME_CUT = (
    f"The folder name was shortened to {quick_batch.MAX_FOLDER} characters; "
    "edit it if words you need are missing."
)
CHECK_FAILED = "Could not check the folder, so Create stays off"  # the error follows


def _local(url: str) -> Path | None:
    path = QUrl(url).toLocalFile() if url else ""
    return Path(path) if path else None


def _reading(text: str, date: str) -> FolderReading:
    """The folder name for ``text`` with the date the form will save ("" for none); a date the
    form would refuse leaves the text's own."""
    try:
        saved = EstimatedDate.parse(date.strip()) if date.strip() else None
    except ValueError:
        return read_folder(text)
    return read_folder(text, date=saved)


def _url(path: Path | None) -> str:
    return QUrl.fromLocalFile(str(path)).toString() if path is not None else ""


class QuickBridge(SwitchBridge):
    """Mixin base of Bridge: needs its _demo_dpi and _prefs."""

    placesChanged = Signal()  # noqa: N815
    collectionFolderNoteChanged = Signal()  # noqa: N815

    def _remembered(self) -> tuple[Path | None, Path | None, bool]:
        if self._demo_dpi:
            return None, None, False
        return quick_batch.remembered_places(self._prefs)

    libraryFolder = Property(  # noqa: N815
        str, lambda self: _url(self._remembered()[0]), notify=placesChanged
    )
    workFolder = Property(  # noqa: N815
        str,
        lambda self: _url(
            self._remembered()[1]
            or (quick_batch.default_work_folder(b) if (b := self._remembered()[0]) else None)
        ),
        notify=placesChanged,
    )
    # The working-scans place the owner chose, "" while it follows the base directory
    chosenWorkFolder = Property(  # noqa: N815
        str, lambda self: _url(self._remembered()[1]), notify=placesChanged
    )
    boxFoldersDefault = Property(  # noqa: N815
        bool, lambda self: self._remembered()[2], notify=placesChanged
    )
    collectionFolderNote = Property(  # noqa: N815
        str, lambda self: self._folder_check.problem, notify=collectionFolderNoteChanged
    )
    collectionFolderBlocks = Property(  # noqa: N815
        bool,
        lambda self: quick_batch.blocks(self._folder_check.problem),
        notify=collectionFolderNoteChanged,
    )

    def _start_quick_checks(self) -> None:
        self._folder_check = DestinationCheck(
            self, probe=quick_batch.collection_folder_note, pending=CHECKING, failed=CHECK_FAILED
        )
        self._folder_check.changed.connect(self.collectionFolderNoteChanged)

    def _close_quick_checks(self) -> None:
        self._folder_check.close()

    @Slot(str, str, bool)
    def rememberPlaces(self, library_url: str, work_url: str, box_folders: bool) -> None:  # noqa: N802
        """The base directory, working-scans place and box-folder choice, kept for next time."""
        base = _local(library_url)
        if self._demo_dpi or base is None:
            return
        quick_batch.remember_places(self._prefs, base, _local(work_url), box_folders=box_folders)
        self.placesChanged.emit()

    @Slot(str, str, result=str)
    def folderName(self, text: str, date: str) -> str:  # noqa: N802
        """The collection folder proposed from the description and the date the form will save
        ("" for none; one it would refuse leaves the text's own); a pure guess."""
        return _reading(text, date).name

    @Slot(str, str, result=str)
    def folderNameNote(self, text: str, date: str) -> str:  # noqa: N802
        """Why the proposed folder name holds fewer words than the description, or ""."""
        return NAME_CUT if _reading(text, date).cut else ""

    @Slot(str, str, str, bool, result="QVariantMap")
    def planBatch(self, library_url: str, work_url: str, folder: str, box_folders: bool) -> dict:  # noqa: N802
        """Where a create would put things; pure, no file access."""
        plan = quick_batch.plan_batch(
            _local(library_url), _local(work_url), folder, box_folders=box_folders
        )
        batch = plan.batch_dir
        return {
            "problem": plan.problem,
            # the collection folder; with box and section folders the window adds box and section
            "exportPath": str(plan.export_dir / plan.folder if box_folders else plan.export_dir)
            if plan.export_dir
            else "",
            "exportUrl": _url(plan.export_dir),
            "batchPath": str(batch or ""),
            "batchParentUrl": _url(batch.parent if batch else None),
            "batchFolder": batch.name if batch else "",
            "collection": plan.collection,
            "folder": plan.folder,  # trimmed and NFC: what every check and folder uses
        }

    @Slot(str, str, str)
    def checkCollectionFolder(self, library_url: str, work_url: str, folder: str) -> None:  # noqa: N802
        """What is already at the collection folder, or why the base, the folder or the working
        scans' place cannot be used; arrives in ``collectionFolderNote``."""
        self._folder_check.request(_local(library_url), folder, _local(work_url))
