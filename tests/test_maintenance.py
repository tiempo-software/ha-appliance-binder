"""Maintenance tasks: sensors, buttons, calendar, services, notifications."""

from datetime import date, timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.calendar import DOMAIN as CALENDAR_DOMAIN
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications as get_notifications,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.appliance_binder import maintenance
from custom_components.appliance_binder.const import (
    DOMAIN,
    OPT_ADMIN_ONLY_WRITES,
    OPT_NOTIFY_WHEN_DUE,
    SERVICE_ADD_TASK,
    SERVICE_LOG_MAINTENANCE,
    SERVICE_REMOVE_TASK,
)
from custom_components.appliance_binder.models import MaintenanceTask
from custom_components.appliance_binder.runtime import TaskExistsError

from .conftest import DISHWASHER_ID, FURNACE_ID, get_device

NEXT = "sensor.furnace_next_maintenance"
DUE = "sensor.appliance_binder_maintenance_due"
CAL = "calendar.appliance_binder_maintenance"


def _notifications(hass: HomeAssistant) -> dict:
    return {
        k: v
        for k, v in get_notifications(hass).items()
        if k.startswith("appliance_binder")
    }


async def _call(ws, message: dict):
    await ws.send_json_auto_id(message)
    return await ws.receive_json()


# Model.


def test_task_dates() -> None:
    task = MaintenanceTask(
        task_id="t", appliance_id="a", name="Replace filter", interval_days=90
    )
    assert task.next_due is None
    assert task.days_until_due() is None
    assert task.is_due() is False
    task.last_done = "2026-10-01"
    assert task.next_due == date(2026, 12, 30)
    assert task.days_until_due(date(2026, 12, 23)) == 7
    assert task.is_due(date(2026, 12, 30)) is True
    assert task.days_until_due(date(2027, 1, 2)) == -3


# Runtime, sensors, button, calendar.


async def test_task_lifecycle_through_entities(
    hass: HomeAssistant, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-23 20:00:00+00:00")  # midday in the test time zone
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    runtime = config_entry.runtime_data

    assert hass.states.get(NEXT).state == STATE_UNKNOWN
    assert hass.states.get(DUE).state == "0"
    assert hass.states.get(CAL).state == "off"
    assert not [e for e in er.async_get(hass).entities.values() if e.domain == "button"]

    task = await runtime.async_add_task(
        hass, FURNACE_ID, "Replace filter", 90, last_done=date(2026, 10, 1)
    )
    await hass.async_block_till_done()

    # The plan's example: every 90 days, last done 2026-10-01, due 2026-12-30.
    state = hass.states.get(NEXT)
    assert state.state == "2026-12-30"
    assert state.attributes["task"] == "Replace filter"
    assert state.attributes["tasks"][0]["next_due"] == "2026-12-30"
    assert hass.states.get(DUE).state == "0"

    # A button appeared for the task, on the appliance's device and subentry.
    button_id = "button.furnace_replace_filter_done"
    entry = er.async_get(hass).async_get(button_id)
    assert entry is not None
    assert entry.unique_id == f"{FURNACE_ID}_task_{task.task_id}"
    assert entry.config_subentry_id == "sub_furnace"
    assert entry.device_id == get_device(hass, config_entry, FURNACE_ID).id
    assert hass.states.get(button_id).attributes["next_due"] == "2026-12-30"

    # The calendar carries the due date as an all-day event.
    cal = hass.states.get(CAL)
    assert cal.state == "off"
    assert cal.attributes["message"] == "Furnace: Replace filter"
    assert cal.attributes["start_time"] == "2026-12-30 00:00:00"
    assert cal.attributes["all_day"] is True
    assert cal.attributes["location"] == f"/appliance-binder/{FURNACE_ID}"
    assert not _notifications(hass)

    # On the due date the calendar is on, the counter and a notification show.
    freezer.move_to("2026-12-30 20:00:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(CAL).state == "on"
    assert hass.states.get(DUE).state == "1"
    assert hass.states.get(DUE).attributes["tasks"] == ["Furnace: Replace filter"]
    notes = _notifications(hass)
    assert len(notes) == 1
    note = next(iter(notes.values()))
    assert note["title"] == "Maintenance due"
    assert "Replace filter on Furnace is due today" in note["message"]
    assert (
        f"[Open in Appliance Binder](/appliance-binder/{FURNACE_ID})" in note["message"]
    )

    # Two days late: overdue wording, and the calendar still shows it today.
    freezer.move_to("2027-01-01 20:00:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert "was due 2 days ago" in next(iter(_notifications(hass).values()))["message"]
    assert hass.states.get(CAL).attributes["start_time"] == "2027-01-01 00:00:00"

    # Pressing the button logs today and moves everything forward 90 days.
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: button_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(NEXT).state == "2027-04-01"
    assert hass.states.get(DUE).state == "0"
    assert hass.states.get(CAL).state == "off"
    assert not _notifications(hass)
    stored = runtime.task(task.task_id)
    assert stored.last_done == "2027-01-01"
    assert stored.history[0]["done_on"] == "2027-01-01"

    # Range query returns the recurring occurrences.
    calendar = hass.data["entity_components"][CALENDAR_DOMAIN].get_entity(CAL)
    events = await calendar.async_get_events(
        hass,
        dt_util.now(),
        dt_util.now() + timedelta(days=200),
    )
    assert [e.start.isoformat() for e in events] == ["2027-04-01", "2027-06-30"]
    assert events[0].summary == "Furnace: Replace filter"
    assert events[0].description == "Every 90 days. Last done 2027-01-01."

    # Removing the task removes the button, its registry entry and the state.
    await runtime.async_remove_task(hass, task.task_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(button_id) is None
    assert hass.states.get(button_id) is None
    assert hass.states.get(NEXT).state == STATE_UNKNOWN

    # The store no longer has it either, and reloading keeps it gone.
    assert runtime.store.get_task(task.task_id) is None


async def test_rename_replaces_button(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    task = await runtime.async_add_task(hass, DISHWASHER_ID, "Clean filter", 30)
    await hass.async_block_till_done()
    assert hass.states.get("button.dishwasher_clean_filter_done") is not None

    await runtime.async_update_task(hass, task.task_id, name="Clean the filter")
    await hass.async_block_till_done()
    # Home Assistant restores the entity id of a re-added unique id, so the id
    # stays; the name and attributes follow the task.
    button = hass.states.get("button.dishwasher_clean_filter_done")
    assert button is not None
    assert button.attributes["friendly_name"] == "Dishwasher Clean the filter done"
    assert button.attributes["task"] == "Clean the filter"

    with pytest.raises(TaskExistsError):
        await runtime.async_add_task(hass, DISHWASHER_ID, "clean THE filter", 10)


async def test_notifications_go_with_the_appliance_and_the_entry(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    runtime = setup_entry.runtime_data
    await runtime.async_add_task(
        hass, FURNACE_ID, "Replace filter", 90, last_done=date(2020, 1, 1)
    )
    await runtime.async_add_task(
        hass, DISHWASHER_ID, "Clean filter", 30, last_done=date(2020, 1, 1)
    )
    await hass.async_block_till_done()
    assert len(_notifications(hass)) == 2

    # Deleted from the panel: its notification goes, the other stays.
    ws = await hass_ws_client(hass)
    msg = await _call(
        ws, {"type": "appliance_binder/appliances/delete", "appliance_id": FURNACE_ID}
    )
    assert msg["success"], msg
    await hass.async_block_till_done()
    notes = _notifications(hass)
    assert len(notes) == 1
    assert "Dishwasher" in next(iter(notes.values()))["message"]
    assert hass.states.get(DUE).state == "1"

    # The integration removed: nothing is left behind.
    assert await hass.config_entries.async_remove(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert not _notifications(hass)


async def test_tasks_survive_reload_and_go_with_appliance(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    task = await runtime.async_add_task(
        hass, FURNACE_ID, "Annual service", 365, last_done=date(2026, 6, 1)
    )
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    runtime = setup_entry.runtime_data
    assert runtime.task(task.task_id).name == "Annual service"
    assert hass.states.get(NEXT).state == "2027-06-01"
    assert hass.states.get("button.furnace_annual_service_done") is not None

    hass.config_entries.async_remove_subentry(setup_entry, "sub_furnace")
    await hass.async_block_till_done()
    assert setup_entry.runtime_data.store.get_task(task.task_id) is None
    assert hass.states.get("button.furnace_annual_service_done") is None


# Services.


async def test_services(
    hass: HomeAssistant, setup_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-23 20:00:00+00:00")
    device = get_device(hass, setup_entry, FURNACE_ID)
    await hass.services.async_call(
        DOMAIN,
        SERVICE_ADD_TASK,
        {
            "device_id": device.id,
            "task": "Replace filter",
            "interval_days": 90,
            "last_done": "2026-10-01",
        },
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(NEXT).state == "2026-12-30"

    await hass.services.async_call(
        DOMAIN,
        SERVICE_LOG_MAINTENANCE,
        {
            "device_id": [device.id],
            "task": "replace filter",
            "done_on": "2026-12-20",
            "note": "Used a MERV 11",
        },
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(NEXT).state == "2027-03-20"
    runtime = setup_entry.runtime_data
    task = runtime.appliance(FURNACE_ID).tasks[0]
    assert task.history[0] == {
        "done_on": "2026-12-20",
        "logged_at": dt_util.utcnow().isoformat(),
        "note": "Used a MERV 11",
    }

    # Unknown task: a translated validation error.
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_LOG_MAINTENANCE,
            {"device_id": device.id, "task": "Paint it"},
            blocking=True,
        )
    assert err.value.translation_key == "unknown_task"
    assert err.value.translation_placeholders == {
        "task": "Paint it",
        "appliance": "Furnace",
    }

    # The binder's own service device is not an appliance.
    binder = get_device(hass, setup_entry, setup_entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_REMOVE_TASK,
            {"device_id": binder.id, "task": "Replace filter"},
            blocking=True,
        )
    assert err.value.translation_key == "unknown_device"

    # Duplicate name.
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ADD_TASK,
            {"device_id": device.id, "task": "Replace Filter", "interval_days": 30},
            blocking=True,
        )
    assert err.value.translation_key == "task_exists"

    await hass.services.async_call(
        DOMAIN,
        SERVICE_REMOVE_TASK,
        {"device_id": device.id, "task": "Replace filter"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get(NEXT).state == STATE_UNKNOWN


async def test_services_respect_admin_only(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    from homeassistant.auth.const import GROUP_ID_USER  # noqa: PLC0415

    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    user = MockUser(groups=[hass.auth._store._groups[GROUP_ID_USER]]).add_to_hass(hass)
    device = get_device(hass, setup_entry, FURNACE_ID)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ADD_TASK,
            {"device_id": device.id, "task": "Replace filter", "interval_days": 90},
            blocking=True,
            context=Context(user_id=user.id),
        )
    assert err.value.translation_key == "not_allowed"

    # Automations (no user) are allowed.
    await hass.services.async_call(
        DOMAIN,
        SERVICE_ADD_TASK,
        {"device_id": device.id, "task": "Replace filter", "interval_days": 90},
        blocking=True,
    )
    await hass.async_block_till_done()
    button_id = "button.furnace_replace_filter_done"
    assert hass.states.get(button_id) is not None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            BUTTON_DOMAIN,
            SERVICE_PRESS,
            {ATTR_ENTITY_ID: button_id},
            blocking=True,
            context=Context(user_id=user.id),
        )


# WebSocket.


async def test_task_websocket_commands(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    ws = await hass_ws_client(hass)
    freezer.move_to("2026-12-23 20:00:00+00:00")

    msg = await _call(ws, {"type": "appliance_binder/config"})
    suggested = msg["result"]["suggested_tasks"]
    assert {"name": "Replace filter", "interval_days": 90} in suggested["furnace"]

    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/add",
            "appliance_id": FURNACE_ID,
            "name": "Replace filter",
            "interval_days": 90,
            "last_done": "2026-10-01",
        },
    )
    assert msg["success"], msg
    task = msg["result"]
    assert task["next_due"] == "2026-12-30"
    assert task["days_until_due"] == 7
    assert task["is_due"] is False

    msg = await _call(ws, {"type": "appliance_binder/appliances"})
    furnace = next(a for a in msg["result"] if a["appliance_id"] == FURNACE_ID)
    assert furnace["tasks"][0]["task_id"] == task["task_id"]

    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/add",
            "appliance_id": FURNACE_ID,
            "name": "replace filter",
            "interval_days": 30,
        },
    )
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_input"
    assert msg["error"]["message"].startswith(
        "Furnace already has a task named replace filter"
    )
    assert msg["error"]["translation_key"] == "task_exists"

    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/update",
            "task_id": task["task_id"],
            "interval_days": 60,
            "notes": "Size 16x25x1",
        },
    )
    assert msg["result"]["next_due"] == "2026-11-30"
    assert msg["result"]["notes"] == "Size 16x25x1"
    assert msg["result"]["is_due"] is True

    # Updating a task that does not exist, or to a name another task has.
    msg = await _call(
        ws, {"type": "appliance_binder/tasks/update", "task_id": "nope", "notes": "x"}
    )
    assert msg["error"]["code"] == "invalid_input"
    assert msg["error"]["translation_key"] == "unknown_task"
    other = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/add",
            "appliance_id": FURNACE_ID,
            "name": "Annual service",
            "interval_days": 365,
        },
    )
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/update",
            "task_id": other["result"]["task_id"],
            "name": "REPLACE FILTER",
        },
    )
    assert msg["error"]["code"] == "invalid_input"
    assert msg["error"]["translation_key"] == "task_exists"
    await _call(
        ws,
        {
            "type": "appliance_binder/tasks/remove",
            "task_id": other["result"]["task_id"],
        },
    )

    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/log",
            "task_id": task["task_id"],
            "note": "ok",
        },
    )
    assert msg["result"]["last_done"] == "2026-12-23"
    assert msg["result"]["next_due"] == "2027-02-21"
    assert msg["result"]["history"][0]["note"] == "ok"

    msg = await _call(
        ws, {"type": "appliance_binder/tasks/remove", "task_id": task["task_id"]}
    )
    assert msg["result"] == {"removed": task["task_id"]}
    msg = await _call(
        ws, {"type": "appliance_binder/tasks/remove", "task_id": task["task_id"]}
    )
    assert msg["error"]["code"] == "invalid_input"

    # Schema refusals.
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/add",
            "appliance_id": FURNACE_ID,
            "name": "X",
            "interval_days": 0,
        },
    )
    assert msg["error"]["code"] == "invalid_format"


async def test_task_commands_admin_only(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/tasks/add",
            "appliance_id": FURNACE_ID,
            "name": "X",
            "interval_days": 1,
        },
    )
    assert msg["error"]["code"] == "unauthorized"


# Notifications option and blueprint.


async def test_notifications_can_be_turned_off(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    runtime = setup_entry.runtime_data
    await runtime.async_add_task(
        hass, FURNACE_ID, "Replace filter", 90, last_done=date(2020, 1, 1)
    )
    await hass.async_block_till_done()
    assert len(_notifications(hass)) == 1

    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_NOTIFY_WHEN_DUE: False}
    )
    await hass.async_block_till_done()
    assert not _notifications(hass)
    assert hass.states.get(DUE).state == "1"


async def test_blueprint_installed_once(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    dst = maintenance.blueprint_destination(hass)
    assert not dst.exists()
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert dst.read_text() == maintenance.blueprint_source().read_text()

    # A user's edit is kept.
    dst.write_text("edited")
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert dst.read_text() == "edited"


async def test_blueprint_makes_a_valid_automation(hass: HomeAssistant) -> None:
    """The blueprint's trigger and action blocks hold up once instantiated.

    The trigger goes through Home Assistant's own validator. The action is a
    mobile_app device action; that integration cannot be imported in the
    test environment (its import chain needs a voice library), so the action
    is checked against the fields mobile_app's notify action takes.
    """
    from homeassistant.components.automation.config import (  # noqa: PLC0415
        AUTOMATION_BLUEPRINT_SCHEMA,
    )
    from homeassistant.components.blueprint.models import (  # noqa: PLC0415
        Blueprint,
        BlueprintInputs,
    )
    from homeassistant.helpers.trigger import (  # noqa: PLC0415
        async_validate_trigger_config,
    )
    from homeassistant.util import yaml  # noqa: PLC0415

    data = yaml.load_yaml(str(maintenance.blueprint_source()))
    blueprint = Blueprint(
        data, expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    assert set(blueprint.inputs) == {"calendar", "notify_device", "lead"}

    inputs = BlueprintInputs(
        blueprint,
        {
            "alias": "Furnace reminder",
            "use_blueprint": {
                "path": "appliance_binder/maintenance_due.yaml",
                "input": {"notify_device": "phone-device-id"},
            },
        },
    )
    inputs.validate()
    config = inputs.async_substitute()
    assert config["triggers"][0]["trigger"] == "calendar.event_started"
    assert config["triggers"][0]["options"]["offset"] == {
        "days": -6,
        "hours": -15,
        "minutes": 0,
        "seconds": 0,
    }
    # The automation schema maps the "trigger" key to the platform first.
    triggers = await async_validate_trigger_config(
        hass, cv.TRIGGER_SCHEMA(config["triggers"])
    )
    assert triggers[0]["target"]["entity_id"] == [
        "calendar.appliance_binder_maintenance"
    ]
    assert triggers[0]["options"]["offset"] == timedelta(days=-6, hours=-15)

    action = config["actions"][0]
    assert action["domain"] == "mobile_app"
    assert action["type"] == "notify"
    assert action["device_id"] == "phone-device-id"
    assert set(action) <= {
        "alias",
        "domain",
        "type",
        "device_id",
        "title",
        "message",
        "data",
    }
    assert "trigger.calendar_event.summary" in action["message"]
    assert action["data"]["url"] == "{{ trigger.calendar_event.location }}"
