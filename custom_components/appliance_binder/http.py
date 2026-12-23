"""HTTP views: serve files, accept uploads, build archives.

All three require authentication. The file view also accepts Home Assistant's
signed paths, which is how the panel loads a PDF or image without a bearer
header.
"""

from __future__ import annotations

from http import HTTPStatus
import logging
from pathlib import Path
from typing import Any
from urllib.parse import quote

from aiohttp import BodyPartReader, web
from aiohttp.hdrs import CONTENT_DISPOSITION, CONTENT_TYPE
from homeassistant.components.http import KEY_HASS, KEY_HASS_USER
from homeassistant.helpers.http import HomeAssistantView

from . import files as fs
from .const import (
    API_ARCHIVE_PATH,
    API_FILES_PATH,
    API_UPLOAD_PATH,
    DOCUMENT_TYPES,
    DOMAIN,
    MAX_IMAGE_BYTES,
    MAX_PDF_BYTES,
)
from .runtime import BinderRuntime, get_runtime

_LOGGER = logging.getLogger(__name__)

_STREAM_CHUNK = 1024 * 1024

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
        raise web.HTTPServiceUnavailable(text="Appliance Binder is not loaded")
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
        if not runtime.can_write(request.get(KEY_HASS_USER)):
            return self.json_message("Not allowed to upload", HTTPStatus.FORBIDDEN)

        try:
            fields, temp_path, original_name = await self._read_multipart(
                hass, request, runtime
            )
        except fs.UploadTooLargeError:
            return self.json_message(
                "File is too large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            )

        appliance_id = fields.get("appliance_id", "")
        appliance = runtime.appliance(appliance_id)
        if appliance is None or temp_path is None:
            if temp_path is not None:
                await hass.async_add_executor_job(temp_path.unlink, True)
            return self.json_message(
                "appliance_id and file are required", HTTPStatus.BAD_REQUEST
            )
        document_type = fields.get("document_type") or "other"
        if document_type not in DOCUMENT_TYPES:
            document_type = "other"

        try:
            stored = await runtime.async_ingest_path(
                hass, appliance_id, temp_path, original_name, document_type
            )
        except fs.UnsupportedFileTypeError:
            return self.json_message(
                "Only PDF, JPEG, PNG, WebP and HEIC files are accepted",
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            )
        except fs.UploadTooLargeError:
            return self.json_message(
                "File is too large", HTTPStatus.REQUEST_ENTITY_TOO_LARGE
            )
        finally:
            await hass.async_add_executor_job(temp_path.unlink, True)
        return self.json(stored.as_dict(), HTTPStatus.CREATED)

    async def _read_multipart(
        self, hass: Any, request: web.Request, runtime: BinderRuntime
    ) -> tuple[dict[str, str], Path | None, str]:
        """Read the form fields and stream the file part to a temp path."""
        reader = await request.multipart()
        fields: dict[str, str] = {}
        temp_path: Path | None = None
        original_name = ""
        try:
            while (part := await reader.next()) is not None:
                if not isinstance(part, BodyPartReader):
                    continue
                if part.name == "file":
                    original_name = part.filename or ""
                    temp_path = fs.new_temp_path(runtime.root)
                    await self._stream_to_disk(hass, part, temp_path)
                elif part.name is not None:
                    fields[part.name] = (await part.text())[:200]
        except fs.UploadTooLargeError:
            if temp_path is not None:
                await hass.async_add_executor_job(temp_path.unlink, True)
            raise
        return fields, temp_path, original_name

    @staticmethod
    async def _stream_to_disk(hass: Any, part: BodyPartReader, path: Path) -> None:
        """Write the part to disk, enforcing the largest allowed size as we go."""
        limit = max(MAX_PDF_BYTES, MAX_IMAGE_BYTES)
        written = 0
        handle = await hass.async_add_executor_job(path.open, "wb")
        try:
            while chunk := await part.read_chunk(_STREAM_CHUNK):
                written += len(chunk)
                if written > limit:
                    raise fs.UploadTooLargeError("upload exceeds the size limit")
                await hass.async_add_executor_job(handle.write, chunk)
        finally:
            await hass.async_add_executor_job(handle.close)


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

        archive = await hass.async_add_executor_job(fs.temp_archive_path)
        try:
            await hass.async_add_executor_job(
                fs.build_archive, runtime.root, appliance, archive
            )
            response = web.StreamResponse(
                headers={
                    **_FILE_HEADERS,
                    CONTENT_TYPE: "application/zip",
                    CONTENT_DISPOSITION: _disposition(
                        "attachment", fs.archive_name(appliance)
                    ),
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
