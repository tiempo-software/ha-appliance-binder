"""Storage sensors and the storage figures the panel shows."""

from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.models import StorageUsage, StoredFile

from .conftest import DISHWASHER_ID, FURNACE_ID, MINIMAL_PDF


async def _add(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    appliance_id: str,
    content: bytes,
    name: str,
    document_type: str,
) -> StoredFile:
    runtime = entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / name
    src.write_bytes(content)
    return await runtime.async_ingest_path(hass, appliance_id, src, name, document_type)


def test_storage_usage_totals() -> None:
    files = [
        StoredFile(
            file_id="a",
            appliance_id="x",
            kind="document",
            document_type="manual",
            original_name="a.pdf",
            content_type="application/pdf",
            extension="pdf",
            size=1000,
            sha256="a",
            uploaded_at="2026-01-01T00:00:00+00:00",
        ),
        StoredFile(
            file_id="b",
            appliance_id="x",
            kind="photo",
            document_type=None,
            original_name="b.jpg",
            content_type="image/jpeg",
            extension="jpg",
            size=250,
            sha256="b",
            uploaded_at="2026-01-01T00:00:00+00:00",
        ),
    ]
    usage = StorageUsage.of(files)
    assert usage == StorageUsage(
        files=2, bytes=1250, documents=1, document_bytes=1000, photos=1, photo_bytes=250
    )
    assert StorageUsage.of([]) == StorageUsage()


async def test_binder_storage_sensor_follows_uploads_and_deletes(
    hass: HomeAssistant, setup_entry: MockConfigEntry, jpeg_bytes: bytes
) -> None:
    entity_id = "sensor.appliance_binder_storage_used"
    state = hass.states.get(entity_id)
    assert state is not None
    assert float(state.state) == 0
    assert state.attributes["unit_of_measurement"] == "MB"
    assert state.attributes["device_class"] == "data_size"
    assert state.attributes["state_class"] == "measurement"
    assert state.attributes["files"] == 0
    assert isinstance(state.attributes["free_bytes"], int)

    pdf = await _add(hass, setup_entry, DISHWASHER_ID, MINIMAL_PDF, "m.pdf", "manual")
    photo = await _add(hass, setup_entry, FURNACE_ID, jpeg_bytes, "p.jpg", "other")
    await hass.async_block_till_done()
    runtime = setup_entry.runtime_data
    usage = runtime.storage()
    assert usage.files == 2
    assert usage.documents == 1
    assert usage.document_bytes == pdf.size
    assert usage.photos == 1
    assert usage.photo_bytes == photo.size

    state = hass.states.get(entity_id)
    # The state is in decimal megabytes; compare against the raw byte total.
    assert float(state.state) == pytest.approx(usage.bytes / 1_000_000)
    assert state.attributes["documents"] == 1
    assert state.attributes["document_bytes"] == pdf.size
    assert state.attributes["photos"] == 1
    assert state.attributes["photo_bytes"] == photo.size
    assert "bytes" not in state.attributes

    await runtime.async_delete_file(hass, pdf.file_id)
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.attributes["files"] == 1
    assert state.attributes["document_bytes"] == 0


async def test_appliance_storage_sensor_is_off_by_default(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get("sensor.dishwasher_storage_used")
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert entry.entity_category is er.EntityCategory.DIAGNOSTIC
    assert hass.states.get("sensor.dishwasher_storage_used") is None

    ent_reg.async_update_entity("sensor.dishwasher_storage_used", disabled_by=None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    pdf = await _add(hass, setup_entry, DISHWASHER_ID, MINIMAL_PDF, "m.pdf", "manual")
    await hass.async_block_till_done()
    state = hass.states.get("sensor.dishwasher_storage_used")
    assert state is not None
    assert float(state.state) == pytest.approx(pdf.size / 1_000_000)
    assert state.attributes["documents"] == 1
    assert "free_bytes" not in state.attributes
    # The other appliance is unaffected.
    assert hass.states.get("sensor.furnace_storage_used") is None


async def test_free_space_unreadable_is_none(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    with patch(
        "custom_components.appliance_binder.runtime.shutil.disk_usage",
        side_effect=OSError,
    ):
        await runtime.async_update_disk_free(hass)
    assert runtime.disk_free is None


async def test_config_reports_storage(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    pdf = await _add(hass, setup_entry, DISHWASHER_ID, MINIMAL_PDF, "m.pdf", "manual")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "appliance_binder/config"})
    msg = await client.receive_json()
    assert msg["success"]
    storage = msg["result"]["storage"]
    assert storage["files"] == 1
    assert storage["bytes"] == pdf.size
    assert storage["documents"] == 1
    assert storage["photos"] == 0
    assert isinstance(storage["free_bytes"], int)


async def test_unreadable_index_records_are_skipped(
    hass: HomeAssistant, config_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """One bad record must not take the whole binder down."""
    from homeassistant.helpers.storage import Store  # noqa: PLC0415

    from custom_components.appliance_binder.const import (  # noqa: PLC0415
        STORE_KEY,
        STORE_VERSION,
    )

    good = {
        "file_id": "f-good",
        "appliance_id": DISHWASHER_ID,
        "kind": "document",
        "document_type": "manual",
        "original_name": "Manual.pdf",
        "content_type": "application/pdf",
        "extension": "pdf",
        "size": 10,
        "sha256": "0" * 64,
        "uploaded_at": "2026-01-01T00:00:00+00:00",
    }
    await Store(hass, STORE_VERSION, f"{STORE_KEY}.{config_entry.entry_id}").async_save(
        {
            "files": [good, {"file_id": "f-bad"}, "junk"],
            "tasks": [{"task_id": "t-bad", "appliance_id": DISHWASHER_ID}],
        }
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    store = config_entry.runtime_data.store
    assert set(store.files) == {"f-good"}
    assert store.tasks == {}
    assert "Skipping an unreadable file record in the index: f-bad" in caplog.text
    assert "Skipping an unreadable task record in the index: t-bad" in caplog.text
