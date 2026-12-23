"""HTTP views: serving, uploads, archives, permissions."""

from datetime import timedelta
from http import HTTPStatus
import io
import zipfile

from aiohttp import FormData
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.const import (
    API_ARCHIVE_PATH,
    API_FILES_PATH,
    API_UPLOAD_PATH,
    OPT_ADMIN_ONLY_WRITES,
)

from .conftest import DISHWASHER_ID, MINIMAL_PDF


async def _add_pdf(
    hass: HomeAssistant, entry: MockConfigEntry, name: str = "Manual.pdf"
):
    runtime = entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    return await runtime.async_ingest_path(hass, DISHWASHER_ID, src, name, "manual")


async def test_file_requires_auth(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry)
    client = await hass_client_no_auth()
    response = await client.get(f"{API_FILES_PATH}/{stored.file_id}")
    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_file_inline_and_download_headers(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry, 'My "Manual".pdf')
    client = await hass_client()

    response = await client.get(f"{API_FILES_PATH}/{stored.file_id}")
    assert response.status == HTTPStatus.OK
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Security-Policy"].startswith("sandbox")
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["Content-Disposition"].startswith(
        'inline; filename="My Manual.pdf"'
    )
    assert response.headers["Accept-Ranges"] == "bytes"
    assert await response.read() == MINIMAL_PDF

    response = await client.get(f"{API_FILES_PATH}/{stored.file_id}?download=1")
    assert response.headers["Content-Disposition"].startswith("attachment;")

    # Range requests work, which PDF.js relies on for large manuals.
    response = await client.get(
        f"{API_FILES_PATH}/{stored.file_id}", headers={"Range": "bytes=0-4"}
    )
    assert response.status == HTTPStatus.PARTIAL_CONTENT
    assert await response.read() == b"%PDF-"

    response = await client.get(f"{API_FILES_PATH}/does-not-exist")
    assert response.status == HTTPStatus.NOT_FOUND


async def test_signed_url_expires(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    stored = await _add_pdf(hass, setup_entry)
    client = await hass_client_no_auth()
    signed = async_sign_path(
        hass, f"{API_FILES_PATH}/{stored.file_id}", timedelta(minutes=30)
    )

    response = await client.get(signed)
    assert response.status == HTTPStatus.OK

    freezer.tick(timedelta(minutes=31))
    response = await client.get(signed)
    assert response.status == HTTPStatus.UNAUTHORIZED


def _form(
    appliance_id: str, filename: str, content: bytes, document_type: str = "receipt"
) -> FormData:
    form = FormData()
    form.add_field("appliance_id", appliance_id)
    form.add_field("document_type", document_type)
    form.add_field(
        "file",
        io.BytesIO(content),
        filename=filename,
        content_type="application/octet-stream",
    )
    return form


async def test_upload_pdf(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "Receipt.pdf", MINIMAL_PDF)
    )
    assert response.status == HTTPStatus.CREATED
    body = await response.json()
    assert body["kind"] == "document"
    assert body["document_type"] == "receipt"
    assert body["original_name"] == "Receipt.pdf"
    runtime = setup_entry.runtime_data
    stored = runtime.store.get(body["file_id"])
    assert stored is not None
    assert fs.file_path(runtime.root, stored).read_bytes() == MINIMAL_PDF
    # Temp folder is clean afterwards.
    assert list((runtime.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_rejects_html_as_pdf_and_svg(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH,
        data=_form(
            DISHWASHER_ID, "manual.pdf", b"<html><script>alert(1)</script></html>"
        ),
    )
    assert response.status == HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    response = await client.post(
        API_UPLOAD_PATH,
        data=_form(
            DISHWASHER_ID,
            "logo.svg",
            b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>",
        ),
    )
    assert response.status == HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    assert setup_entry.runtime_data.store.files == {}
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_too_large_is_stopped_while_streaming(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.appliance_binder import http as http_module  # noqa: PLC0415

    monkeypatch.setattr(
        http_module.fs, "MAX_BYTES_BY_KIND", {"document": 100, "photo": 100}
    )
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "big.pdf", MINIMAL_PDF + b"0" * 500)
    )
    assert response.status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_unknown_appliance(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form("nope", "Receipt.pdf", MINIMAL_PDF)
    )
    assert response.status == HTTPStatus.BAD_REQUEST
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_permissions(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    hass_read_only_access_token: str,
) -> None:
    # Default: any logged-in user may upload.
    client = await hass_client(hass_read_only_access_token)
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "a.pdf", MINIMAL_PDF)
    )
    assert response.status == HTTPStatus.CREATED

    # Admin-only option: the same user is refused, an admin is not.
    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    client = await hass_client(hass_read_only_access_token)
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "b.pdf", MINIMAL_PDF)
    )
    assert response.status == HTTPStatus.FORBIDDEN
    admin = await hass_client()
    response = await admin.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "c.pdf", MINIMAL_PDF)
    )
    assert response.status == HTTPStatus.CREATED


async def test_archive(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    await _add_pdf(hass, setup_entry, "Manual.pdf")
    await _add_pdf(hass, setup_entry, "Receipt.pdf")
    client = await hass_client()
    response = await client.get(f"{API_ARCHIVE_PATH}/{DISHWASHER_ID}/archive")
    assert response.status == HTTPStatus.OK
    assert response.headers["Content-Type"] == "application/zip"
    assert response.headers["Content-Disposition"].startswith(
        'attachment; filename="Dishwasher.zip"'
    )
    body = await response.read()
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert sorted(archive.namelist()) == [
            "Manual.pdf",
            "Receipt.pdf",
            "appliance.json",
        ]
        assert archive.read("Manual.pdf") == MINIMAL_PDF

    response = await client.get(f"{API_ARCHIVE_PATH}/nope/archive")
    assert response.status == HTTPStatus.NOT_FOUND


async def test_upload_rejects_second_file_part_and_cleans_up(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    form = _form(DISHWASHER_ID, "a.pdf", MINIMAL_PDF)
    form.add_field("file", io.BytesIO(MINIMAL_PDF), filename="b.pdf")
    client = await hass_client()
    response = await client.post(API_UPLOAD_PATH, data=form)
    assert response.status == HTTPStatus.BAD_REQUEST
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_unsupported_type_is_refused_while_streaming(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "x.pdf", b"<html>" + b"x" * 4096)
    )
    assert response.status == HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_image_limit_applies_to_images(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    jpeg_bytes: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An image is cut off at the image limit, not the larger PDF limit."""
    monkeypatch.setattr(fs, "MAX_BYTES_BY_KIND", {"document": 10_000_000, "photo": 100})
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "p.jpg", jpeg_bytes + b"\0" * 500)
    )
    assert response.status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_refuses_decompression_bomb(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """A small PNG that declares a huge canvas is refused before decoding."""
    from PIL import Image  # noqa: PLC0415

    bomb = io.BytesIO()
    Image.new("1", (12_000, 12_000)).save(bomb, "PNG", optimize=True)
    assert bomb.tell() < 200_000
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "bomb.png", bomb.getvalue())
    )
    assert response.status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_upload_truncated_image_is_unsupported(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    jpeg_bytes: bytes,
) -> None:
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "cut.jpg", jpeg_bytes[:200])
    )
    assert response.status == HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    assert list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).iterdir()) == []


async def test_archive_is_built_in_storage_root_and_removed(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    client = await hass_client()
    response = await client.post(
        API_UPLOAD_PATH, data=_form(DISHWASHER_ID, "m.pdf", MINIMAL_PDF)
    )
    assert response.status == HTTPStatus.CREATED
    response = await client.get(f"{API_ARCHIVE_PATH}/{DISHWASHER_ID}/archive")
    assert response.status == HTTPStatus.OK
    assert zipfile.ZipFile(io.BytesIO(await response.read())).namelist()
    tmp = setup_entry.runtime_data.root / fs.TMP_DIRNAME
    assert not list(tmp.glob("archive-*"))
