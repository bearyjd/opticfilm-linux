"""Whether a place may hold working scans (raw sweeps, previews, batch.json).

The quick path keeps them in the collection folder's ``working-scans`` subfolder (owner,
2026-12-25), removed when the owner finishes the collection. Batches made earlier in the app's
old work area (``~/.local/share/opticfilm-linux/work``) are still opened and finished from where
they are. A place must never be cleared at restart, kept in memory or emptied by cache cleaners;
``unsafe_reason`` says why a place is refused. Pure except ``place_problem``.
"""

import os
from collections.abc import Mapping
from pathlib import Path

from opticfilm_linux.app import places

# Emptied by the system's own cleaners whatever their file system; memory file systems (/run,
# /dev/shm, the runtime folder) are refused by ``places``, which lets a drive under /run/media be
CLEANED_BY_THE_SYSTEM = ("/tmp", "/var/tmp")


def _within(path: Path, folder: Path) -> bool:
    return path == folder or path.is_relative_to(folder)


def _resolved(path: Path) -> Path:
    """``path`` with every link followed, also when its last parts do not exist yet: a link to
    a RAM-backed folder must be judged by where it leads."""
    path = Path(os.path.abspath(path))
    missing: list[str] = []
    while not path.exists() and path.parent != path:
        missing.append(path.name)
        path = path.parent
    return Path(os.path.realpath(path)).joinpath(*reversed(missing))


def unsafe_reason(path: Path, env: Mapping[str, str], home: Path, mounts_text: str) -> str:
    """Why working scans must not be kept at ``path``, in plain words; "" when it is fine."""
    path = _resolved(path)
    for folder in CLEANED_BY_THE_SYSTEM:
        if _within(path, _resolved(Path(folder))):
            return f"{path} is under {folder}, which the system empties."
    cache = env.get("XDG_CACHE_HOME", "")
    for folder in (Path(cache) if cache else None, home / ".cache"):
        if folder is not None and _within(path, _resolved(folder)):
            return f"{path} is in a cache folder, which cleaners may empty."
    lost = places.lost_at_restart(path, mounts_text)
    return f"{path}: {lost}." if lost else ""


def place_problem(path: Path) -> str:
    """``unsafe_reason`` for this machine: reads the mount table, so call it on a worker. A
    table that cannot be read is a reason too: never a silent yes."""
    try:
        mounts_text = places.mounts()
    except OSError as exc:
        return (
            f"{path}: whether files there survive a restart could not be checked, because the "
            f"list of drives cannot be read ({exc.strerror or exc})."
        )
    return unsafe_reason(path, os.environ, Path.home(), mounts_text)
