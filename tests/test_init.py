"""Setup, devices, entities, removal."""

from datetime import date, timedelta
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.components.date import DOMAIN as DATE_DOMAIN, SERVICE_SET_VALUE
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications as get_notifications,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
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
    CONF_AREA,
    CONF_PURCHASE_DATE,
    CONF_RETAILER,
    CONF_WARRANTY_END,
    DOMAIN,
    OPT_ADMIN_ONLY_WRITES,
    OPT_STORAGE_DIR,
    STORAGE_SUBDIR,
)
from custom_components.appliance_binder.devices import async_apply_appliance_changes

from .conftest import DISHWASHER_ID, FURNACE_ID, MINIMAL_PDF, get_device


def _notifications(hass: HomeAssistant) -> dict:
    return {
        k: v
        for k, v in get_notifications(hass).items()
        if k.startswith("appliance_binder")
    }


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


async def test_dates_follow_the_local_day_not_utc(
    hass: HomeAssistant, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """At 23:30 Pacific on the warranty's last day it is still under warranty."""
    # 2026-03-13 06:30 UTC is 2026-03-12 23:30 in the test zone (US/Pacific,
    # on daylight time since 8 March).
    freezer.move_to("2026-03-13 06:30:00+00:00")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dishwasher_warranty_days_left").state == "0"
    assert hass.states.get("binary_sensor.dishwasher_under_warranty").state == STATE_ON

    runtime = config_entry.runtime_data
    task = await runtime.async_add_task(
        hass, FURNACE_ID, "Replace filter", 90, last_done=date(2025, 12, 12)
    )
    await hass.async_block_till_done()
    # Due 2026-03-12, the local day: due today, not overdue by one.
    assert task.days_until_due() == 0
    assert hass.states.get("sensor.appliance_binder_maintenance_due").state == "1"

    # The local midnight tick (07:00 UTC) moves both on by a day.
    freezer.move_to("2026-03-13 07:00:02+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dishwasher_warranty_days_left").state == "-1"
    assert hass.states.get("binary_sensor.dishwasher_under_warranty").state == STATE_OFF
    assert task.days_until_due() == -1


async def test_warranty_calendar(
    hass: HomeAssistant, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-02-20 12:00:00+00:00")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    cal = "calendar.appliance_binder_warranties"

    # The dishwasher's warranty (24 months from 2024-03-12) is the next event.
    state = hass.states.get(cal)
    assert state.state == STATE_OFF
    assert state.attributes["message"] == "Dishwasher: warranty ends"
    assert state.attributes["start_time"] == "2026-03-12 00:00:00"
    assert state.attributes["all_day"] is True
    assert state.attributes["location"] == f"/appliance-binder/{DISHWASHER_ID}"
    assert state.attributes["description"] == (
        "Purchased 2024-03-12. 24 months of warranty."
    )

    # On the day itself the calendar is on; afterwards there is nothing ahead,
    # but the past end still comes back from a range query.
    freezer.move_to("2026-03-12 12:00:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(cal).state == STATE_ON
    freezer.move_to("2026-03-20 12:00:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(cal).state == STATE_OFF
    assert "message" not in hass.states.get(cal).attributes
    calendar = hass.data["entity_components"]["calendar"].get_entity(cal)
    events = await calendar.async_get_events(
        hass, dt_util.now() - timedelta(days=30), dt_util.now()
    )
    assert [(e.start.isoformat(), e.summary) for e in events] == [
        ("2026-03-12", "Dishwasher: warranty ends")
    ]

    # Giving the furnace an explicit end date puts it on the calendar at once.
    runtime = config_entry.runtime_data
    subentry = runtime.subentry_for(FURNACE_ID)
    hass.config_entries.async_update_subentry(
        config_entry,
        subentry,
        data={
            **subentry.data,
            CONF_PURCHASE_DATE: "2025-06-01",
            CONF_RETAILER: "Home Depot",
            CONF_WARRANTY_END: "2027-06-01",
        },
    )
    await async_apply_appliance_changes(hass, config_entry, runtime)
    await hass.async_block_till_done()
    state = hass.states.get(cal)
    assert state.attributes["message"] == "Furnace: warranty ends"
    assert state.attributes["start_time"] == "2027-06-01 00:00:00"
    assert state.attributes["description"] == "Purchased 2025-06-01 from Home Depot."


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
    runtime = setup_entry.runtime_data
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
    # Applied in place: no reload, and the other appliance was never touched.
    assert setup_entry.runtime_data is runtime
    assert runtime.appliance(FURNACE_ID).purchase_date.isoformat() == "2020-06-01"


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

    # A repair issue names the folder, and goes once the folder is back.
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "storage_unavailable")
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert issue.translation_placeholders == {"path": str(media / "not_mounted")}
    (media / "not_mounted").mkdir(parents=True)
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert ir.async_get(hass).async_get_issue(DOMAIN, "storage_unavailable") is None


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
    store = FileStore(hass, config_entry.entry_id)
    await store.async_load()

    # An old orphan, left by a form that was abandoned long ago.
    old_id = "01JFAKEAPPLIANCE0000000999"
    src = root / fs.TMP_DIRNAME / "o.bin"
    src.write_bytes(MINIMAL_PDF)
    old = fs.ingest_file(root, old_id, src, "old.pdf", "manual")
    old.uploaded_at = "2026-01-01T00:00:00+00:00"
    await store.async_add(old)
    # A fresh one: a Settings form may still be open on it.
    new_id = "01JFAKEAPPLIANCE0000000998"
    src.write_bytes(MINIMAL_PDF)
    new = fs.ingest_file(root, new_id, src, "new.pdf", "manual")
    await store.async_add(new)

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert not fs.appliance_dir(root, old_id).exists()
    assert config_entry.runtime_data.store.get(old.file_id) is None
    assert fs.file_path(root, new).is_file()
    assert config_entry.runtime_data.store.get(new.file_id) is not None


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


async def _delete_from_device_page(
    hass: HomeAssistant, entry: MockConfigEntry, device: dr.DeviceEntry
) -> bool:
    """What Settings does when a device is deleted: ask, then remove the device."""
    from custom_components.appliance_binder import (  # noqa: PLC0415
        async_remove_config_entry_device,
    )

    allowed = await async_remove_config_entry_device(hass, entry, device)
    if allowed and dr.async_get(hass).async_get(device.id):
        dr.async_get(hass).async_remove_device(device.id)
    await hass.async_block_till_done()
    return allowed


async def test_delete_from_device_page_deletes_the_appliance(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    stored = await runtime.async_ingest_path(
        hass, FURNACE_ID, src, "Manual.pdf", "manual"
    )
    task = await runtime.async_add_task(
        hass, FURNACE_ID, "Replace filter", 90, last_done=date(2020, 1, 1)
    )
    await hass.async_block_till_done()
    assert hass.states.get("button.furnace_replace_filter_done") is not None
    assert len(_notifications(hass)) == 1
    device = get_device(hass, setup_entry, FURNACE_ID)

    assert await _delete_from_device_page(hass, setup_entry, device) is True

    assert "sub_furnace" not in setup_entry.subentries
    assert runtime.appliance(FURNACE_ID) is None
    assert runtime.store.get(stored.file_id) is None
    assert runtime.store.get_task(task.task_id) is None
    assert not fs.appliance_dir(runtime.root, FURNACE_ID).exists()
    assert get_device(hass, setup_entry, FURNACE_ID) is None
    assert hass.states.get("sensor.furnace_warranty_end") is None
    assert hass.states.get("button.furnace_replace_filter_done") is None
    assert not _notifications(hass)
    assert hass.states.get("sensor.appliance_binder_appliances").state == "1"
    # Applied in place, and a reload does not bring it back.
    assert setup_entry.runtime_data is runtime
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert get_device(hass, setup_entry, FURNACE_ID) is None
    assert setup_entry.runtime_data.appliance(FURNACE_ID) is None


async def test_delete_from_device_page_while_not_loaded(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    await runtime.async_ingest_path(hass, FURNACE_ID, src, "Manual.pdf", "manual")
    device = get_device(hass, setup_entry, FURNACE_ID)
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    await hass.async_block_till_done()

    assert await _delete_from_device_page(hass, setup_entry, device) is True
    assert "sub_furnace" not in setup_entry.subentries
    assert not fs.appliance_dir(runtime.root, FURNACE_ID).exists()

    assert await hass.config_entries.async_setup(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert setup_entry.runtime_data.appliance(FURNACE_ID) is None
    assert get_device(hass, setup_entry, FURNACE_ID) is None


async def test_binder_device_cannot_be_deleted(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    binder = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, setup_entry.entry_id), setup_entry.entry_id
    )
    assert await _delete_from_device_page(hass, setup_entry, binder) is False
    assert dr.async_get(hass).async_get(binder.id) is not None
    assert len(setup_entry.subentries) == 2


async def test_area_edit_moves_the_device(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    registry = ar.async_get(hass)
    registry.async_get_or_create("Basement")
    garage = registry.async_get_or_create("Garage")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert get_device(hass, config_entry, FURNACE_ID).area_id == "basement"

    subentry = config_entry.subentries["sub_furnace"]
    hass.config_entries.async_update_subentry(
        config_entry, subentry, data={**subentry.data, CONF_AREA: garage.id}
    )
    await hass.async_block_till_done()
    assert get_device(hass, config_entry, FURNACE_ID).area_id == garage.id
    assert config_entry.runtime_data.appliance(FURNACE_ID).area_id == garage.id

    # Clearing the field clears the device's area too.
    subentry = config_entry.subentries["sub_furnace"]
    data = {k: v for k, v in subentry.data.items() if k != CONF_AREA}
    hass.config_entries.async_update_subentry(config_entry, subentry, data=data)
    await hass.async_block_till_done()
    assert get_device(hass, config_entry, FURNACE_ID).area_id is None


async def test_device_move_is_mirrored_in_the_binder(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    registry = ar.async_get(hass)
    registry.async_get_or_create("Basement")
    garage = registry.async_get_or_create("Garage")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    device = get_device(hass, config_entry, FURNACE_ID)
    events = []
    hass.bus.async_listen(f"{DOMAIN}_updated", events.append)

    # Moved from the device page while running.
    dr.async_get(hass).async_update_device(device.id, area_id=garage.id)
    await hass.async_block_till_done()
    assert config_entry.subentries["sub_furnace"].data[CONF_AREA] == garage.id
    assert config_entry.runtime_data.appliance(FURNACE_ID).area_id == garage.id
    assert events, "the panel was not told to refresh"
    assert get_device(hass, config_entry, FURNACE_ID).area_id == garage.id

    # Moved while the binder was not running: picked up at setup.
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    dr.async_get(hass).async_update_device(device.id, area_id="basement")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.subentries["sub_furnace"].data[CONF_AREA] == "basement"
    assert config_entry.runtime_data.appliance(FURNACE_ID).area_id == "basement"
    assert get_device(hass, config_entry, FURNACE_ID).area_id == "basement"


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
