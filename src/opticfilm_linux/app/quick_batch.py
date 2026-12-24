"""Where a batch made from a base directory and one description goes. Qt-free.

The owner picks a base directory once (their library of collection folders) and types what
they know about the collection; the folder name comes from that (``batch/folder_name.py``).

- Exported JPEGs go straight into ``<base>/<folder>/``, as in the owner's existing library.
  With box and section folders switched on (More options) the old layout is kept instead:
  ``<base>/<folder>/box-N/<section>/``.
- The working scans (raw sweeps and batch.json, large) go to a separate remembered place,
  ``<work>/<folder>/``, never inside the library. Whether they should go inside the collection
  folder instead is the owner's call: ``WORK_INSIDE_COLLECTION`` is the one switch.

``plan_batch`` never touches the disk (it runs as the owner types); ``collection_folder_note``
reads it and runs on a worker.
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from opticfilm_linux.app.prefs import Prefs

WORK_INSIDE_COLLECTION = False  # owner question: working scans inside the collection folder?
INSIDE_FOLDER = "working-scans"  # their subfolder when they are
WORK_SUFFIX = "-working-scans"  # the default place: beside the base directory
MAX_FOLDER = 120
MAX_FOLDER_BYTES = 200  # a collection's limit too; file systems stop at 255
TOO_MANY_BYTES = "This folder name is too long; shorten it."
BOX_FOLDER_TOO_LONG = "With box and section folders the folder name can be at most 64 characters."

LIBRARY_FOLDER_KEY = "quick/library_folder"
WORK_FOLDER_KEY = "quick/work_folder"
BOX_FOLDERS_KEY = "quick/box_folders"

INSIDE_LIBRARY = (
    "Working scans cannot go inside the base directory. Choose another place for them under "
    "More options."
)


@dataclass(frozen=True)
class BatchPlan:
    batch_dir: Path | None  # the new batch's own folder (working scans, batch.json)
    export_dir: Path | None  # the batch's export folder
    collection: str  # "" for the flat layout; the folder name with box and section folders
    problem: str  # why it cannot be created as it stands, or ""


def folder_problem(folder: str) -> str:
    if not folder.strip():
        return "Type a description or a folder name."
    if "/" in folder or "\\" in folder:
        return "A folder name cannot contain / or \\."
    if folder.lstrip().startswith("."):
        return "A folder name cannot start with a dot."
    if len(folder) > MAX_FOLDER:
        return f"A folder name can be at most {MAX_FOLDER} characters."
    if len(folder.encode("utf-8")) > MAX_FOLDER_BYTES:
        return TOO_MANY_BYTES
    if any(unicodedata.category(ch) in ("Cc", "Cs") for ch in folder):
        return "A folder name cannot contain control characters."
    return ""


def default_work_folder(base: Path) -> Path:
    return base.parent / f"{base.name}{WORK_SUFFIX}"


def _within(inner: Path, outer: Path) -> bool:
    inner, outer = Path(os.path.abspath(inner)), Path(os.path.abspath(outer))
    return inner == outer or inner.is_relative_to(outer)


def plan_batch(
    base: Path | None, work: Path | None, folder: str, *, box_folders: bool
) -> BatchPlan:
    """The folders a create would use; pure, never reads the disk."""
    folder = unicodedata.normalize("NFC", folder)  # one spelling for the check and the folders
    problem = folder_problem(folder)
    if base is None:
        return BatchPlan(None, None, "", "Choose the base directory first.")
    if problem:
        return BatchPlan(None, None, "", problem)
    if box_folders and (len(folder) > 64 or len(folder.encode("utf-8")) > 200):
        return BatchPlan(None, None, "", BOX_FOLDER_TOO_LONG)  # a collection's own limit
    collection_dir = base / folder
    export_dir = base if box_folders else collection_dir
    if WORK_INSIDE_COLLECTION:
        return BatchPlan(
            collection_dir / INSIDE_FOLDER, export_dir, folder if box_folders else "", ""
        )
    work = work or default_work_folder(base)
    if _within(work, base) or _within(base, work):
        return BatchPlan(None, None, "", INSIDE_LIBRARY)
    return BatchPlan(work / folder, export_dir, folder if box_folders else "", "")


def collection_folder_note(base: Path | None, folder: str) -> str:
    """What is already at ``<base>/<folder>``: reads the disk, so run it on a worker.

    "" for nothing there, an unusable name, or a disk that cannot be read."""
    folder = unicodedata.normalize("NFC", folder)
    if base is None or folder_problem(folder):
        return ""
    path = base / folder
    try:
        if path.is_file():
            return (
                "A file with this name already exists in the base directory. Choose another name."
            )
        if not path.is_dir():
            return ""
        files = sum(1 for entry in os.scandir(path) if entry.is_file())
    except OSError:
        return ""
    if files == 0:
        return "This folder already exists and is empty."
    noun = "file" if files == 1 else "files"
    return (
        f"This folder already exists and holds {files} {noun}. New exports are added beside "
        "them; nothing is overwritten."
    )


def _path(text: str | None) -> Path | None:
    return Path(text) if text else None


def remembered_places(prefs: Prefs) -> tuple[Path | None, Path | None, bool]:
    """The base directory, the working-scans place and the box-folder choice last used."""
    return (
        _path(prefs.get(LIBRARY_FOLDER_KEY)),
        _path(prefs.get(WORK_FOLDER_KEY)),
        (prefs.get(BOX_FOLDERS_KEY) or "") == "1",
    )


def remember_places(prefs: Prefs, base: Path, work: Path | None, *, box_folders: bool) -> None:
    prefs.set(LIBRARY_FOLDER_KEY, str(base))
    prefs.set(WORK_FOLDER_KEY, str(work) if work is not None else "")
    prefs.set(BOX_FOLDERS_KEY, "1" if box_folders else "0")
