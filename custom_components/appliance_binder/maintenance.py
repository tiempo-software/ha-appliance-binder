"""Maintenance services and the shipped blueprint.

Services take a device (an appliance) and a task name, so automations and
voice assistants can log work without knowing task ids. The panel and the
button entities use the WebSocket commands and the runtime directly.
"""

from __future__ import annotations

from datetime import date
import logging
from pathlib import Path
import shutil

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
import probatio

from .const import (
    ATTR_DONE_ON,
    ATTR_INTERVAL_DAYS,
    ATTR_LAST_DONE,
    ATTR_NOTE,
    ATTR_TASK,
    BLUEPRINT_NAME,
    DOMAIN,
    SERVICE_ADD_TASK,
    SERVICE_LOG_MAINTENANCE,
    SERVICE_REMOVE_TASK,
    TASK_MAX_INTERVAL_DAYS,
)
from .runtime import BinderRuntime, get_runtime

_LOGGER = logging.getLogger(__name__)

_DEVICE_IDS = probatio.All(cv.ensure_list, [cv.string])
_TASK_NAME = probatio.All(cv.string, probatio.Length(min=1, max=200))

LOG_SCHEMA = probatio.Schema(
    {
        probatio.Required("device_id"): _DEVICE_IDS,
        probatio.Required(ATTR_TASK): _TASK_NAME,
        probatio.Optional(ATTR_DONE_ON): cv.date,
        probatio.Optional(ATTR_NOTE): cv.string,
    }
)
ADD_SCHEMA = probatio.Schema(
    {
        probatio.Required("device_id"): _DEVICE_IDS,
        probatio.Required(ATTR_TASK): _TASK_NAME,
        probatio.Required(ATTR_INTERVAL_DAYS): probatio.All(
            cv.positive_int, probatio.Range(min=1, max=TASK_MAX_INTERVAL_DAYS)
        ),
        probatio.Optional(ATTR_LAST_DONE): cv.date,
    }
)
REMOVE_SCHEMA = probatio.Schema(
    {
        probatio.Required("device_id"): _DEVICE_IDS,
        probatio.Required(ATTR_TASK): _TASK_NAME,
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the maintenance services. Called once from async_setup."""
    hass.services.async_register(
        DOMAIN, SERVICE_LOG_MAINTENANCE, _log_maintenance, schema=LOG_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_ADD_TASK, _add_task, schema=ADD_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_REMOVE_TASK, _remove_task, schema=REMOVE_SCHEMA
    )


async def _prepare(call: ServiceCall) -> tuple[BinderRuntime, list[str]]:
    """Resolve the runtime, check permissions, map device ids to appliances."""
    runtime = get_runtime(call.hass)
    if runtime is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    await runtime.async_check_context(call.hass, call.context)
    registry = dr.async_get(call.hass)
    appliance_ids: list[str] = []
    for device_id in call.data["device_id"]:
        device = registry.async_get(device_id)
        appliance_id = _appliance_id_of(device)
        if appliance_id is None or runtime.appliance(appliance_id) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_device",
                translation_placeholders={"device_id": device_id},
            )
        appliance_ids.append(appliance_id)
    return runtime, appliance_ids


def _appliance_id_of(device: dr.AnyDeviceEntry | None) -> str | None:
    """Return the appliance id behind a device; None for the binder device."""
    if not isinstance(device, dr.DeviceEntry) or device.entry_type is not None:
        return None
    for domain, identifier in device.identifiers:
        if domain == DOMAIN:
            return identifier
    return None


async def _log_maintenance(call: ServiceCall) -> None:
    runtime, appliance_ids = await _prepare(call)
    done_on: date | None = call.data.get(ATTR_DONE_ON)
    for appliance_id in appliance_ids:
        task = runtime.task_by_name(appliance_id, call.data[ATTR_TASK])
        await runtime.async_log_task(
            call.hass, task.task_id, done_on, call.data.get(ATTR_NOTE)
        )


async def _add_task(call: ServiceCall) -> None:
    runtime, appliance_ids = await _prepare(call)
    for appliance_id in appliance_ids:
        await runtime.async_add_task(
            call.hass,
            appliance_id,
            call.data[ATTR_TASK],
            call.data[ATTR_INTERVAL_DAYS],
            last_done=call.data.get(ATTR_LAST_DONE),
        )


async def _remove_task(call: ServiceCall) -> None:
    runtime, appliance_ids = await _prepare(call)
    for appliance_id in appliance_ids:
        task = runtime.task_by_name(appliance_id, call.data[ATTR_TASK])
        await runtime.async_remove_task(call.hass, task.task_id)


# ---------------------------------------------------------------------------
# Blueprint


def blueprint_source() -> Path:
    """Return the path of the blueprint shipped inside the integration."""
    return Path(__file__).parent / "blueprints" / BLUEPRINT_NAME


def blueprint_destination(hass: HomeAssistant) -> Path:
    """Where Home Assistant looks for automation blueprints of this domain."""
    return Path(hass.config.path("blueprints", "automation", DOMAIN, BLUEPRINT_NAME))


async def async_install_blueprint(hass: HomeAssistant) -> bool:
    """Copy the notification blueprint into the config folder once.

    Home Assistant only installs its own blueprints by itself. The copy is
    skipped when a file is already there, so edits by the user are kept.
    Returns whether a copy was made.
    """
    src = blueprint_source()
    dst = blueprint_destination(hass)

    def _copy() -> bool:
        if dst.exists():
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return True

    try:
        copied: bool = await hass.async_add_executor_job(_copy)
    except OSError as err:
        _LOGGER.warning("Could not install the maintenance blueprint: %s", err)
        return False
    if copied:
        _LOGGER.info("Installed the maintenance notification blueprint at %s", dst)
    return copied


__all__: list[str] = ["async_install_blueprint", "async_setup_services"]
