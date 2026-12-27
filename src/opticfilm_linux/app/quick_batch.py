"""Where a batch made from a base directory and one description goes. Qt-free.

The owner picks a base directory once (their library of collection folders) and types what
they know about the collection; the folder name comes from that (``batch/folder_name.py``).

- Exported JPEGs go straight into ``<base>/<folder>/``, as in the owner's existing library.
  With box and section folders switched on (More options) the old layout is kept instead:
  ``<base>/<folder>/box-N/<section>/``.
- The working data (raw sweeps, previews, batch.json; large) goes in one subfolder of the
  collection folder, ``<base>/<folder>/working-scans/``. The owner settled it on 2026-12-25: one
  folder choice, the JPEGs in it, the rest only while scanning ("do it all in a sub-folder and
  then clean it up"). The checks of the place (lost at restart, writable) apply to it.

``plan_batch`` never touches the disk (it runs as the owner types). ``collection_folder_note``
reads it and runs on a worker; ``place_problem``, the part of it that must block, runs again
when the batch is created. Every note blocks Create except the ones about an existing folder,
which the owner confirms (``blocks``).
"""

from __future__ import annotations

import logging
import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from opticfilm_linux.app import places
from opticfilm_linux.app.prefs import Prefs
from opticfilm_linux.batch import folder_name
from opticfilm_linux.batch.store import MANIFEST_FILE

log = logging.getLogger(__name__)

WORK_SUBFOLDER = "working-scans"  # the one subfolder of the collection folder for working data
MAX_FOLDER = folder_name.MAX_FOLDER
MAX_FOLDER_BYTES = folder_name.MAX_BYTES  # a collection's limit too; file systems stop at 255
TOO_MANY_BYTES = "This folder name is too long; shorten it."
EXISTS = "This folder already exists"  # the notes that ask for a confirmation, not a change
FILE_IN_THE_WAY = "A file with this name already exists in the base directory. Choose another name."
MAX_LOOKED_AT = 5000  # entries read to count what an existing folder holds
PICTURES = (".jpg", ".jpeg", ".tif", ".tiff", ".png")
CHANGE_BASE = "Choose another base directory."
BOX_FOLDER_TOO_LONG = "With box and section folders the folder name can be at most 64 characters."

# Files telling photo managers to skip the working-scans subfolder, so its previews are never
# taken for the owner's pictures: GNOME LocalSearch (Tracker) and Nextcloud Memories honour
# .nomedia, PhotoPrism .ppignore. digiKam and Immich honour no marker (see the PR).
SKIP_MARKERS = ((".nomedia", ""), (".ppignore", "*\n"))

# "quick/work_folder", remembered by earlier versions of this form, is read by nothing now
LIBRARY_FOLDER_KEY = "quick/library_folder"
BOX_FOLDERS_KEY = "quick/box_folders"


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


def plan_batch(base: Path | None, folder: str, *, box_folders: bool) -> BatchPlan:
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
    batch_dir = collection_dir / WORK_SUBFOLDER
    return BatchPlan(batch_dir, export_dir, folder if box_folders else "", "", folder)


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


def _work_problem(collection: Path) -> str:
    """Why the collection folder cannot hold the JPEGs and the working scans, or ""."""
    work = collection / WORK_SUBFOLDER
    if work.is_symlink() or (work.exists() and not work.is_dir()):
        return f"{work} is in the way: the app keeps its {WORK_SUBFOLDER} folder there. {_MOVE}"
    if work.is_dir() and any(work.iterdir()):
        if not (work / MANIFEST_FILE).exists():
            return f"{work} already contains files. Choose another folder."
        return (
            f"This folder already holds a batch that is not finished ({work}). Open that batch "
            "to scan more into it, or choose another name."
        )
    real = _real(collection)
    try:
        lost = places.lost_at_restart(real)  # by file system: /run/media/<user>/ is a drive
    except OSError as exc:  # never a silent yes: Create stays off and the note says why
        return (
            f"Whether {collection} survives a restart could not be checked: the list of drives "
            f"cannot be read ({exc.strerror or exc}). {CHANGE_BASE}"
        )
    if lost:
        return (
            f"The pictures and working scans in {collection} would be lost: {lost}. {CHANGE_BASE}"
        )
    if not os.access(_nearest_existing(real), os.W_OK | os.X_OK):
        return f"Pictures cannot be written to {collection}. Check its permissions. {CHANGE_BASE}"
    return ""


_MOVE = "Move it away or choose another name."


def _twin(base: Path, folder: str) -> str:
    """A folder already in ``base`` whose name is ``folder`` spelled with other code points."""
    for entry in os.scandir(base):
        if entry.name != folder and unicodedata.normalize("NFC", entry.name) == folder:
            return entry.name
    return ""


def place_problem(base: Path | None, folder: str) -> str:
    """Why the base, the collection folder or its working-scans subfolder cannot be used now, in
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
        return _work_problem(path)
    except OSError as exc:
        return f"The base directory {base} cannot be read ({exc.strerror or exc})."


def _owners(path: Path, entry: os.DirEntry) -> bool:
    """Whether an entry is the owner's: the collection folder's working scans are the app's."""
    return not (entry.name == WORK_SUBFOLDER and Path(entry.path).parent == path)


def _count(path: Path) -> tuple[int, int, bool]:
    """Files directly in ``path``, pictures anywhere below it, and whether counting stopped.
    The working-scans subfolder is skipped: its previews are not the owner's pictures."""
    files = pictures = looked = 0
    pending = [path]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                looked += 1
                if looked > MAX_LOOKED_AT:
                    return files, pictures, True
                if not _owners(path, entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    files += Path(entry.path).parent == path
                    pictures += entry.name.lower().endswith(PICTURES)
    return files, pictures, False


def collection_folder_note(base: Path | None, folder: str) -> str:
    """What is at ``<base>/<folder>``, or why it cannot be used: reads the disk, so run it on a
    worker. "" for nothing there or an unusable name (the form says why)."""
    problem = place_problem(base, folder)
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
        with os.scandir(path) as entries:
            empty = not any(_owners(path, entry) for entry in entries)
        return f"{EXISTS} and is empty." if empty else f"{EXISTS} and holds folders. {_ADDED}"
    if files == 0:
        return f"{EXISTS} and holds {pictures} pictures in its folders. {_ADDED}"
    noun = "file" if files == 1 else "files"
    return f"{EXISTS} and holds {files} {noun}. {_ADDED}"


_ADDED = "New exports are added beside them; nothing is overwritten."


def _path(text: str | None) -> Path | None:
    return Path(text) if text else None


def remembered_places(prefs: Prefs) -> tuple[Path | None, bool]:
    """The base directory and the box-folder choice last used."""
    return _path(prefs.get(LIBRARY_FOLDER_KEY)), (prefs.get(BOX_FOLDERS_KEY) or "") == "1"


def remember_places(prefs: Prefs, base: Path, *, box_folders: bool) -> None:
    prefs.set(LIBRARY_FOLDER_KEY, str(base))
    prefs.set(BOX_FOLDERS_KEY, "1" if box_folders else "0")


def mark_working_folder(work: Path) -> None:
    """Write the photo managers' skip markers into a new batch's working-scans subfolder; one
    that cannot be written is logged, never a reason to fail the create."""
    for name, text in SKIP_MARKERS:
        try:
            with (work / name).open("x") as marker:
                marker.write(text)
        except OSError as exc:
            log.warning("could not write %s in %s: %s", name, work, exc)
