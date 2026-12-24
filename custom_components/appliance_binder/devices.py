"""Devices for appliances, kept in step with the subentries while the entry runs.

Adding, editing or deleting an appliance changes a subentry. Instead of
reloading the whole entry, which would make every entity of every appliance
unavailable for a moment, the change is applied here: the device is created,
updated or left to Home Assistant to remove, the platforms add entities for a
new appliance, and the files and notifications of a deleted one go.

The device registry is the source of truth for an appliance's area. The
subentry mirrors it so the Settings form and the panel show the same area.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import (
    DeviceEntry,
    DeviceEntryType,
    DeviceInfo,
    EventDeviceRegistryUpdatedData,
)
from homeassistant.helpers.typing import Undefined

from .const import CONF_AREA, DOMAIN, PANEL_URL_PATH
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, ApplianceChanges, BinderRuntime

_LOGGER = logging.getLogger(__name__)


@callback
def appliance_id_of(device: DeviceEntry) -> str | None:
    """Return the appliance id a device was registered under, if any."""
    for domain, identifier in device.identifiers:
        if domain == DOMAIN:
            return identifier
    return None


@callback
def appliance_device_info(
    hass: HomeAssistant, runtime: BinderRuntime, appliance: Appliance
) -> DeviceInfo:
    """Device info for an appliance, with unset fields left undefined."""
    info = DeviceInfo(
        identifiers={(DOMAIN, appliance.appliance_id)},
        name=appliance.name,
        configuration_url=f"homeassistant://{PANEL_URL_PATH}/{appliance.appliance_id}",
    )
    if appliance.manufacturer:
        info.manufacturer = appliance.manufacturer
    if appliance.model:
        info.model = appliance.model
    if appliance.model_id:
        info.model_id = appliance.model_id
    if appliance.serial_number:
        info.serial_number = appliance.serial_number
    if (area_name := runtime.area_name(hass, appliance)) is not None:
        info.suggested_area = area_name
    return info


@callback
def async_register_devices(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry, runtime: BinderRuntime
) -> None:
    """Create the binder service device and one device per appliance at setup.

    Home Assistant applies the suggested area only when it creates a device,
    so an existing device keeps the area it has. When it was moved while the
    binder was not running, the subentry takes the device's area here.
    """
    dev_reg = dr.async_get(hass)
    dev_reg.async_get_or_create_from_info(
        config_entry_id=entry.entry_id,
        device_info=DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Appliance Binder",
            manufacturer="Appliance Binder",
            model="Binder",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"homeassistant://{PANEL_URL_PATH}",
        ),
    )
    mirrored = False
    for appliance in list(runtime.appliances.values()):
        subentry = runtime.subentry_for(appliance.appliance_id)
        if subentry is None:
            continue
        device = dev_reg.async_get_or_create_from_info(
            config_entry_id=entry.entry_id,
            config_subentry_id=subentry.subentry_id,
            device_info=appliance_device_info(hass, runtime, appliance),
        )
        mirrored |= _mirror_area(hass, entry, subentry, device)
    if mirrored:
        runtime.refresh()


async def async_apply_appliance_changes(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry, runtime: BinderRuntime
) -> ApplianceChanges:
    """Bring devices, entities, files and notifications in step with the subentries.

    Safe to call more than once for the same change. Removing a subentry
    also fires the entry's update listener, so this often runs twice for one
    change: the second call waits for the first and then finds nothing to do.
    Home Assistant itself removes the device and entities of a removed
    subentry.
    """
    async with runtime.apply_lock:
        changes = runtime.sync_appliances()
        if not changes:
            return changes
        for appliance_id in changes.removed:
            count = await runtime.async_delete_appliance_files(hass, appliance_id)
            _LOGGER.info("Deleted appliance %s and its %d file(s)", appliance_id, count)
        for appliance_id in changes.added:
            appliance = runtime.appliance(appliance_id)
            if appliance is not None:
                _create_device(hass, entry, runtime, appliance)
        for appliance_id, previous in changes.changed.items():
            appliance = runtime.appliance(appliance_id)
            if appliance is not None:
                _update_device(hass, entry, runtime, appliance, previous)
        runtime.notify_appliances(hass, changes)
        return changes


@callback
def async_setup_area_sync(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry, runtime: BinderRuntime
) -> CALLBACK_TYPE:
    """Copy a device's area into its subentry when it is moved on the device page."""

    @callback
    def _area_changed(data: EventDeviceRegistryUpdatedData) -> bool:
        if data["action"] != "update":
            return False
        return "area_id" in data["changes"]

    @callback
    def _on_device_updated(event: Event[EventDeviceRegistryUpdatedData]) -> None:
        device = dr.async_get(hass).async_get(event.data["device_id"])
        if (
            not isinstance(device, DeviceEntry)
            or device.config_entry_id != entry.entry_id
        ):
            return
        appliance_id = appliance_id_of(device)
        subentry = runtime.subentry_for(appliance_id) if appliance_id else None
        if subentry is not None:
            _mirror_area(hass, entry, subentry, device)

    return hass.bus.async_listen(
        dr.EVENT_DEVICE_REGISTRY_UPDATED, _on_device_updated, event_filter=_area_changed
    )


@callback
def _create_device(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    runtime: BinderRuntime,
    appliance: Appliance,
) -> None:
    dr.async_get(hass).async_get_or_create_from_info(
        config_entry_id=entry.entry_id,
        config_subentry_id=appliance.subentry_id,
        device_info=appliance_device_info(hass, runtime, appliance),
    )


@callback
def _update_device(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    runtime: BinderRuntime,
    appliance: Appliance,
    previous: Appliance,
) -> None:
    """Write edited details to the device. The area moves only when it was edited."""
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device(identifiers={(DOMAIN, appliance.appliance_id)})
    if device is None:
        _create_device(hass, entry, runtime, appliance)
        return
    dev_reg.async_update_device(
        device.id,
        name=appliance.name,
        manufacturer=appliance.manufacturer,
        model=appliance.model,
        model_id=appliance.model_id,
        serial_number=appliance.serial_number,
        area_id=(
            appliance.area_id if appliance.area_id != previous.area_id else Undefined
        ),
    )


@callback
def _mirror_area(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    subentry: ConfigSubentry,
    device: DeviceEntry,
) -> bool:
    """Copy the device's area into the subentry. Returns whether it differed."""
    if (subentry.data.get(CONF_AREA) or None) == device.area_id:
        return False
    data = {key: value for key, value in subentry.data.items() if key != CONF_AREA}
    if device.area_id:
        data[CONF_AREA] = device.area_id
    return hass.config_entries.async_update_subentry(entry, subentry, data=data)
