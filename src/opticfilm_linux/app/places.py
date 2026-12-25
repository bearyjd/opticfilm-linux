"""Whether a folder keeps its files across a restart, judged by its file system (Qt-free).

The path alone cannot tell: ``/run/media/<user>/<drive>`` is a real drive, while a sandbox's home
outside its granted folders, or a container's own layer, is memory or a throw-away overlay
whatever it is called. So the file system of the nearest existing folder decides, links followed.
"""

from __future__ import annotations

import os
from pathlib import Path

# File systems whose files are gone after a restart (or with the container or sandbox)
LOST_AT_RESTART = ("tmpfs", "ramfs", "overlay")
MOUNTS = Path("/proc/self/mounts")


def mounts() -> str:
    """This process's mount table. Read as bytes and decoded like file names, so a mount point
    in another encoding stays one entry; OSError when it cannot be read (the caller says so)."""
    return os.fsdecode(MOUNTS.read_bytes())


def _unescape(field: str) -> str:
    """Mount points write a space as \\040 (and tab, newline, backslash likewise)."""
    for code, char in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
        field = field.replace(code, char)
    return field


def _nearest_existing(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    while not path.exists() and path.parent != path:
        path = path.parent
    return Path(os.path.realpath(path))


def filesystem(path: Path | str, mounts_text: str) -> tuple[Path, str] | None:
    """The mount point and file system type that hold ``path`` (or the nearest existing folder
    above it); None when the table names none."""
    where = _nearest_existing(Path(path))
    best: tuple[Path, str] | None = None
    for line in mounts_text.split("\n"):  # only these two separate: a drive's name may hold
        fields = [field for field in line.split(" ") if field]  # U+00A0, U+2028 or a form feed
        if len(fields) < 3:
            continue
        point = Path(_unescape(fields[1]))
        if (where == point or where.is_relative_to(point)) and (
            best is None or len(point.parts) >= len(best[0].parts)
        ):
            best = (point, fields[2])
    return best


def lost_at_restart(path: Path | str, mounts_text: str | None = None) -> str:
    """Why files at ``path`` would not survive a restart, in plain words; "" when they would, or
    when the table names no mount for it. OSError when the table cannot be read."""
    found = filesystem(path, mounts() if mounts_text is None else mounts_text)
    if found is None or found[1] not in LOST_AT_RESTART:
        return ""
    point, kind = found
    return f"it is on {point} ({kind}), which is lost at restart"
