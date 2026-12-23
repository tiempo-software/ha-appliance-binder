"""Base entities, and how platforms add entities for appliances."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change

from .const import DOMAIN, SIGNAL_APPLIANCES_UPDATED, SIGNAL_FILES_UPDATED
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, BinderRuntime


@callback
def async_add_appliance_entities(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    runtime: BinderRuntime,
    async_add_entities: AddConfigEntryEntitiesCallback,
    factory: Callable[[Appliance], list[Entity]],
) -> None:
    """Add a platform's entities for every appliance, now and when one is added.

    Entities of a deleted appliance are removed by Home Assistant with the
    appliance's subentry.
    """

    @callback
    def _add(appliance_id: str) -> None:
        appliance = runtime.appliance(appliance_id)
        if appliance is None:
            return
        entities = factory(appliance)
        if entities:
            async_add_entities(entities, config_subentry_id=appliance.subentry_id)

    for appliance_id in list(runtime.appliances):
        _add(appliance_id)

    @callback
    def _on_appliances_updated(
        added: tuple[str, ...], _changed: tuple[str, ...], _removed: tuple[str, ...]
    ) -> None:
        for appliance_id in added:
            _add(appliance_id)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_APPLIANCES_UPDATED, _on_appliances_updated
        )
    )


class BinderBaseEntity(Entity):
    """Common behaviour: no polling, device-scoped names, midnight refresh."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _refresh_at_midnight = False

    def __init__(self, runtime: BinderRuntime) -> None:
        """Keep a reference to the runtime."""
        self._runtime = runtime

    async def async_added_to_hass(self) -> None:
        """Subscribe to the daily tick when derived values depend on the date."""
        await super().async_added_to_hass()
        if self._refresh_at_midnight:
            self.async_on_remove(
                async_track_time_change(
                    self.hass, self._handle_midnight, hour=0, minute=0, second=1
                )
            )

    @callback
    def _handle_midnight(self, _now: object) -> None:
        self.async_write_ha_state()


class BinderEntity(BinderBaseEntity):
    """An entity on the binder's own service device."""

    def __init__(self, runtime: BinderRuntime, key: str) -> None:
        """Set unique id and device."""
        super().__init__(runtime)
        self._attr_unique_id = f"{runtime.entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            name="Appliance Binder",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Binder-wide values change with any appliance's files or details."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_FILES_UPDATED, self._handle_files_updated
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_APPLIANCES_UPDATED, self._handle_appliances_updated
            )
        )

    @callback
    def _handle_files_updated(self, _appliance_id: str) -> None:
        self.async_write_ha_state()

    @callback
    def _handle_appliances_updated(self, *_: tuple[str, ...]) -> None:
        self.async_write_ha_state()


class ApplianceEntity(BinderBaseEntity):
    """An entity that belongs to one appliance device."""

    def __init__(self, runtime: BinderRuntime, appliance: Appliance, key: str) -> None:
        """Set unique id and device."""
        super().__init__(runtime)
        self._appliance = appliance
        self._attr_unique_id = f"{appliance.appliance_id}_{key}"
        self._attr_translation_key = key
        # The device is registered by __init__ with full details; identifiers
        # are enough to attach to it.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, appliance.appliance_id)}
        )

    @property
    def appliance(self) -> Appliance:
        """The current view of the appliance (files may change at runtime)."""
        return self._runtime.appliance(self._appliance.appliance_id) or self._appliance

    async def async_added_to_hass(self) -> None:
        """Also listen for file and detail changes on this appliance."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_FILES_UPDATED, self._handle_files_updated
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_APPLIANCES_UPDATED, self._handle_appliances_updated
            )
        )

    @callback
    def _handle_files_updated(self, appliance_id: str) -> None:
        if appliance_id == self._appliance.appliance_id:
            self._on_files_updated()
            self.async_write_ha_state()

    @callback
    def _handle_appliances_updated(
        self,
        _added: tuple[str, ...],
        changed: tuple[str, ...],
        _removed: tuple[str, ...],
    ) -> None:
        if self._appliance.appliance_id in changed:
            self.async_write_ha_state()

    @callback
    def _on_files_updated(self) -> None:
        """Refresh cached file-derived state. Subclasses override."""
