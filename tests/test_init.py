"""Setup, devices, entities, removal."""

from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.components.date import DOMAIN as DATE_DOMAIN, SERVICE_SET_VALUE
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.const import (
    CONF_PURCHASE_DATE,
    DOMAIN,
    OPT_ADMIN_ONLY_WRITES,
    OPT_STORAGE_DIR,
    STORAGE_SUBDIR,
)

from .conftest import DISHWASHER_ID, FURNACE_ID, MINIMAL_PDF, get_device


async def test_setup_creates_devices_and_entities(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    assert setup_entry.state is ConfigEntryState.LOADED
    dev_reg = dr.async_get(hass)

    binder = dev_reg.async_get_device_by_identifier(
        (DOMAIN, setup_entry.entry_id), setup_entry.entry_id
    )
    assert binder is not None
    assert binder.entry_type is dr.DeviceEntryType.SERVICE

    dishwasher = get_device(hass, setup_entry, DISHWASHER_ID)
    assert dishwasher is not None
    assert dishwasher.name == "Dishwasher"
    assert dishwasher.manufacturer == "Bosch"
    assert dishwasher.model == "SHPM88Z75N"
    assert dishwasher.serial_number == "SN-12345"
    assert dishwasher.config_entry_id == setup_entry.entry_id
    assert dishwasher.config_subentry_id == "sub_dishwasher"
    assert (
        str(dishwasher.configuration_url)
        == f"homeassistant://appliance-binder/{DISHWASHER_ID}"
    )

    # Entities exist, have unique ids and are tied to the subentry.
    ent_reg = er.async_get(hass)
    for entity_id, expected_unique in [
        ("sensor.dishwasher_warranty_end", f"{DISHWASHER_ID}_warranty_end"),
        ("sensor.dishwasher_warranty_days_left", f"{DISHWASHER_ID}_warranty_days_left"),
        ("binary_sensor.dishwasher_under_warranty", f"{DISHWASHER_ID}_under_warranty"),
        ("date.dishwasher_purchase_date", f"{DISHWASHER_ID}_purchase_date"),
        ("image.dishwasher_photo", f"{DISHWASHER_ID}_photo"),
    ]:
        entry = ent_reg.async_get(entity_id)
        assert entry is not None, entity_id
        assert entry.unique_id == expected_unique
        assert entry.config_subentry_id == "sub_dishwasher"
        assert entry.device_id == dishwasher.id

    days_left = ent_reg.async_get("sensor.dishwasher_warranty_days_left")
    assert days_left.entity_category is er.EntityCategory.DIAGNOSTIC
    purchase = ent_reg.async_get("date.dishwasher_purchase_date")
    assert purchase.entity_category is er.EntityCategory.CONFIG

    assert hass.states.get("sensor.appliance_binder_appliances").state == "2"


async def test_warranty_states(
    hass: HomeAssistant, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-02-20 12:00:00+00:00")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    soon = "sensor.appliance_binder_warranties_ending_within_30_days"

    assert hass.states.get("sensor.dishwasher_warranty_end").state == "2026-03-12"
    assert hass.states.get("sensor.dishwasher_warranty_days_left").state == "20"
    assert hass.states.get("binary_sensor.dishwasher_under_warranty").state == STATE_ON
    assert hass.states.get(soon).state == "1"
    assert hass.states.get(soon).attributes["appliances"] == ["Dishwasher"]

    # The furnace has no warranty data.
    assert hass.states.get("sensor.furnace_warranty_end").state == STATE_UNKNOWN
    assert (
        hass.states.get("binary_sensor.furnace_under_warranty").state == STATE_UNKNOWN
    )

    # A month later, after the midnight tick, the warranty has run out.
    # (Test time zone is US/Pacific, so use midday UTC to be past local midnight.)
    freezer.move_to("2026-03-20 12:00:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dishwasher_warranty_days_left").state == "-8"
    assert hass.states.get("binary_sensor.dishwasher_under_warranty").state == STATE_OFF
    assert hass.states.get(soon).state == "0"


async def test_area_suggested_from_form(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    area = ar.async_get(hass).async_get_or_create("Basement")
    # The fixture stores area id "basement"; make the registry match.
    assert area.id == "basement"
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    furnace = get_device(hass, config_entry, FURNACE_ID)
    assert furnace is not None
    assert furnace.area_id == "basement"


async def test_set_purchase_date_respects_admin_only_option(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_admin_user: MockUser,
) -> None:
    # A normal (non-admin) user: Home Assistant itself lets them call entity
    # services, so the option has to be enforced by the entity.
    user = MockUser(groups=[hass.auth._store._groups[GROUP_ID_USER]]).add_to_hass(hass)
    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    call = {ATTR_ENTITY_ID: "date.furnace_purchase_date", "date": "2021-01-01"}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DATE_DOMAIN,
            SERVICE_SET_VALUE,
            call,
            blocking=True,
            context=Context(user_id=user.id),
        )
    assert (
        setup_entry.subentries["sub_furnace"].data.get(CONF_PURCHASE_DATE)
        != "2021-01-01"
    )

    await hass.services.async_call(
        DATE_DOMAIN,
        SERVICE_SET_VALUE,
        call,
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    await hass.async_block_till_done()
    assert (
        setup_entry.subentries["sub_furnace"].data[CONF_PURCHASE_DATE] == "2021-01-01"
    )


async def test_set_purchase_date(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    await hass.services.async_call(
        DATE_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: "date.furnace_purchase_date", "date": "2020-06-01"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert (
        setup_entry.subentries["sub_furnace"].data[CONF_PURCHASE_DATE] == "2020-06-01"
    )
    assert hass.states.get("date.furnace_purchase_date").state == "2020-06-01"


async def test_default_root_in_media_dir(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    assert runtime.root == Path(hass.config.media_dirs["local"]) / STORAGE_SUBDIR
    assert runtime.is_default_root
    assert runtime.root.is_dir()


async def test_custom_root_missing_retries(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    media = Path(hass.config.media_dirs["local"])
    hass.config_entries.async_update_entry(
        config_entry, options={OPT_STORAGE_DIR: str(media / "not_mounted")}
    )
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not (media / "not_mounted").exists()


async def test_remove_subentry_deletes_files_and_device(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    stored = await runtime.async_ingest_path(
        hass, DISHWASHER_ID, src, "Manual.pdf", "manual"
    )
    folder = fs.appliance_dir(runtime.root, DISHWASHER_ID)
    assert fs.file_path(runtime.root, stored).is_file()

    hass.config_entries.async_remove_subentry(setup_entry, "sub_dishwasher")
    await hass.async_block_till_done()

    assert get_device(hass, setup_entry, DISHWASHER_ID) is None
    assert hass.states.get("sensor.dishwasher_warranty_end") is None
    assert not folder.exists()
    assert setup_entry.runtime_data.store.get(stored.file_id) is None
    assert hass.states.get("sensor.appliance_binder_appliances").state == "1"


async def test_orphaned_files_removed_at_setup(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    from custom_components.appliance_binder.store import FileStore  # noqa: PLC0415

    root = fs.default_root(hass)
    (root / fs.TMP_DIRNAME).mkdir(parents=True)
    orphan_id = "01JFAKEAPPLIANCE0000000999"
    src = root / fs.TMP_DIRNAME / "o.bin"
    src.write_bytes(MINIMAL_PDF)
    stored = fs.ingest_file(root, orphan_id, src, "old.pdf", "manual")
    store = FileStore(hass, config_entry.entry_id)
    await store.async_load()
    await store.async_add(stored)

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert not fs.appliance_dir(root, orphan_id).exists()
    assert config_entry.runtime_data.store.get(stored.file_id) is None


async def test_unload_and_remove_entry(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    await runtime.async_ingest_path(hass, FURNACE_ID, src, "Manual.pdf", "manual")
    folder = fs.appliance_dir(runtime.root, FURNACE_ID)
    assert folder.is_dir()

    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert setup_entry.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("sensor.furnace_warranty_end").state == "unavailable"

    assert await hass.config_entries.async_remove(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert not folder.exists()
    assert not runtime.root.exists()


async def test_remove_device_allowed(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    from custom_components.appliance_binder import (  # noqa: PLC0415
        async_remove_config_entry_device,
    )

    device = get_device(hass, setup_entry, FURNACE_ID)
    assert device is not None
    assert await async_remove_config_entry_device(hass, setup_entry, device) is True


async def test_image_entity(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    jpeg_bytes: bytes,
    hass_client: ClientSessionGenerator,
) -> None:
    assert hass.states.get("image.dishwasher_photo").state == "unavailable"
    runtime = setup_entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "p.jpg"
    src.write_bytes(jpeg_bytes)
    stored = await runtime.async_ingest_path(
        hass, DISHWASHER_ID, src, "front.jpg", None
    )
    await hass.async_block_till_done()
    state = hass.states.get("image.dishwasher_photo")
    assert state.state != "unavailable"
    assert state.state == stored.uploaded_at

    client = await hass_client()
    response = await client.get(state.attributes["entity_picture"])
    assert response.status == 200
    assert response.content_type == "image/jpeg"
    body = await response.read()
    assert body[:3] == b"\xff\xd8\xff"


async def test_panel_survives_reload_and_goes_on_disable(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    from homeassistant.components.frontend import DATA_PANELS  # noqa: PLC0415
    from homeassistant.config_entries import ConfigEntryDisabler  # noqa: PLC0415

    assert "appliance-binder" in hass.data[DATA_PANELS]
    events = []
    hass.bus.async_listen("panels_updated", events.append)

    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert "appliance-binder" in hass.data[DATA_PANELS]
    # No panel removal during the reload: open browsers stay on the panel.
    assert events == []

    await hass.config_entries.async_set_disabled_by(
        setup_entry.entry_id, ConfigEntryDisabler.USER
    )
    await hass.async_block_till_done()
    assert "appliance-binder" not in hass.data[DATA_PANELS]

    await hass.config_entries.async_set_disabled_by(setup_entry.entry_id, None)
    await hass.async_block_till_done()
    assert "appliance-binder" in hass.data[DATA_PANELS]


async def test_card_module_is_loaded_on_every_page(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    from homeassistant.components.frontend import (  # noqa: PLC0415
        DATA_EXTRA_MODULE_URL,
    )

    urls = list(hass.data[DATA_EXTRA_MODULE_URL].urls)
    assert len(urls) == 1
    assert urls[0].startswith("/appliance_binder_static/appliance-binder-card.js?v=")


async def test_brand_images_are_served_from_the_integration(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """Home Assistant serves a custom integration's brand folder itself."""
    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    for name in ("icon.png", "icon@2x.png", "logo.png", "logo@2x.png", "dark_logo.png"):
        response = await client.get(f"/api/brands/integration/{DOMAIN}/{name}")
        assert response.status == 200, name
        assert response.content_type == "image/png"
        assert (await response.read()).startswith(b"\x89PNG")
