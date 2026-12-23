"""File storage: location, validation, image processing, archives.

Everything in this module that touches the disk is synchronous and must be run
in the executor. The async wrappers at the bottom do that.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any
import unicodedata
import uuid
import zipfile

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    DOMAIN,
    IMAGE_JPEG_QUALITY,
    IMAGE_MAX_EDGE,
    IMAGE_MAX_PIXELS,
    MAX_IMAGE_BYTES,
    MAX_PDF_BYTES,
    STORAGE_SUBDIR,
    TEMP_MAX_AGE,
)
from .models import Appliance, StoredFile, utcnow_iso

_LOGGER = logging.getLogger(__name__)

TMP_DIRNAME = ".tmp"
SNIFF_BYTES = 32
_CHUNK = 64 * 1024

# (content type, extension on disk, kind)
_PDF = ("application/pdf", "pdf", "document")
_JPEG = ("image/jpeg", "jpg", "photo")
_PNG = ("image/png", "png", "photo")
_WEBP = ("image/webp", "webp", "photo")

MAX_BYTES_BY_KIND = {"document": MAX_PDF_BYTES, "photo": MAX_IMAGE_BYTES}


class UnsupportedFileTypeError(HomeAssistantError):
    """The upload is not a PDF, JPEG, PNG, WebP or HEIC."""

    translation_domain = DOMAIN
    translation_key = "unsupported_file_type"


class UploadTooLargeError(HomeAssistantError):
    """The upload exceeds the size limit for its type."""

    translation_domain = DOMAIN
    translation_key = "file_too_large"


class InvalidStorageDirError(HomeAssistantError):
    """The chosen storage directory is outside the allowed locations."""

    translation_domain = DOMAIN
    translation_key = "invalid_storage_dir"


class StorageUnavailableError(HomeAssistantError):
    """The storage root does not exist (for example an unmounted NAS)."""

    translation_domain = DOMAIN
    translation_key = "storage_unavailable"


# ---------------------------------------------------------------------------
# Storage root


def default_root(hass: HomeAssistant) -> Path:
    """Default storage root: appliance_binder/ inside the local media directory."""
    media_dir = hass.config.media_dirs.get("local") or hass.config.path("media")
    return Path(media_dir) / STORAGE_SUBDIR


def allowed_parents(hass: HomeAssistant) -> list[Path]:
    """Directories a custom storage root may live under: the media directories.

    The configuration directory is deliberately not allowed: it holds www/,
    which Home Assistant serves without authentication, and .storage/.
    """
    return [Path(p) for p in hass.config.media_dirs.values()]


def validate_storage_dir(hass: HomeAssistant, value: str) -> Path:
    """Check a user-chosen storage directory. Blocking: resolves symlinks."""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise InvalidStorageDirError(f"{value} is not an absolute path")
    resolved = candidate.resolve()
    for parent in allowed_parents(hass):
        try:
            resolved.relative_to(parent.resolve())
        except ValueError:
            continue
        return resolved
    raise InvalidStorageDirError(f"{value} is outside the media directories")


def resolve_root(hass: HomeAssistant, options: dict[str, Any] | Any) -> Path:
    """Return the storage root for the given options (no disk access)."""
    from .const import OPT_STORAGE_DIR  # noqa: PLC0415

    custom = options.get(OPT_STORAGE_DIR)
    if custom:
        return Path(custom)
    return default_root(hass)


def ensure_root(root: Path, *, create: bool) -> None:
    """Make sure the root exists. Blocking.

    The default root is created on demand. A user-chosen root is never created,
    because a missing folder usually means a network share is not mounted and
    creating a local folder there would silently split the data.
    """
    if root.is_dir():
        (root / TMP_DIRNAME).mkdir(exist_ok=True)
        return
    if not create:
        raise StorageUnavailableError(f"{root} does not exist")
    (root / TMP_DIRNAME).mkdir(parents=True, exist_ok=True)


def appliance_dir(root: Path, appliance_id: str) -> Path:
    """Folder for one appliance. appliance_id is a ULID we generated, never input."""
    if not re.fullmatch(r"[0-9A-Za-z]{10,32}", appliance_id):
        raise ValueError("invalid appliance id")
    return root / appliance_id


def file_path(root: Path, stored: StoredFile) -> Path:
    """Path of a stored file on disk."""
    return appliance_dir(root, stored.appliance_id) / stored.filename


# ---------------------------------------------------------------------------
# Type sniffing


def sniff(header: bytes) -> tuple[str, str, str] | None:
    """Identify a file by its first bytes. Returns (content type, ext, kind)."""
    if header.startswith(b"%PDF-"):
        return _PDF
    if header.startswith(b"\xff\xd8\xff"):
        return _JPEG
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return _PNG
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return _WEBP
    # HEIC is not accepted: browsers on iOS convert to JPEG when a page asks
    # for image/*, and the decoder would be a native dependency on every host.
    return None


def sniff_path(path: Path) -> tuple[str, str, str]:
    """Sniff a file on disk, raising UnsupportedFileType when unknown. Blocking."""
    with path.open("rb") as handle:
        header = handle.read(SNIFF_BYTES)
    result = sniff(header)
    if result is None:
        raise UnsupportedFileTypeError("file type not recognised")
    return result


# ---------------------------------------------------------------------------
# Names


_UNSAFE = re.compile(r"[^\w.\- ()\[\]]+", re.UNICODE)


def _sanitize_name(original: str) -> str:
    """Keep only characters safe in a filename or header; drop any path."""
    name = unicodedata.normalize("NFKC", original or "")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '"\r\n')
    return _UNSAFE.sub("_", name).strip(" .")


def safe_folder_name(original: str) -> str:
    """Return a folder name safe to use inside an archive."""
    return (_sanitize_name(_flat(original)) or "appliance")[:80]


def _flat(name: str) -> str:
    """Keep slashes in an appliance name as text instead of a path."""
    return name.replace("/", "_").replace("\\", "_")


def safe_download_name(original: str, extension: str) -> str:
    """Return a filename safe to put in a Content-Disposition header."""
    name = _sanitize_name(original) or "file"
    _stem, dot, ext = name.rpartition(".")
    if not dot or ext.lower() != extension:
        name = f"{name}.{extension}"
    return name[:120]


# ---------------------------------------------------------------------------
# Ingest


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _process_image(
    src: Path, dst: Path, content_type: str
) -> tuple[str, str, int, int]:
    """Re-encode an image: apply EXIF orientation, drop metadata, downscale.

    Returns (content type, extension, width, height). Blocking. The declared
    size is checked before any pixel is decoded, so a small file claiming a
    huge canvas cannot exhaust memory.
    """
    from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: PLC0415

    try:
        with Image.open(src) as opened:
            if opened.width * opened.height > IMAGE_MAX_PIXELS:
                raise UploadTooLargeError(
                    f"{opened.width}x{opened.height} exceeds {IMAGE_MAX_PIXELS} pixels"
                )
            # Let JPEG decode at a reduced size straight away.
            opened.draft(opened.mode, (IMAGE_MAX_EDGE * 2, IMAGE_MAX_EDGE * 2))
            image: Image.Image = ImageOps.exif_transpose(opened) or opened
            image.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE))
            has_alpha = image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info
            )
            if has_alpha:
                clean = Image.new("RGBA", image.size)
                clean.paste(image.convert("RGBA"))
                clean.save(dst, format="PNG", optimize=True)
                return "image/png", "png", clean.width, clean.height
            clean = Image.new("RGB", image.size)
            clean.paste(image.convert("RGB"))
            clean.save(dst, format="JPEG", quality=IMAGE_JPEG_QUALITY, optimize=True)
            return "image/jpeg", "jpg", clean.width, clean.height
    except Image.DecompressionBombError as err:
        raise UploadTooLargeError(str(err)) from err
    except (UnidentifiedImageError, OSError, ValueError) as err:
        # Truncated or malformed image data. Pillow raises OSError for both.
        raise UnsupportedFileTypeError(f"image could not be decoded: {err}") from err


def ingest_file(
    root: Path,
    appliance_id: str,
    src: Path,
    original_name: str,
    document_type: str | None,
) -> StoredFile:
    """Validate a file already on disk and move it into storage. Blocking.

    The source is consumed: it is moved or re-encoded, then removed.
    """
    try:
        content_type, extension, kind = sniff_path(src)
        size = src.stat().st_size
        if size > MAX_BYTES_BY_KIND[kind]:
            raise UploadTooLargeError(f"{size} bytes exceeds the limit for {kind}s")
    except HomeAssistantError:
        src.unlink(missing_ok=True)
        raise

    target_dir = appliance_dir(root, appliance_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = root / TMP_DIRNAME
    tmp_dir.mkdir(exist_ok=True)
    file_id = uuid.uuid4().hex
    width = height = None

    staged = tmp_dir / f"{file_id}.staged"
    try:
        if kind == "photo":
            content_type, extension, width, height = _process_image(
                src, staged, content_type
            )
        else:
            shutil.copyfile(src, staged)
        final = target_dir / f"{file_id}.{extension}"
        os.replace(staged, final)
    finally:
        staged.unlink(missing_ok=True)
        src.unlink(missing_ok=True)

    return StoredFile(
        file_id=file_id,
        appliance_id=appliance_id,
        kind=kind,
        document_type=document_type if kind == "document" else None,
        original_name=(original_name or "")[:255],
        content_type=content_type,
        extension=extension,
        size=final.stat().st_size,
        sha256=_sha256(final),
        uploaded_at=utcnow_iso(),
        width=width,
        height=height,
    )


def sweep_temp(
    root: Path, max_age_seconds: float = TEMP_MAX_AGE.total_seconds()
) -> int:
    """Remove leftovers of interrupted uploads from the scratch folder. Blocking.

    Returns the number of files removed.
    """
    tmp_dir = root / TMP_DIRNAME
    if not tmp_dir.is_dir():
        return 0
    cutoff = time.time() - max_age_seconds
    removed = 0
    for entry in tmp_dir.iterdir():
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def new_temp_path(root: Path) -> Path:
    """Return a fresh temp path in the storage root for a streaming upload."""
    tmp_dir = root / TMP_DIRNAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return tmp_dir / f"upload-{uuid.uuid4().hex}"


def delete_file(root: Path, stored: StoredFile) -> None:
    """Remove a stored file from disk. Blocking."""
    file_path(root, stored).unlink(missing_ok=True)


def delete_appliance_dir(root: Path, appliance_id: str) -> None:
    """Remove an appliance's folder and everything in it. Blocking."""
    shutil.rmtree(appliance_dir(root, appliance_id), ignore_errors=True)


def remove_root_if_empty(root: Path) -> None:
    """Drop the scratch folder, then the root itself if nothing else is in it.

    Called when the integration is removed. Anything the user put in the
    folder by hand stays, so only an empty root is removed. Blocking.
    """
    shutil.rmtree(root / TMP_DIRNAME, ignore_errors=True)
    try:
        root.rmdir()
    except OSError:
        return


def read_bytes(path: Path) -> bytes:
    """Read a whole file. Blocking."""
    return path.read_bytes()


# ---------------------------------------------------------------------------
# Archives


def archive_name(appliance: Appliance) -> str:
    """Filename for an appliance's ZIP download."""
    return safe_download_name(_flat(appliance.name), "zip")


def export_name(today: str) -> str:
    """Filename for the whole-binder ZIP download."""
    return f"appliance-binder-{today}.zip"


def _unique(name: str, used: set[str]) -> str:
    """Return `name`, or `name-2`, `name-3`... if it is taken. Marks it used."""
    base, dot, ext = name.rpartition(".") if "." in name else (name, "", "")
    candidate = name
    counter = 1
    while candidate in used:
        counter += 1
        candidate = f"{base}-{counter}{dot}{ext}"
    used.add(candidate)
    return candidate


def appliance_metadata(appliance: Appliance) -> dict[str, Any]:
    """Return the details written to appliance.json in archives."""
    return {
        "appliance_id": appliance.appliance_id,
        "name": appliance.name,
        "category": appliance.category,
        "manufacturer": appliance.manufacturer,
        "model": appliance.model,
        "model_id": appliance.model_id,
        "serial_number": appliance.serial_number,
        "purchase_date": appliance.purchase_date.isoformat()
        if appliance.purchase_date
        else None,
        "purchase_price": appliance.purchase_price,
        "retailer": appliance.retailer,
        "warranty_months": appliance.warranty_months,
        "warranty_end": appliance.warranty_end.isoformat()
        if appliance.warranty_end
        else None,
        "notes": appliance.notes,
        "files": [],
    }


def _write_appliance(
    archive: zipfile.ZipFile, root: Path, appliance: Appliance, prefix: str
) -> dict[str, Any]:
    """Add one appliance's files and appliance.json under `prefix`."""
    metadata = appliance_metadata(appliance)
    used: set[str] = set()
    for stored in appliance.files:
        name = _unique(safe_download_name(stored.original_name, stored.extension), used)
        src = file_path(root, stored)
        if src.is_file():
            archive.write(src, arcname=f"{prefix}{name}")
        metadata["files"].append(
            {
                "file": name,
                "kind": stored.kind,
                "document_type": stored.document_type,
                "original_name": stored.original_name,
                "uploaded_at": stored.uploaded_at,
                "sha256": stored.sha256,
            }
        )
    archive.writestr(f"{prefix}appliance.json", json.dumps(metadata, indent=2))
    return metadata


def build_archive(root: Path, appliance: Appliance, dst: Path) -> None:
    """Write a ZIP with every file of an appliance plus appliance.json. Blocking."""
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        _write_appliance(archive, root, appliance, "")


def build_export(
    root: Path, appliances: list[Appliance], dst: Path, exported_at: str
) -> None:
    """Write a ZIP with a folder per appliance plus binder.json. Blocking."""
    used: set[str] = set()
    index: dict[str, Any] = {"exported_at": exported_at, "appliances": []}
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for appliance in sorted(appliances, key=lambda a: a.name.lower()):
            folder = _unique(safe_folder_name(appliance.name), used)
            metadata = _write_appliance(archive, root, appliance, f"{folder}/")
            index["appliances"].append({"folder": folder, **metadata})
        archive.writestr("binder.json", json.dumps(index, indent=2))


def iter_file_chunks(path: Path) -> Iterator[bytes]:
    """Yield a file in chunks. Blocking per chunk."""
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            yield chunk


def temp_archive_path(root: Path) -> Path:
    """Return a temp path for building an archive, inside the storage root.

    The system temp folder is small on Home Assistant OS; the media folder is
    where the space is.
    """
    tmp_dir = root / TMP_DIRNAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return tmp_dir / f"archive-{uuid.uuid4().hex}.zip"


# ---------------------------------------------------------------------------
# Async wrappers


async def async_run(hass: HomeAssistant, func: Callable[..., Any], *args: Any) -> Any:
    """Run a blocking file function in the executor."""
    return await hass.async_add_executor_job(func, *args)


def write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to a path. Blocking. Used by tests and the image pipeline."""
    path.write_bytes(data)


def bytes_io(data: bytes) -> io.BytesIO:
    """Wrap bytes for Pillow. Kept here so callers do not import io."""
    return io.BytesIO(data)
