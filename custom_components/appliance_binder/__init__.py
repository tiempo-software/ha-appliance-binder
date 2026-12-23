"""Appliance Binder: manuals, photos, warranty and maintenance for appliances.

Appliances without a network connection become Home Assistant devices, one per
config subentry, with their documents stored locally and served only to
logged-in users.
"""

from __future__ import annotations

from functools import partial
import hashlib
import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.device_registry import (
    DeviceEntry,
    DeviceEntryType,
    DeviceInfo,
)
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_loaded_integration

from . import files as fs, maintenance, websocket as ws
from .const import (
    DOMAIN,
    EVENT_UPDATED,
    PANEL_ELEMENT,
    PANEL_URL_PATH,
    STATIC_URL_PATH,
    SUBENTRY_TYPE_APPLIANCE,
)
from .due_notifications import async_setup_due_notifications
from .http import ArchiveView, ExportView, FileView, UploadView
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, BinderRuntime
from .store import FileStore

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.DATE,
    Platform.IMAGE,
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_DATA_SETUP_DONE = f"{DOMAIN}_setup_done"
# The module URL of the registered panel, so a reload keeps it in place.
_DATA_PANEL_URL = f"{DOMAIN}_panel_url"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the HTTP views, WebSocket commands and static files once."""
    if hass.data.get(_DATA_SETUP_DONE):
        return True
    hass.data[_DATA_SETUP_DONE] = True

    hass.http.register_view(FileView())
    hass.http.register_view(UploadView())
    hass.http.register_view(ArchiveView())
    hass.http.register_view(ExportView())

    for command in ws.COMMANDS:
        websocket_api.async_register_command(hass, command)
    maintenance.async_setup_services(hass)

    integration = async_get_loaded_integration(hass, DOMAIN)
    frontend_dir = integration.file_path / "frontend"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL_PATH, str(frontend_dir), cache_headers=True)]
    )
    # The dashboard card is loaded on every page, so it is a separate, small
    # module. Keyed on its content like the panel.
    card_url = await _async_versioned_url(
        hass, frontend_dir, "appliance-binder-card.js"
    )
    frontend.add_extra_js_url(hass, card_url)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> bool:
    """Set up the binder from a config entry."""
    root = fs.resolve_root(hass, entry.options)
    is_default_root = root == fs.default_root(hass)
    try:
        await hass.async_add_executor_job(
            partial(fs.ensure_root, root, create=is_default_root)
        )
    except fs.StorageUnavailableError as err:
        _LOGGER.warning("Storage folder %s is not available; will retry", root)
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="storage_unavailable",
            translation_placeholders={"path": str(root)},
        ) from err

    swept = await hass.async_add_executor_job(fs.sweep_temp, root)
    if swept:
        _LOGGER.info("Removed %d leftover upload temp file(s)", swept)

    store = FileStore(hass, entry.entry_id)
    await store.async_load()

    runtime = BinderRuntime(
        entry=entry, root=root, store=store, is_default_root=is_default_root
    )
    entry.runtime_data = runtime
    await runtime.async_remove_orphans(hass)
    runtime.refresh()
    await runtime.async_update_disk_free(hass)
    _LOGGER.debug(
        "Storing files in %s (%s) with %d appliance(s) and %d file(s)",
        root,
        "default location" if is_default_root else "custom location",
        len(runtime.appliances),
        len(store.files),
    )

    _register_devices(hass, entry, runtime)
    await _async_register_panel(hass, entry)
    await maintenance.async_install_blueprint(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_setup_due_notifications(hass, entry, runtime)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    # Appliance changes reload the entry. Tell open panels to fetch the new
    # list once the entry is marked loaded, which happens right after we return.
    hass.loop.call_soon(hass.bus.async_fire, EVENT_UPDATED, {"appliance_id": None})
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> bool:
    """Unload the binder.

    The sidebar panel stays registered through a reload: removing it would
    send a browser that is showing it back to the default dashboard. It goes
    when the entry is disabled or removed.
    """
    if entry.disabled_by is not None:
        _remove_panel(hass)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> None:
    """Delete every file when the integration is removed."""
    _remove_panel(hass)
    root = fs.resolve_root(hass, entry.options)
    store = FileStore(hass, entry.entry_id)
    await store.async_load()
    runtime = BinderRuntime(entry=entry, root=root, store=store, is_default_root=False)
    await runtime.async_delete_everything(hass)


async def async_migrate_entry(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> bool:
    """Migrate old entries. Nothing to migrate yet."""
    # A newer major version than we know means a downgrade: refuse.
    return entry.version <= 1


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry, device: DeviceEntry
) -> bool:
    """Allow a device to be removed from the UI.

    Removing the device does not remove the subentry; the appliance comes back
    on the next reload. The panel and the subentry menu are the places to delete
    an appliance for good.
    """
    return True


async def _async_update_listener(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> None:
    """Reload when options or subentries change."""
    hass.config_entries.async_schedule_reload(entry.entry_id)


@callback
def _register_devices(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry, runtime: BinderRuntime
) -> None:
    """Create the binder service device and one device per appliance."""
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
    for appliance in runtime.appliances.values():
        subentry = runtime.subentry_for(appliance.appliance_id)
        if subentry is None:
            continue
        dev_reg.async_get_or_create_from_info(
            config_entry_id=entry.entry_id,
            config_subentry_id=subentry.subentry_id,
            device_info=appliance_device_info(hass, runtime, appliance),
        )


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


async def _async_register_panel(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> None:
    integration = async_get_loaded_integration(hass, DOMAIN)
    module_url = await _async_versioned_url(
        hass, integration.file_path / "frontend", "appliance-binder-panel.js"
    )
    if hass.data.get(_DATA_PANEL_URL) == module_url:
        return
    _remove_panel(hass)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="Appliance Binder",
        sidebar_icon="mdi:book-open-variant",
        module_url=module_url,
        require_admin=False,
        config={"entry_id": entry.entry_id, "static_url": STATIC_URL_PATH},
    )
    hass.data[_DATA_PANEL_URL] = module_url


@callback
def _remove_panel(hass: HomeAssistant) -> None:
    if hass.data.pop(_DATA_PANEL_URL, None) is not None:
        frontend.async_remove_panel(hass, PANEL_URL_PATH)


async def _async_versioned_url(
    hass: HomeAssistant, frontend_dir: Path, filename: str
) -> str:
    """URL of a built frontend file, keyed on its content.

    Browsers then fetch a fresh copy after every rebuild despite the long
    cache lifetime of the static path.
    """
    version = async_get_loaded_integration(hass, DOMAIN).version or "dev"
    digest = await hass.async_add_executor_job(_digest, frontend_dir / filename)
    return f"{STATIC_URL_PATH}/{filename}?v={version}-{digest}"


def _digest(path: Path) -> str:
    """Short hash of a built file. Blocking."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:8]
    except OSError:
        return "missing"


__all__ = ["SUBENTRY_TYPE_APPLIANCE", "appliance_device_info"]
