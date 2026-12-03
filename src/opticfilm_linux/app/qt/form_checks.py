"""What the new-batch form asks the filesystem: where to put the batch, and is the name free.

Both are plain functions that read the disk, so the window runs them on a worker through a
``DestinationCheck``, which drops the answer to an earlier question. No Qt is needed here.
"""

from pathlib import Path

from opticfilm_linux.app.prefs import batch_subfolder
from opticfilm_linux.batch.store import MANIFEST_FILE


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
