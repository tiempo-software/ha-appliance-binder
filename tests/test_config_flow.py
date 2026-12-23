"""Config, options and subentry flows."""

from collections.abc import Callable
from pathlib import Path
import uuid

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.const import (
    CONF_APPLIANCE_ID,
    CONF_CATEGORY,
    CONF_MANUAL_UPLOAD,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_NAME,
    CONF_PHOTO_UPLOAD,
    CONF_PURCHASE_DATE,
    CONF_PURCHASE_PRICE,
    CONF_SERIAL_NUMBER,
    CONF_WARRANTY_END,
    CONF_WARRANTY_MONTHS,
    CONF_WEBSITE,
    DOMAIN,
    OPT_ADMIN_ONLY_WRITES,
    OPT_STORAGE_DIR,
    SUBENTRY_TYPE_APPLIANCE,
)

from .conftest import MINIMAL_PDF, get_device


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Appliance Binder"
    assert result["data"] == {}


async def test_single_instance(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_add_appliance_with_uploads(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    fake_uploads: Callable[[str, bytes], str],
    jpeg_bytes: bytes,
) -> None:
    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    manual = fake_uploads("Oven manual.pdf", MINIMAL_PDF)
    photo = fake_uploads("oven.jpg", jpeg_bytes)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "  Oven ",
            CONF_CATEGORY: "oven",
            CONF_MANUFACTURER: "Miele",
            CONF_MODEL: "H 7260 BP",
            CONF_SERIAL_NUMBER: "OV-1",
            CONF_PURCHASE_DATE: "2025-01-15",
            CONF_PURCHASE_PRICE: 2999.999,
            CONF_WARRANTY_MONTHS: 12.0,
            CONF_MANUAL_UPLOAD: manual,
            CONF_PHOTO_UPLOAD: photo,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Oven"
    data = result["data"]
    assert data[CONF_NAME] == "Oven"
    assert data[CONF_WARRANTY_MONTHS] == 12
    assert data[CONF_PURCHASE_PRICE] == 3000.0
    assert CONF_MANUAL_UPLOAD not in data
    appliance_id = data[CONF_APPLIANCE_ID]
    await hass.async_block_till_done()

    # The new subentry was applied in place: device and files exist.
    device = get_device(hass, setup_entry, appliance_id)
    assert device is not None
    assert device.manufacturer == "Miele"
    assert device.serial_number == "OV-1"
    runtime = setup_entry.runtime_data
    appliance = runtime.appliance(appliance_id)
    assert appliance is not None
    assert [f.kind for f in appliance.files] == ["document", "photo"]
    assert appliance.documents[0].original_name == "Oven manual.pdf"
    assert appliance.documents[0].document_type == "manual"
    for stored in appliance.files:
        assert fs.file_path(runtime.root, stored).is_file()
    assert hass.states.get("sensor.oven_warranty_end").state == "2026-01-15"


async def test_add_appliance_rejects_bad_upload(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    fake_uploads: Callable[[str, bytes], str],
) -> None:
    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    bad = fake_uploads("manual.pdf", b"<html>not a pdf</html>")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Fridge", CONF_CATEGORY: "refrigerator", CONF_MANUAL_UPLOAD: bad},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_MANUAL_UPLOAD: "unsupported_file_type"}

    # Expired upload id.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Fridge",
            CONF_CATEGORY: "refrigerator",
            CONF_MANUAL_UPLOAD: uuid.uuid4().hex,
        },
    )
    await hass.async_block_till_done()
    assert result["errors"] == {CONF_MANUAL_UPLOAD: "upload_missing"}

    # Fix it and finish.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Fridge", CONF_CATEGORY: "refrigerator"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_add_appliance_date_validation(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Dryer",
            CONF_CATEGORY: "dryer",
            CONF_PURCHASE_DATE: "2025-05-01",
            CONF_WARRANTY_END: "2025-04-01",
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_WARRANTY_END: "warranty_end_before_purchase"}


async def test_add_appliance_website_validation(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Dryer", CONF_CATEGORY: "dryer", CONF_WEBSITE: "javascript:x"},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_WEBSITE: "invalid_website"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Dryer", CONF_CATEGORY: "dryer", CONF_WEBSITE: "example.com"},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_WEBSITE] == "https://example.com"


async def test_add_appliance_typed_category(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """The Settings form takes a typed category and shows it again on edit."""
    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Blower", CONF_CATEGORY: "Y" * 61}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_CATEGORY: "invalid_category"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Blower", CONF_CATEGORY: "Snow Blower"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # "Snow blower" is built in now, so the typed name maps to its key.
    assert result["data"][CONF_CATEGORY] == "snow_blower"

    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Tub", CONF_CATEGORY: "Hot tub"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CATEGORY] == "Hot tub"

    subentry_id = next(
        s.subentry_id for s in setup_entry.subentries.values() if s.title == "Tub"
    )
    result = await setup_entry.start_subentry_reconfigure_flow(hass, subentry_id)
    assert result["type"] is FlowResultType.FORM
    suggested = {
        str(key): key.description.get("suggested_value")
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested[CONF_CATEGORY] == "Hot tub"


async def test_add_appliance_entry_not_loaded(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.subentries.async_init(
        (config_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_loaded"


async def test_reconfigure_appliance(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    fake_uploads: Callable[[str, bytes], str],
) -> None:
    result = await setup_entry.start_subentry_reconfigure_flow(hass, "sub_dishwasher")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    receipt = fake_uploads("receipt.pdf", MINIMAL_PDF)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Dishwasher",
            CONF_CATEGORY: "dishwasher",
            CONF_MANUFACTURER: "Bosch",
            CONF_MODEL: "SHPM88Z75N",
            CONF_SERIAL_NUMBER: "SN-99999",
            CONF_PURCHASE_DATE: "2024-03-12",
            CONF_WARRANTY_MONTHS: 36,
            CONF_MANUAL_UPLOAD: receipt,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    subentry = setup_entry.subentries["sub_dishwasher"]
    assert subentry.data[CONF_SERIAL_NUMBER] == "SN-99999"
    assert subentry.data[CONF_APPLIANCE_ID] == "01JFAKEAPPLIANCE0000000001"
    device = get_device(hass, setup_entry, "01JFAKEAPPLIANCE0000000001")
    assert device is not None
    assert device.serial_number == "SN-99999"
    assert hass.states.get("sensor.dishwasher_warranty_end").state == "2027-03-12"
    appliance = setup_entry.runtime_data.appliance("01JFAKEAPPLIANCE0000000001")
    assert appliance is not None
    assert len(appliance.documents) == 1


async def test_options_flow(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tmp_path: Path
) -> None:
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    # Outside the allowed roots.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {OPT_STORAGE_DIR: "/etc", OPT_ADMIN_ONLY_WRITES: True}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {OPT_STORAGE_DIR: "invalid_storage_dir"}

    # Inside the media dir but missing: not created for the user.
    media = Path(hass.config.media_dirs["local"])
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {OPT_STORAGE_DIR: str(media / "nas_binder"), OPT_ADMIN_ONLY_WRITES: True},
    )
    assert result["errors"] == {OPT_STORAGE_DIR: "storage_dir_missing"}

    (media / "nas_binder").mkdir(parents=True)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {OPT_STORAGE_DIR: str(media / "nas_binder"), OPT_ADMIN_ONLY_WRITES: True},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert setup_entry.options[OPT_STORAGE_DIR] == str((media / "nas_binder").resolve())
    assert setup_entry.options[OPT_ADMIN_ONLY_WRITES] is True
    assert setup_entry.runtime_data.root == (media / "nas_binder").resolve()
    assert setup_entry.runtime_data.is_default_root is False

    # Clearing the field goes back to the default.
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {OPT_STORAGE_DIR: "", OPT_ADMIN_ONLY_WRITES: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert OPT_STORAGE_DIR not in setup_entry.options
    assert setup_entry.runtime_data.is_default_root is True


@pytest.mark.parametrize("value", [0, 0.0])
async def test_zero_warranty_months_dropped(
    hass: HomeAssistant, setup_entry: MockConfigEntry, value: float
) -> None:
    result = await hass.config_entries.subentries.async_init(
        (setup_entry.entry_id, SUBENTRY_TYPE_APPLIANCE),
        context={"source": config_entries.SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Kettle", CONF_CATEGORY: "other", CONF_WARRANTY_MONTHS: value},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_WARRANTY_MONTHS not in result["data"]
