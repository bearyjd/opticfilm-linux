"""What the new-batch form asks the filesystem: where to put the batch, is the name free, and
does the export folder already hold another batch.

Both are plain functions that read the disk, so the window runs them on a worker through a
``DestinationCheck``, which drops the answer to an earlier question. No Qt is needed here.
"""

from pathlib import Path

from opticfilm_linux.app.prefs import batch_subfolder
from opticfilm_linux.batch.manifest import ManifestFormatError, from_json
from opticfilm_linux.batch.store import MANIFEST_FILE

PICTURES = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff"})
LOOK_DEPTH = 4  # <export>/<collection>/<box>/<section>/picture
LOOK_ENTRIES = 5000  # a large unrelated folder is not searched to the end


def prefill_parent(last: Path | None) -> str:
    """The file URL of the last batch's parent folder, offered only while that batch is there.

    An unplugged drive can leave its empty mount point behind, so the folder alone is not
    enough. "" when there is nothing to offer, also when the disk cannot be read."""
    if last is None:
        return ""
    try:
        return last.parent.as_uri() if (last / MANIFEST_FILE).is_file() else ""
    except (OSError, ValueError):  # ValueError: a relative path has no file URL
        return ""


def name_taken(parent: str, name: str) -> str:
    """The sentence saying a batch of this name is already in ``parent``, else "".

    A disk that cannot be read gives "" too: creating the batch checks again and explains."""
    if not parent or not name.strip():
        return ""
    folder = batch_subfolder(Path(parent), name)
    try:
        taken = (folder / MANIFEST_FILE).exists()
    except OSError:
        return ""
    if not taken:
        return ""
    return f"A batch named “{folder.name}” already exists in this folder. Change the name."


def _same_folder(first: str, second: Path) -> bool:
    return bool(first) and Path(first).resolve() == second


def _batches_exporting_to(folder: Path, recent: tuple[Path, ...]) -> list[str]:
    """How each recent batch that exports into ``folder`` is named: “name” (collection “c”)."""
    named = []
    for batch in recent:
        try:
            manifest = from_json((batch / MANIFEST_FILE).read_text(encoding="utf-8"))
        except (OSError, ManifestFormatError, UnicodeDecodeError):
            continue
        if _same_folder(manifest.defaults.export_dir, folder):
            collection = f" (collection “{manifest.collection}”)" if manifest.collection else ""
            named.append(f"“{manifest.name}”{collection}")
    return named


def _holds_pictures(folder: Path) -> bool:
    """True when a picture lies within ``LOOK_DEPTH`` folders below ``folder``."""
    looked, level = 0, [folder]
    for _ in range(LOOK_DEPTH):
        below = []
        for directory in level:
            for entry in directory.iterdir():
                looked += 1
                if looked > LOOK_ENTRIES:
                    return False
                if entry.is_dir() and not entry.is_symlink():
                    below.append(entry)
                elif entry.suffix.lower() in PICTURES:
                    return True
        level = below
    return False


def export_folder_note(folder: str, recent: tuple[Path, ...]) -> str:
    """The sentence saying ``folder`` already holds another batch's pictures, else "".

    Said on the form before Create, so a new batch is not filed into another collection's
    folders unnoticed. Batches are found among the recent ones; pictures from elsewhere are
    found by looking. A folder or batch that cannot be read gives "" (nothing to say)."""
    if not folder.strip():
        return ""
    try:
        target = Path(folder).resolve()
        if not target.is_dir():
            return ""
        named = _batches_exporting_to(target, recent)
        if named:
            return (
                f"This export folder already holds {'batch' if len(named) == 1 else 'batches'} "
                f"{', '.join(named)}. "
                "The new batch's pictures would be filed beside them."
            )
        if _holds_pictures(target):
            return "This export folder already holds pictures from another batch or collection."
    except OSError:
        return ""
    return ""
