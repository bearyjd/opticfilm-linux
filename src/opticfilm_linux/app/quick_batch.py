"""Where a batch made from a base directory and one description goes. Qt-free.

The owner picks a base directory once (their library of collection folders) and types what
they know about the collection; the folder name comes from that (``batch/folder_name.py``).

- Exported JPEGs go straight into ``<base>/<folder>/``, as in the owner's existing library.
  With box and section folders switched on (More options) the old layout is kept instead:
  ``<base>/<folder>/box-N/<section>/``.
- The working scans (raw sweeps and batch.json, large) go to a separate remembered place,
  ``<work>/<folder>/``, never inside the library. Whether they should go inside the collection
  folder instead is the owner's call: ``WORK_INSIDE_COLLECTION`` is the one switch.

``plan_batch`` never touches the disk (it runs as the owner types). ``collection_folder_note``
reads it and runs on a worker; ``place_problem``, the part of it that must block, runs again
when the batch is created. Every note blocks Create except the ones about an existing folder,
which the owner confirms (``blocks``).
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from opticfilm_linux.app import places
from opticfilm_linux.app.prefs import Prefs
from opticfilm_linux.batch import folder_name

WORK_INSIDE_COLLECTION = False  # owner question: working scans inside the collection folder?
INSIDE_FOLDER = "working-scans"  # their subfolder when they are
WORK_SUFFIX = "-working-scans"  # the default place: beside the base directory
MAX_FOLDER = folder_name.MAX_FOLDER
MAX_FOLDER_BYTES = folder_name.MAX_BYTES  # a collection's limit too; file systems stop at 255
TOO_MANY_BYTES = "This folder name is too long; shorten it."
EXISTS = "This folder already exists"  # the notes that ask for a confirmation, not a change
FILE_IN_THE_WAY = "A file with this name already exists in the base directory. Choose another name."
MAX_LOOKED_AT = 5000  # entries read to count what an existing folder holds
PICTURES = (".jpg", ".jpeg", ".tif", ".tiff", ".png")
CHANGE_WORK = "Choose another place under More options (Working scans in)."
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
    folder: str = ""  # the folder name as used everywhere: NFC, surrounding spaces trimmed


def normal_folder(folder: str) -> str:
    """The one spelling of a typed folder name that every check and folder uses."""
    return unicodedata.normalize("NFC", folder).strip()


def blocks(note: str) -> bool:
    """Whether a folder note must stop Create; the existing-folder notes only ask."""
    return bool(note) and not note.startswith(EXISTS)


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
    folder = normal_folder(folder)  # one spelling for the check, the preview and the folders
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
            collection_dir / INSIDE_FOLDER, export_dir, folder if box_folders else "", "", folder
        )
    work = work or default_work_folder(base)
    if _within(work, base) or _within(base, work):
        return BatchPlan(None, None, "", INSIDE_LIBRARY, folder)
    return BatchPlan(work / folder, export_dir, folder if box_folders else "", "", folder)


def _real(path: Path) -> Path:
    """``path`` with every link followed, also when its last parts do not exist yet."""
    path, missing = Path(os.path.abspath(path)), []
    while not path.exists() and path.parent != path:
        missing.append(path.name)
        path = path.parent
    return Path(os.path.realpath(path)).joinpath(*reversed(missing))


def _nearest_existing(path: Path) -> Path:
    while not path.exists() and path.parent != path:
        path = path.parent
    return path


def _work_problem(base: Path, work: Path) -> str:
    real_work, real_base = _real(work), _real(base)
    if _within(real_work, real_base) or _within(real_base, real_work):
        return INSIDE_LIBRARY
    try:
        lost = places.lost_at_restart(real_work)  # by file system: /run/media/<user>/ is a drive
    except OSError as exc:  # never a silent yes: Create stays off and the note says why
        return (
            f"Whether working scans at {work} survive a restart could not be checked: the list "
            f"of drives cannot be read ({exc.strerror or exc}). {CHANGE_WORK}"
        )
    if lost:
        return f"Working scans at {work} would be lost: {lost}. {CHANGE_WORK}"
    if not os.access(_nearest_existing(real_work), os.W_OK | os.X_OK):
        return f"Working scans cannot be written to {work}. {CHANGE_WORK}"
    return ""


def _twin(base: Path, folder: str) -> str:
    """A folder already in ``base`` whose name is ``folder`` spelled with other code points."""
    for entry in os.scandir(base):
        if entry.name != folder and unicodedata.normalize("NFC", entry.name) == folder:
            return entry.name
    return ""


def place_problem(base: Path | None, work: Path | None, folder: str) -> str:
    """Why the base, the collection folder or the working-scans place cannot be used now, in
    plain words, or "". Reads the disk: run it on a worker, and again when creating."""
    folder = normal_folder(folder)
    if base is None or folder_problem(folder):
        return ""
    try:
        if not base.is_dir():
            return f"The base directory {base} is not there. If it is on a drive, plug it in."
        path = base / folder
        if path.is_symlink():
            return f"{path} is a link to another place. Choose another name."
        if path.is_file():
            return FILE_IN_THE_WAY
        twin = "" if path.exists() else _twin(base, folder)
        if twin:
            return (
                f"A folder named “{twin}”, spelled with different characters, is already in the "
                "base directory. Rename it or choose another name."
            )
        return _work_problem(base, work or default_work_folder(base))
    except OSError as exc:
        return f"The base directory {base} cannot be read ({exc.strerror or exc})."


def _count(path: Path) -> tuple[int, int, bool]:
    """Files directly in ``path``, pictures anywhere below it, and whether counting stopped."""
    files = pictures = looked = 0
    pending = [path]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                looked += 1
                if looked > MAX_LOOKED_AT:
                    return files, pictures, True
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    files += Path(entry.path).parent == path
                    pictures += entry.name.lower().endswith(PICTURES)
    return files, pictures, False


def collection_folder_note(base: Path | None, folder: str, work: Path | None = None) -> str:
    """What is at ``<base>/<folder>``, or why it cannot be used: reads the disk, so run it on a
    worker. "" for nothing there or an unusable name (the form says why)."""
    problem = place_problem(base, work, folder)
    if problem or base is None or folder_problem(normal_folder(folder)):
        return problem
    path = base / normal_folder(folder)
    try:
        if not path.is_dir():
            return ""
        files, pictures, stopped = _count(path)
    except OSError:
        return f"{path} exists but cannot be read. Check its permissions or choose another name."
    if stopped:
        return f"{EXISTS} and holds more than {MAX_LOOKED_AT} files and folders. {_ADDED}"
    if files == 0 and pictures == 0:
        empty = not any(path.iterdir())
        return f"{EXISTS} and is empty." if empty else f"{EXISTS} and holds folders. {_ADDED}"
    if files == 0:
        return f"{EXISTS} and holds {pictures} pictures in its folders. {_ADDED}"
    noun = "file" if files == 1 else "files"
    return f"{EXISTS} and holds {files} {noun}. {_ADDED}"


_ADDED = "New exports are added beside them; nothing is overwritten."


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
