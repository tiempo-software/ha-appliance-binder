"""HTTP views: serve files, accept uploads, build archives.

All of them require authentication. The file view also accepts Home Assistant's
signed paths, which is how the panel loads a PDF or image without a bearer
header.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial
from http import HTTPStatus
import logging
from pathlib import Path
from urllib.parse import quote

from aiohttp import BodyPartReader, ClientPayloadError, web
from aiohttp.hdrs import CONTENT_DISPOSITION, CONTENT_TYPE
from homeassistant.components.http import KEY_HASS, KEY_HASS_USER
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.http import HomeAssistantView
from homeassistant.util import dt as dt_util

from . import files as fs
from .const import (
    API_ARCHIVE_PATH,
    API_EXPORT_PATH,
    API_FILES_PATH,
    API_UPLOAD_PATH,
    DOCUMENT_TYPES,
    DOMAIN,
)
from .models import Appliance
from .runtime import BinderRuntime, get_runtime

_LOGGER = logging.getLogger(__name__)

_STREAM_CHUNK = 1024 * 1024
_UNSUPPORTED_MESSAGE = "Only PDF, JPEG, PNG and WebP files are accepted"
NOT_RUNNING_MESSAGE = "Appliance Binder is not running. Check its storage folder."
# Archives are built one at a time per process: each one can be large.
_ARCHIVE_SLOTS = asyncio.Semaphore(1)


class _BadUploadError(Exception):
    """The multipart body is not what the panel sends."""


def _reject_second_file(temp_path: Path | None) -> None:
    if temp_path is not None:
        raise _BadUploadError("Only one file per request")


_FILE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox; default-src 'none'",
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
}


def _disposition(kind: str, filename: str) -> str:
    ascii_name = filename.encode("ascii", "replace").decode("ascii").replace('"', "")
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _runtime_or_503(request: web.Request) -> BinderRuntime:
    runtime = get_runtime(request.app[KEY_HASS])
    if runtime is None:
        raise web.HTTPServiceUnavailable(text=NOT_RUNNING_MESSAGE)
    return runtime


class FileView(HomeAssistantView):
    """Serve one stored file to a logged-in user."""

    url = f"{API_FILES_PATH}/{{file_id}}"
    name = f"api:{DOMAIN}:file"
    requires_auth = True

    async def get(self, request: web.Request, file_id: str) -> web.StreamResponse:
        """Return the file inline, or as an attachment with ?download=1."""
        runtime = _runtime_or_503(request)
        stored = runtime.store.get(file_id)
        if stored is None:
            raise web.HTTPNotFound
        path = fs.file_path(runtime.root, stored)
        if not await request.app[KEY_HASS].async_add_executor_job(path.is_file):
            raise web.HTTPNotFound
        download = request.query.get("download") == "1"
        filename = fs.safe_download_name(stored.original_name, stored.extension)
        headers = {
            **_FILE_HEADERS,
            CONTENT_TYPE: stored.content_type,
            CONTENT_DISPOSITION: _disposition(
                "attachment" if download else "inline", filename
            ),
        }
        return web.FileResponse(path, headers=headers, chunk_size=256 * 1024)


class UploadView(HomeAssistantView):
    """Accept a multipart upload from the panel."""

    url = API_UPLOAD_PATH
    name = f"api:{DOMAIN}:upload"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        """Store the uploaded file for an appliance."""
        hass = request.app[KEY_HASS]
        runtime = _runtime_or_503(request)
        user = request.get(KEY_HASS_USER)
        if not runtime.can_write(user):
            _LOGGER.warning(
                "Upload refused: user %s may not write", getattr(user, "id", None)
            )
            return self.json_message(
                "Only administrators can upload files", HTTPStatus.FORBIDDEN
            )

        try:
            fields, temp_path, original_name = await self._read_multipart(
                hass, request, runtime
            )
        except fs.UploadTooLargeError:
            _LOGGER.warning("Upload refused: larger than the limit")
            return self.json_message(
                "File is too large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            )
        except fs.UnsupportedFileTypeError:
            _LOGGER.warning("Upload refused: unsupported file type")
            return self.json_message(
                _UNSUPPORTED_MESSAGE, HTTPStatus.UNSUPPORTED_MEDIA_TYPE
            )
        except _BadUploadError as err:
            return self.json_message(str(err), HTTPStatus.BAD_REQUEST)

        appliance_id = fields.get("appliance_id", "")
        appliance = runtime.appliance(appliance_id)
        if appliance is None or temp_path is None:
            await self._discard(hass, temp_path)
            return self.json_message(
                "Choose an appliance and a file", HTTPStatus.BAD_REQUEST
            )
        document_type = fields.get("document_type") or "other"
        if document_type not in DOCUMENT_TYPES:
            document_type = "other"
        return await self._store(
            hass,
            runtime,
            appliance,
            temp_path,
            original_name=original_name,
            document_type=document_type,
        )

    async def _store(
        self,
        hass: HomeAssistant,
        runtime: BinderRuntime,
        appliance: Appliance,
        temp_path: Path,
        *,
        original_name: str,
        document_type: str,
    ) -> web.Response:
        """Move the streamed file into storage and answer the client."""
        appliance_id = appliance.appliance_id
        try:
            stored = await runtime.async_ingest_path(
                hass, appliance_id, temp_path, original_name, document_type
            )
        except fs.UnsupportedFileTypeError as err:
            _LOGGER.warning("Upload refused for %s: %s", appliance.name, err)
            return self.json_message(
                _UNSUPPORTED_MESSAGE, HTTPStatus.UNSUPPORTED_MEDIA_TYPE
            )
        except fs.UploadTooLargeError as err:
            _LOGGER.warning("Upload refused for %s: %s", appliance.name, err)
            return self.json_message(
                "File is too large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Upload failed for %s: %s", appliance.name, err)
            return self.json_message(str(err), HTTPStatus.BAD_REQUEST)
        finally:
            await hass.async_add_executor_job(temp_path.unlink, True)
        return self.json(stored.as_dict(), HTTPStatus.CREATED)

    async def _read_multipart(
        self, hass: HomeAssistant, request: web.Request, runtime: BinderRuntime
    ) -> tuple[dict[str, str], Path | None, str]:
        """Read the form fields and stream the file part to a temp path.

        Whatever goes wrong, the temp file does not outlive this call.
        """
        reader = await request.multipart()
        fields: dict[str, str] = {}
        temp_path: Path | None = None
        original_name = ""
        try:
            while (part := await reader.next()) is not None:
                if not isinstance(part, BodyPartReader):
                    continue
                if part.name == "file":
                    _reject_second_file(temp_path)
                    original_name = part.filename or ""
                    temp_path = fs.new_temp_path(runtime.root)
                    await self._stream_to_disk(hass, part, temp_path)
                elif part.name is not None:
                    fields[part.name] = (await part.text())[:200]
        except web.HTTPRequestEntityTooLarge as err:
            # A text field over Home Assistant's form limit.
            await self._discard(hass, temp_path)
            raise fs.UploadTooLargeError("form field too large") from err
        except (ClientPayloadError, ConnectionResetError) as err:
            await self._discard(hass, temp_path)
            _LOGGER.debug("Upload abandoned by the client: %s", err)
            raise _BadUploadError("Upload was interrupted") from err
        except BaseException:
            await self._discard(hass, temp_path)
            raise
        return fields, temp_path, original_name

    @staticmethod
    async def _discard(hass: HomeAssistant, path: Path | None) -> None:
        if path is not None:
            await hass.async_add_executor_job(path.unlink, True)

    @staticmethod
    async def _stream_to_disk(
        hass: HomeAssistant, part: BodyPartReader, path: Path
    ) -> None:
        """Write the part to disk, enforcing the size limit for its type as we go.

        The type is sniffed from the first bytes, so an unsupported file is
        refused before anything is written and an image is cut off at the
        image limit rather than the larger PDF limit. aiohttp may hand over a
        first chunk shorter than the sniff window, so chunks are held back
        until the window is full or the part ends.
        """
        header = b""
        held: list[bytes] = []
        limit: int | None = None
        written = 0
        handle = await hass.async_add_executor_job(fs.open_for_write, path)

        async def _write(limit: int, chunk: bytes) -> None:
            nonlocal written
            written += len(chunk)
            if written > limit:
                raise fs.UploadTooLargeError("upload exceeds the size limit")
            await hass.async_add_executor_job(handle.write, chunk)

        try:
            while chunk := await part.read_chunk(_STREAM_CHUNK):
                if limit is not None:
                    await _write(limit, chunk)
                    continue
                header += chunk
                held.append(chunk)
                if len(header) < fs.SNIFF_BYTES:
                    continue
                limit = _limit_for(header)
                for pending in held:
                    await _write(limit, pending)
                held = []
            if limit is None:
                limit = _limit_for(header)
                for pending in held:
                    await _write(limit, pending)
        finally:
            await hass.async_add_executor_job(handle.close)


def _limit_for(header: bytes) -> int:
    """Return the size limit for the file type the first bytes announce."""
    sniffed = fs.sniff(header[: fs.SNIFF_BYTES])
    if sniffed is None:
        raise fs.UnsupportedFileTypeError("file type not recognised")
    return fs.MAX_BYTES_BY_KIND[sniffed[2]]


class ArchiveView(HomeAssistantView):
    """Download every file of an appliance as one ZIP."""

    url = f"{API_ARCHIVE_PATH}/{{appliance_id}}/archive"
    name = f"api:{DOMAIN}:archive"
    requires_auth = True

    async def get(self, request: web.Request, appliance_id: str) -> web.StreamResponse:
        """Build the archive in a temp file and stream it."""
        hass = request.app[KEY_HASS]
        runtime = _runtime_or_503(request)
        appliance = runtime.appliance(appliance_id)
        if appliance is None:
            raise web.HTTPNotFound

        async with _ARCHIVE_SLOTS:
            return await _build_and_stream(
                hass,
                request,
                runtime,
                partial(
                    fs.build_archive,
                    runtime.root,
                    appliance,
                    area_name=runtime.area_name(hass, appliance),
                ),
                fs.archive_name(appliance),
            )


class ExportView(HomeAssistantView):
    """Download every appliance's files and details as one ZIP."""

    url = API_EXPORT_PATH
    name = f"api:{DOMAIN}:export"
    requires_auth = True

    async def get(self, request: web.Request) -> web.StreamResponse:
        """Build the export in a temp file and stream it."""
        hass = request.app[KEY_HASS]
        runtime = _runtime_or_503(request)
        today = dt_util.now().date().isoformat()
        exported_at = dt_util.utcnow().isoformat()
        appliances = list(runtime.appliances.values())
        area_names = {a.appliance_id: runtime.area_name(hass, a) for a in appliances}
        async with _ARCHIVE_SLOTS:
            return await _build_and_stream(
                hass,
                request,
                runtime,
                partial(
                    fs.build_export,
                    runtime.root,
                    appliances,
                    exported_at=exported_at,
                    area_names=area_names,
                ),
                fs.export_name(today),
            )


async def _build_and_stream(
    hass: HomeAssistant,
    request: web.Request,
    runtime: BinderRuntime,
    build: Callable[[Path], None],
    filename: str,
) -> web.StreamResponse:
    """Run `build(dst)` in the executor, then stream `dst` as an attachment."""
    archive = await hass.async_add_executor_job(fs.temp_archive_path, runtime.root)
    try:
        await hass.async_add_executor_job(build, archive)
        _LOGGER.debug("Built %s", filename)
        response = web.StreamResponse(
            headers={
                **_FILE_HEADERS,
                CONTENT_TYPE: "application/zip",
                CONTENT_DISPOSITION: _disposition("attachment", filename),
            }
        )
        size = await hass.async_add_executor_job(lambda: archive.stat().st_size)
        response.content_length = size
        await response.prepare(request)
        chunks = fs.iter_file_chunks(archive)
        while True:
            chunk = await hass.async_add_executor_job(next, chunks, b"")
            if not chunk:
                break
            await response.write(chunk)
        await response.write_eof()
        return response
    finally:
        await hass.async_add_executor_job(archive.unlink, True)
