"""Write finished slides to disk with sequence numbers and an embedded sRGB profile."""

import errno
import hashlib
import logging
import os
import re
import secrets
import shutil
import stat
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cache
from math import floor
from pathlib import Path
from typing import BinaryIO, Literal, TypeVar

import numpy as np
import tifffile
from PIL import Image, ImageCms

from opticfilm_linux.provenance import XMP_HEADER, JpegMetadata

log = logging.getLogger(__name__)

Format = Literal["tiff16", "png8", "jpeg"]
JpegSize = Literal["full", "3600"]
EXTENSIONS: dict[str, str] = {"tiff16": "tif", "png8": "png", "jpeg": "jpg"}
# The delivered picture is the one people keep, so it loses as little as a JPEG reasonably can:
# full colour resolution (4:4:4) matters more here than the last points of quality.
JPEG_QUALITY = 97
JPEG_SUBSAMPLING = 0


def jpeg_geometry(width: int, height: int, scan_dpi: int, size: JpegSize) -> tuple[int, int, int]:
    """Size the rendered frame using its sweep resolution, without upscaling."""
    if type(scan_dpi) is not int or scan_dpi <= 0:
        raise ValueError("scan_dpi must be a positive integer")
    if size not in ("full", "3600"):
        raise ValueError(f"unknown JPEG size {size!r}")
    divisor = max(1, scan_dpi / 3600) if size == "3600" else 1
    delivered_dpi = min(scan_dpi, 3600) if size == "3600" else scan_dpi
    return (
        max(1, floor(width / divisor + 0.5)),
        max(1, floor(height / divisor + 0.5)),
        delivered_dpi,
    )


@dataclass(frozen=True)
class OutputSpec:
    directory: Path
    fmt: Format = "tiff16"
    album: str = ""
    date: str | None = None
    scan_dpi: int | None = field(default=None, kw_only=True)
    jpeg_size: JpegSize = field(default="full", kw_only=True)
    metadata: JpegMetadata | None = field(default=None, kw_only=True)
    export_root: Path | None = field(default=None, kw_only=True)
    require_directory_sync: bool = field(default=True, kw_only=True)

    position: int | None = field(default=None, kw_only=True)
    sequence_stride: int = field(default=1, kw_only=True)

    def __post_init__(self) -> None:
        if self.position is not None and (
            type(self.position) is not int or not 1 <= self.position <= 999
        ):
            raise ValueError("position must be between 1 and 999")
        if type(self.sequence_stride) is not int or self.sequence_stride < 1:
            raise ValueError("sequence_stride must be a positive integer")
        for label, value in (("album", self.album), ("date", self.date or "")):
            if "/" in value or "\\" in value or value in (".", ".."):
                raise ValueError(f"{label} must not contain path separators or be '..': {value!r}")


@cache
def _srgb_profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _to_8bit(rgb: np.ndarray) -> np.ndarray:
    return ((rgb.astype(np.uint32) + 128) // 257).astype(np.uint8)


def _prefix(spec: OutputSpec) -> str:
    parts = [part for part in (spec.album, spec.date) if part]
    return "_".join(parts) + "_" if parts else ""


def _next_sequence(directory: int, prefix: str) -> int:
    pattern = re.compile(rf"^{re.escape(prefix)}(\d{{4}})\.(?:tif|png|jpg)$")
    used = [int(m.group(1)) for name in os.listdir(directory) if (m := pattern.match(name))]
    return max(used, default=0) + 1


def _is_under(directory: Path, root: Path) -> bool:
    """Lexical containment on normalised absolute paths; the one boundary test for exports."""
    return Path(os.path.abspath(directory)).is_relative_to(Path(os.path.abspath(root)))


def _component_flags(walked: Path, trusted: Path | None, path_flags: int) -> int:
    """Drop O_NOFOLLOW only for strict ancestors of the trusted export root."""
    if trusted is not None and walked != trusted and _is_under(trusted, walked):
        return path_flags & ~os.O_NOFOLLOW
    return path_flags


def _create_component(descriptor: int, component: str, read_flags: int, require_sync: bool) -> None:
    try:
        os.mkdir(component, dir_fd=descriptor)
    except FileExistsError:
        return
    try:
        sync_fd = os.open(".", read_flags, dir_fd=descriptor)
    except PermissionError:
        if require_sync:
            raise
        return
    try:
        _sync_directory(sync_fd, require_sync)
    finally:
        os.close(sync_fd)


@contextmanager
def _directory_fd(
    directory: Path,
    *,
    create: bool,
    require_sync: bool = True,
    trusted_above: Path | None = None,
):
    """Anchor each component without following symlinks or reading ancestors.

    Symlinks in strict ancestors of ``trusted_above`` (the export root) are the
    user's own system layout, such as /home -> /var/home, and are followed. That
    trust is by design: a root under a directory another user can write is the
    user's own risk. The root itself and everything below it are never followed.
    """
    trusted = Path(os.path.abspath(trusted_above)) if trusted_above is not None else None
    path_flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    read_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(os.path.sep, path_flags)
    try:
        walked = Path(os.path.sep)
        for component in Path(os.path.abspath(directory)).parts[1:]:
            walked = walked / component
            flags = _component_flags(walked, trusted, path_flags)
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise
                _create_component(descriptor, component, read_flags, require_sync)
                child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        readable = os.open(".", read_flags, dir_fd=descriptor)
        try:
            yield readable
        finally:
            os.close(readable)
    finally:
        os.close(descriptor)


def _check_directory_identity(directory: Path, descriptor: int, trusted_above: Path | None) -> None:
    with _directory_fd(directory, create=False, trusted_above=trusted_above) as current:
        expected, actual = os.fstat(descriptor), os.fstat(current)
        if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
            raise ValueError("Export directory changed while writing; retry the export.")


def _same_file(parent: int, name: str, opened: os.stat_result) -> bool:
    try:
        entry = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return (entry.st_dev, entry.st_ino) == (opened.st_dev, opened.st_ino)


def _encode(
    rgb: np.ndarray,
    fmt: str,
    handle: BinaryIO,
    *,
    scan_dpi: int | None = None,
    jpeg_size: JpegSize = "full",
    metadata: JpegMetadata | None = None,
) -> None:
    if fmt == "tiff16":
        tifffile.imwrite(handle, rgb, photometric="rgb", iccprofile=_srgb_profile())
        return
    image = Image.fromarray(_to_8bit(rgb), "RGB")
    if fmt == "png8":
        image.save(handle, format="PNG", icc_profile=_srgb_profile())
    else:
        exif = Image.Exif()
        if metadata and metadata.exif:
            exif.load(metadata.exif)
        if scan_dpi is not None:
            width, height, delivered_dpi = jpeg_geometry(*image.size, scan_dpi, jpeg_size)
            if image.size != (width, height):
                image = image.resize((width, height), Image.Resampling.LANCZOS)
            exif[282] = exif[283] = delivered_dpi
            exif[296] = 2
        target = handle
        if metadata:
            payload = XMP_HEADER + metadata.xmp
            if len(payload) > 65533:
                raise ValueError("XMP APP1 payload exceeds 65533 bytes")
            packet = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
            target = _XmpWriter(handle, packet)
        image.save(
            target,
            format="JPEG",
            quality=JPEG_QUALITY,
            subsampling=JPEG_SUBSAMPLING,
            icc_profile=_srgb_profile(),
            exif=exif,
        )


class _XmpWriter:
    """Insert APP1 at JPEG SOI while Pillow streams to the exclusively opened file."""

    def __init__(self, handle: BinaryIO, packet: bytes):
        self.handle = handle
        self.packet = packet
        self.started = False

    def write(self, data: bytes) -> int:
        if not self.started:
            if not data.startswith(b"\xff\xd8"):
                raise ValueError("JPEG encoder did not write SOI")
            self.handle.write(data[:2])
            self.handle.write(self.packet)
            self.handle.write(data[2:])
            self.started = True
        else:
            self.handle.write(data)
        return len(data)

    def flush(self) -> None:
        self.handle.flush()


def _sync_directory(descriptor: int, required: bool = True) -> None:
    try:
        os.fsync(descriptor)
    except OSError as exc:
        if exc.errno in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
            if not required:
                return
            raise OSError(
                exc.errno,
                "Directory sync is unsupported at this export location; cannot guarantee a "
                "durable export. Choose another export folder on a filesystem that supports "
                "directory sync, then retry. Keep the raw scans until verification succeeds.",
            ) from exc
        raise


def _sync_directories(
    directory: Path,
    root: Path | None = None,
    *,
    required: bool = True,
    trusted_above: Path | None = None,
) -> None:
    """Persist destination entries through the export root, including failed attempts."""
    root = Path(os.path.abspath(root or directory))
    parent = Path(os.path.abspath(directory))
    if not _is_under(parent, root):
        raise ValueError("Export directory must be inside the export root")
    while True:
        with _directory_fd(parent, create=False, trusted_above=trusted_above) as descriptor:
            _sync_directory(descriptor, required)
        if parent == root:
            if root != root.parent:
                try:
                    with _directory_fd(
                        root.parent, create=False, trusted_above=trusted_above
                    ) as descriptor:
                        _sync_directory(descriptor, required)
                except PermissionError:
                    if required:
                        raise
            return
        parent = parent.parent


def _written_digest(handle: BinaryIO) -> str:
    handle.flush()
    handle.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    os.fsync(handle.fileno())
    return digest.hexdigest()


def _write_claimed_slide(
    rgb: np.ndarray,
    spec: OutputSpec,
    parent: int,
    path: Path,
    descriptor: int,
    on_written: Callable[[Path, str], None] | None,
) -> None:
    opened = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, "w+b") as handle:
            # tifffile reads a stream's name for its label; it never reopens it.
            handle.raw.name = str(path)
            _encode(
                rgb,
                spec.fmt,
                handle,
                scan_dpi=spec.scan_dpi,
                jpeg_size=spec.jpeg_size,
                metadata=spec.metadata,
            )
            digest = _written_digest(handle) if on_written is not None else ""
        _check_directory_identity(spec.directory, parent, spec.export_root)
        if not _same_file(parent, path.name, opened):
            raise ValueError("Export file changed while writing; retry the export.")
        if on_written is not None:
            _sync_directories(
                spec.directory,
                Path(spec.directory.absolute().anchor)
                if spec.require_directory_sync
                else spec.export_root,
                required=spec.require_directory_sync,
                trusted_above=spec.export_root,
            )
            _check_directory_identity(spec.directory, parent, spec.export_root)
            if not _same_file(parent, path.name, opened):
                raise ValueError("Export file changed while writing; retry the export.")
            on_written(path, digest)
    except BaseException:
        if _same_file(parent, path.name, opened):
            os.unlink(path.name, dir_fd=parent)
        raise


T = TypeVar("T")
CLAIM_FLAGS = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
STAGED_PREFIX = ".opticfilm-staged-"
STAGED_MAX_AGE_S = 60.0  # older staged files were left by a crash; newer ones may be in use
# How a file system says it has no hard links (FAT, exFAT, some network and FUSE mounts)
_NO_HARD_LINKS = frozenset(
    {errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EMLINK, errno.ENOSYS}
)


def _extension(spec: OutputSpec, rgb: np.ndarray) -> str:
    extension = EXTENSIONS.get(spec.fmt)
    if extension is None:
        raise ValueError(f"unknown output format {spec.fmt!r}; use one of {sorted(EXTENSIONS)}")
    if spec.fmt == "jpeg" and spec.scan_dpi is not None:
        jpeg_geometry(rgb.shape[1], rgb.shape[0], spec.scan_dpi, spec.jpeg_size)
    return extension


def _claim_numbered(
    parent: int, spec: OutputSpec, extension: str, claim: Callable[[str], T]
) -> tuple[str, T]:
    """Claim the next free numbered name with ``claim``, which raises FileExistsError if taken."""
    prefix = _prefix(spec) if spec.position is None else ""
    sequence = _next_sequence(parent, prefix) if spec.position is None else spec.position
    while True:
        if spec.position is not None and sequence > 999:
            raise ValueError(
                "No free position filename remains below 999; choose a different export folder."
            )
        width = 4 if spec.position is None else 3
        name = f"{prefix}{sequence:0{width}d}.{extension}"
        try:
            return name, claim(name)
        except FileExistsError:
            sequence += spec.sequence_stride


def _sweep_staged(parent: int) -> None:
    """Remove staged files a crash left in this folder: exactly our prefix, regular files,
    older than a minute. Never fails an export."""
    now = time.time()
    try:
        names = [n for n in os.listdir(parent) if n.startswith(STAGED_PREFIX)]
    except OSError:
        return
    for name in names:
        try:
            status = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISREG(status.st_mode) and now - status.st_mtime > STAGED_MAX_AGE_S:
                os.unlink(name, dir_fd=parent)
        except OSError as exc:
            log.warning("could not remove the stale staged export %s: %s", name, exc)


def _claim_staged(parent: int, extension: str) -> tuple[str, int]:
    _sweep_staged(parent)
    while True:
        name = f"{STAGED_PREFIX}{secrets.token_hex(8)}.{extension}"
        try:
            return name, os.open(name, CLAIM_FLAGS, 0o666, dir_fd=parent)
        except FileExistsError:
            continue


def write_slide(
    rgb: np.ndarray,
    spec: OutputSpec,
    *,
    on_written: Callable[[Path, str], None] | None = None,
    staged: bool = False,
) -> Path:
    """Write ``rgb`` under the next free sequence number; never overwrites an existing file.

    ``staged`` writes a hidden file in the same folder instead; ``publish_staged`` later gives
    it its number, or ``discard_export`` removes it, so an unrecorded render leaves no file.
    """
    extension = _extension(spec, rgb)
    with _directory_fd(
        spec.directory,
        create=True,
        require_sync=spec.require_directory_sync,
        trusted_above=spec.export_root,
    ) as parent:
        if staged:
            name, descriptor = _claim_staged(parent, extension)
        else:
            name, descriptor = _claim_numbered(
                parent, spec, extension, lambda n: os.open(n, CLAIM_FLAGS, 0o666, dir_fd=parent)
            )
        path = spec.directory / name
        _write_claimed_slide(rgb, spec, parent, path, descriptor, on_written)
        return path


def _staged_parent(staged: Path, spec: OutputSpec):
    if Path(os.path.abspath(staged.parent)) != Path(os.path.abspath(spec.directory)):
        raise ValueError("a staged export must be in its export folder")
    return _directory_fd(
        spec.directory,
        create=False,
        require_sync=spec.require_directory_sync,
        trusted_above=spec.export_root,
    )


def publish_staged(staged: Path, spec: OutputSpec) -> Path:
    """Give a staged export the next free numbered name, without overwriting, durably."""
    if not staged.name.startswith(STAGED_PREFIX):
        raise ValueError(f"{staged.name} is not a staged export")
    extension = staged.suffix.removeprefix(".")
    with _staged_parent(staged, spec) as parent:
        name, _ = _claim_numbered(
            parent, spec, extension, lambda n: _link_or_copy(staged.name, n, parent)
        )
        try:
            os.unlink(staged.name, dir_fd=parent)
            _sync_directories(
                spec.directory,
                Path(spec.directory.absolute().anchor)
                if spec.require_directory_sync
                else spec.export_root,
                required=spec.require_directory_sync,
                trusted_above=spec.export_root,
            )
        except BaseException:
            os.unlink(name, dir_fd=parent)
            raise
        return spec.directory / name


def _link_or_copy(staged: str, name: str, parent: int) -> None:
    """Give ``staged`` the free name ``name``; raises FileExistsError when it is taken.

    A hard link where the file system has them; elsewhere (FAT, exFAT) the name is claimed
    exclusively and the bytes copied and synced. Either way nothing is ever overwritten."""
    try:
        os.link(staged, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        return
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _NO_HARD_LINKS:
            raise
    target = os.open(name, CLAIM_FLAGS, 0o666, dir_fd=parent)  # FileExistsError when taken
    try:
        source = os.open(staged, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        with os.fdopen(source, "rb") as reader, os.fdopen(target, "wb") as writer:
            target = -1  # closed with the writer from here on
            shutil.copyfileobj(reader, writer, 1024 * 1024)
            writer.flush()
            os.fsync(writer.fileno())
    except BaseException:
        if target >= 0:
            os.close(target)
        os.unlink(name, dir_fd=parent)  # the name this call just claimed, never another
        raise


def discard_export(path: Path, spec: OutputSpec, *, published: bool = False) -> None:
    """Remove a staged export, or (``published``) the numbered one this export just made and
    could not record; a file already gone is fine. Any other file is refused."""
    if not (published or path.name.startswith(STAGED_PREFIX)):
        raise ValueError(f"{path.name} is not a staged export")
    with _staged_parent(path, spec) as parent:
        try:
            os.unlink(path.name, dir_fd=parent)
        except FileNotFoundError:
            pass
