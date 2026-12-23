"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from datetime import date
import io
from pathlib import Path
import shutil
import sys
import tempfile
import types
from typing import Any
from unittest.mock import patch
import uuid

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from PIL import Image
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.appliance_binder.const import (
    CONF_APPLIANCE_ID,
    CONF_AREA,
    CONF_CATEGORY,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_NAME,
    CONF_PURCHASE_DATE,
    CONF_SERIAL_NUMBER,
    CONF_WARRANTY_MONTHS,
    DOMAIN,
    SUBENTRY_TYPE_APPLIANCE,
)

MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)

DISHWASHER_ID = "01JFAKEAPPLIANCE0000000001"
FURNACE_ID = "01JFAKEAPPLIANCE0000000002"

DISHWASHER = {
    CONF_APPLIANCE_ID: DISHWASHER_ID,
    CONF_NAME: "Dishwasher",
    CONF_CATEGORY: "dishwasher",
    CONF_MANUFACTURER: "Bosch",
    CONF_MODEL: "SHPM88Z75N",
    CONF_SERIAL_NUMBER: "SN-12345",
    CONF_PURCHASE_DATE: "2024-03-12",
    CONF_WARRANTY_MONTHS: 24,
}
FURNACE = {
    CONF_APPLIANCE_ID: FURNACE_ID,
    CONF_NAME: "Furnace",
    CONF_CATEGORY: "furnace",
    CONF_AREA: "basement",
}


def _stub_hass_frontend() -> None:
    """Make the frontend component importable without home-assistant-frontend.

    The real package is a dev dependency and CI installs it. This stub only
    kicks in when it is missing, so the suite still runs offline.
    """
    try:
        import hass_frontend  # noqa: F401, PLC0415
    except ImportError:
        root = Path(tempfile.mkdtemp(prefix="hass_frontend_stub_"))
        for sub in ("frontend_latest", "frontend_es5", "static", "static/icons"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        stub = types.ModuleType("hass_frontend")
        stub.where = lambda: root  # type: ignore[attr-defined]
        stub.__version__ = "stub"  # type: ignore[attr-defined]
        sys.modules["hass_frontend"] = stub


_stub_hass_frontend()


@pytest.fixture(autouse=True, scope="session")
def mock_bluetooth_adapters() -> None:
    """Replace the harness's Bluetooth adapter mocks with nothing.

    The harness patches habluetooth internals that differ between versions.
    This integration never touches Bluetooth, so the patches are not needed.
    """
    return


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Use a writable temporary config directory so the media folder is real."""
    return hass_tmp_config_dir


@pytest.fixture(autouse=True)
def isolated_media_dir(hass: HomeAssistant) -> None:
    """Point the media directory into the temporary config directory.

    The harness hardcodes media_dirs to the shared testing_config folder, which
    would make tests write into the repository.
    """
    hass.config.media_dirs = {"local": str(Path(hass.config.config_dir) / "media")}


@pytest.fixture
def jpeg_bytes() -> bytes:
    """A small JPEG with EXIF (orientation 6 and a Make tag)."""
    image = Image.new("RGB", (120, 60), (200, 30, 30))
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 CW
    exif[0x010F] = "TestMake"
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif.tobytes())
    return buffer.getvalue()


@pytest.fixture
def png_bytes() -> bytes:
    """A small PNG with transparency."""
    image = Image.new("RGBA", (10, 10), (0, 0, 255, 128))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """The binder entry with two appliances, not yet set up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Appliance Binder",
        data={},
        options={},
        subentries_data=[
            ConfigSubentryData(
                data=DISHWASHER,
                subentry_id="sub_dishwasher",
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            ),
            ConfigSubentryData(
                data=FURNACE,
                subentry_id="sub_furnace",
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Furnace",
                unique_id=None,
            ),
        ],
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def empty_config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """The binder entry with no appliances."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Appliance Binder", data={}, options={}
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the binder with two appliances."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


@pytest.fixture
def fake_uploads(tmp_path: Path) -> Generator[Callable[[str, bytes], str]]:
    """Replace file_upload's temp store with files we create on demand.

    Returns a function: register(filename, content) -> upload id.
    """
    uploads: dict[str, Path] = {}

    def register(filename: str, content: bytes) -> str:
        upload_id = uuid.uuid4().hex
        folder = tmp_path / "uploads" / upload_id
        folder.mkdir(parents=True)
        path = folder / filename
        path.write_bytes(content)
        uploads[upload_id] = path
        return upload_id

    @contextmanager
    def fake_process(hass: HomeAssistant, upload_id: str) -> Iterator[Path]:
        if upload_id not in uploads:
            raise ValueError("File does not exist")
        path = uploads.pop(upload_id)
        try:
            yield path
        finally:
            shutil.rmtree(path.parent, ignore_errors=True)

    with patch(
        "custom_components.appliance_binder.runtime.process_uploaded_file",
        fake_process,
    ):
        yield register


def get_device(hass: HomeAssistant, entry: MockConfigEntry, appliance_id: str) -> Any:
    """Look an appliance device up the non-deprecated way."""
    return dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, appliance_id), entry.entry_id
    )


def purchase_plus_months(months: int) -> date:
    """Helper for warranty expectations."""
    from custom_components.appliance_binder.models import add_months  # noqa: PLC0415

    return add_months(date(2024, 3, 12), months)


def any_dict(**kwargs: Any) -> dict[str, Any]:
    """Tiny helper for readable expected payloads."""
    return kwargs
