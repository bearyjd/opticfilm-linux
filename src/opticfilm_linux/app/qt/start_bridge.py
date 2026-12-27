"""Start-page slots of the bridge: creating a batch and checking what its form asks for."""

import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QUrl, Signal, Slot

from opticfilm_linux.app.prefs import (
    batch_subfolder,
    last_writable,
    last_writable_record,
    recent_batches,
)
from opticfilm_linux.app.qt import form_checks
from opticfilm_linux.app.qt.destination import DestinationCheck
from opticfilm_linux.app.qt.quick_bridge import QuickBridge
from opticfilm_linux.batch.batch_name import guess_batch_name
from opticfilm_linux.batch.guess import guess_batch
from opticfilm_linux.batch.metadata import EstimatedDate
from opticfilm_linux.batch.slots import slot_orientations


def _form_slots(rotations: list[int] | None, mirrors: list[bool] | None):
    """The slot rows' turns and mirrors, slot 1 first, as the batch's canonical slots."""
    turned = {i: int(r) for i, r in enumerate(rotations or (), start=1)}
    return slot_orientations(turned, [i for i, m in enumerate(mirrors or (), start=1) if m])


class StartBridge(QuickBridge):
    """Mixin base of Bridge: needs its _controller, _demo_dpi, _destination, _pending and _prefs."""

    prefillParentChanged = Signal()  # noqa: N815
    nameTakenProblemChanged = Signal()  # noqa: N815
    exportFolderNoteChanged = Signal()  # noqa: N815
    prefillParent = Property(  # noqa: N815
        str, lambda self: self._parent_check.problem, notify=prefillParentChanged
    )
    nameTakenProblem = Property(  # noqa: N815
        str, lambda self: self._name_check.problem, notify=nameTakenProblemChanged
    )
    exportFolderNote = Property(  # noqa: N815
        str, lambda self: self._export_note_check.problem, notify=exportFolderNoteChanged
    )

    def _start_form_checks(self) -> None:
        self._parent_check = DestinationCheck(self, probe=form_checks.prefill_parent, pending="")
        self._parent_check.changed.connect(self.prefillParentChanged)
        self._name_check = DestinationCheck(self, probe=form_checks.name_taken, pending="")
        self._name_check.changed.connect(self.nameTakenProblemChanged)
        self._start_quick_checks()
        note = form_checks.export_folder_note
        self._export_note_check = DestinationCheck(self, probe=note, pending="")
        self._export_note_check.changed.connect(self.exportFolderNoteChanged)

    def _close_form_checks(self) -> None:
        self._parent_check.close()
        self._name_check.close()
        self._close_quick_checks()
        self._export_note_check.close()

    @Slot()
    def requestParentPrefill(self) -> None:  # noqa: N802
        """Ask where a new batch could go; the answer arrives in ``prefillParent``.

        Demo mode offers nothing: its fake scans must not land beside real batches."""
        self._parent_check.request(None if self._demo_dpi else last_writable(self._prefs))

    @Slot(str, str)
    def checkBatchName(self, parent_url: str, name: str) -> None:  # noqa: N802
        """Ask whether the name is taken; the answer arrives in ``nameTakenProblem``."""
        self._name_check.request(QUrl(parent_url).toLocalFile(), name)

    @Slot(str)
    def checkExportFolder(self, folder_url: str) -> None:  # noqa: N802
        """Ask whether the export folder already holds another batch's pictures; the answer
        arrives in ``exportFolderNote``."""
        recent = tuple(r.path for r in recent_batches(self._prefs))
        self._export_note_check.request(QUrl(folder_url).toLocalFile(), recent)

    @Slot()
    def reopenLast(self) -> None:  # noqa: N802
        """Open the batch last opened for writing again; with none remembered, do nothing."""
        self._drop_scan_intent()
        record = last_writable_record(self._prefs)
        if record is None:
            return
        self._pending.clear()
        self._controller.reopen_batch(*record)

    @Slot(bool, str, str, str)
    def checkAutomaticExport(
        self, enabled: bool, parent_url: str, name: str, export_url: str
    ) -> None:  # noqa: N802
        """Debounce filesystem checks and invalidate any result for previous inputs."""
        destination = QUrl(export_url)
        parent = QUrl(parent_url)
        problem = ""
        if not enabled:
            problem = "Automatic export is off."
        elif not export_url.strip():
            problem = "Choose an export folder for automatic export."
        elif not destination.isLocalFile():
            problem = "Choose a local export folder for automatic export."
        elif not parent.isLocalFile() or not name.strip():
            problem = "Choose a batch folder and enter a batch name."
        self._destination.request(
            parent.toLocalFile(), name, destination.toLocalFile(), problem=problem
        )

    @Slot(str, str, str, str, int)
    @Slot(str, str, str, str, int, int)
    @Slot(str, str, str, str, int, int, bool)
    @Slot(str, str, str, str, int, int, bool, "QVariantList")
    @Slot(str, str, str, str, int, int, bool, "QVariantList", "QVariantList")
    @Slot(str, str, str, str, int, int, bool, "QVariantList", "QVariantList", str)
    @Slot(str, str, str, str, int, int, bool, "QVariantList", "QVariantList", str, str)
    @Slot(str, str, str, str, int, int, bool, "QVariantList", "QVariantList", str, str, str)
    @Slot(str, str, str, str, int, int, bool, "QVariantList", "QVariantList", str, str, str, str)
    @Slot(
        str, str, str, str, int, int, bool, "QVariantList", "QVariantList", str, str, str, str, int
    )
    @Slot(
        str,
        str,
        str,
        str,
        int,
        int,
        bool,
        "QVariantList",
        "QVariantList",
        str,
        str,
        str,
        str,
        int,
        str,
    )
    @Slot(
        str,
        str,
        str,
        str,
        int,
        int,
        bool,
        "QVariantList",
        "QVariantList",
        str,
        str,
        str,
        str,
        int,
        str,
        int,
    )
    @Slot(
        str,
        str,
        str,
        str,
        int,
        int,
        bool,
        "QVariantList",
        "QVariantList",
        str,
        str,
        str,
        str,
        int,
        str,
        int,
        bool,
    )
    @Slot(
        str,
        str,
        str,
        str,
        int,
        int,
        bool,
        "QVariantList",
        "QVariantList",
        str,
        str,
        str,
        str,
        int,
        str,
        int,
        bool,
        bool,
    )
    @Slot(
        str,
        str,
        str,
        str,
        int,
        int,
        bool,
        "QVariantList",
        "QVariantList",
        str,
        str,
        str,
        str,
        int,
        str,
        int,
        bool,
        bool,
        str,
    )
    @Slot(
        str,
        str,
        str,
        str,
        int,
        int,
        bool,
        "QVariantList",
        "QVariantList",
        str,
        str,
        str,
        str,
        int,
        str,
        int,
        bool,
        bool,
        str,
        str,
    )
    def newBatch(  # noqa: N802
        self,
        parent_url: str,
        name: str,
        album: str,
        date: str,
        dpi: int,
        rotation: int = 0,
        mirror: bool = False,
        slot_rotations: list[int] | None = None,
        slot_mirrors: list[bool] | None = None,
        export_dir: str = "",
        export_format: str = "jpeg",
        jpeg_size: str = "full",
        collection: str = "",
        box: int = 1,
        section: str = "a",
        section_size: int = 140,
        auto_export: bool = False,
        keep_raw: bool = False,
        description: str = "",
        folder_name: str = "",
    ) -> None:
        """Slot lists are per holder slot, slot 1 first. ``folder_name`` (the quick path) overrides
        ``name``'s and marks the batch as one Finish collection cleans."""
        if self._create_running():
            return
        folder = batch_subfolder(Path(QUrl(parent_url).toLocalFile()), folder_name or name)
        ticket = self._controller.new_batch(
            folder,
            name.strip() or folder.name,
            album,
            date or None,
            dpi,
            rotation,
            mirror,
            _form_slots(slot_rotations, slot_mirrors),
            export_dir=QUrl(export_dir).toLocalFile() or export_dir,
            export_format=export_format,  # type: ignore[arg-type]
            jpeg_size=jpeg_size,  # type: ignore[arg-type]
            auto_export=auto_export,
            keep_raw=keep_raw,
            **{"collection": collection, "box": box, "section": section},
            section_size=section_size,
            description=description,
            base=self._switch_base(),
            **self._quick_target(folder_name),
        )
        self._create_started(ticket)

    def _quick_target(self, folder_name: str) -> dict[str, Any]:
        """The quick path's base directory, checked again at create; its batch is cleaned by
        Finish collection."""
        quick = bool(folder_name)
        return {"library": self._remembered()[0] if quick else None, "work_area": quick}

    @Slot(str, result="QVariantMap")
    def guessBatch(self, text: str) -> dict[str, Any]:  # noqa: N802
        """A pure proposal for the start page from what the owner typed: no state changes.

        ``date`` is the default pick ("1974", "1974-07" or ""), ``alternatives`` the other
        picks in order, ``notes`` plain sentences saying what was guessed or refused."""
        guess = guess_batch(text, this_year=datetime.date.today().year)
        return {
            "description": guess.description,
            "date": guess.date.text() if guess.date else "",
            "alternatives": [a.text() for a in guess.alternatives],
            "notes": list(guess.notes),
        }

    @Slot(str, str, result=str)
    def guessBatchName(self, text: str, folder_name: str) -> str:  # noqa: N802
        """A proposed Name: the first phrase of the notes, else the folder's name; a pure guess."""
        return guess_batch_name(text, folder_name)

    @Slot(str, result=str)
    def validateDate(self, text: str) -> str:  # noqa: N802
        """The reason a start-page date ("1978" or "1978-07", blank allowed) is refused, or ""."""
        if not text.strip():
            return ""
        try:
            EstimatedDate.parse(text.strip())
        except ValueError as exc:
            return str(exc)
        return ""
