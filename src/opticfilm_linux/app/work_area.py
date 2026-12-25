"""The app's own work area for working scans (raw sweeps, previews, batch.json).

Chosen by the app, never asked for on the form: ``$XDG_DATA_HOME/opticfilm-linux/work`` (by
default ``~/.local/share/...``), which is persistent user data. It must never be a place that is
cleared at restart, kept in memory or emptied by cache cleaners; ``unsafe_reason`` says why a
place is refused. Pure except ``batch_folder``, ``folder_size`` and ``place_problem``.
"""

import os
from collections.abc import Mapping
from pathlib import Path

from opticfilm_linux.app import places

APP_FOLDER = "opticfilm-linux"
WORK_FOLDER = "work"
# Emptied by the system's own cleaners whatever their file system; memory file systems (/run,
# /dev/shm, the runtime folder) are refused by ``places``, which lets a drive under /run/media be
CLEANED_BY_THE_SYSTEM = ("/tmp", "/var/tmp")


def work_root(env: Mapping[str, str], home: Path) -> Path:
    data = env.get("XDG_DATA_HOME", "")
    base = Path(data) if data and os.path.isabs(data) else home / ".local" / "share"
    return base / APP_FOLDER / WORK_FOLDER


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


def app_work_root() -> Path:
    return work_root(os.environ, Path.home())


def batch_folder(root: Path, folder: str) -> Path:
    """A folder of its own for a new batch: ``folder``, else ``folder-2``, ``folder-3``..."""
    candidate, number = root / folder, 2
    while os.path.lexists(candidate):
        candidate, number = root / f"{folder}-{number}", number + 1
    return candidate


def folder_size(path: Path) -> int:
    """Bytes in the files under ``path``; links are counted as links and never followed."""
    total = 0
    for top, _folders, files in os.walk(path, followlinks=False):  # linked folders: not entered
        for name in files:
            full = os.path.join(top, name)
            try:
                if not os.path.islink(full):
                    total += os.lstat(full).st_size
            except OSError:
                continue  # removed meanwhile
    return total


def size_text(size: int) -> str:
    if size <= 0:
        return "empty"
    for unit, scale in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}"
    return f"{size} bytes"
