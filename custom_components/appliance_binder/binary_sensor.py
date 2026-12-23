"""Binary sensor: whether an appliance is still under warranty."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ApplianceEntity, async_add_appliance_entities
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors."""
    runtime = entry.runtime_data
    async_add_appliance_entities(
        hass,
        entry,
        runtime,
        async_add_entities,
        lambda appliance: [UnderWarrantySensor(runtime, appliance)],
    )


class UnderWarrantySensor(ApplianceEntity, BinarySensorEntity):
    """On while the warranty runs. Unknown when no warranty data is set."""

    _refresh_at_midnight = True

    def __init__(self, runtime: BinderRuntime, appliance: Appliance) -> None:
        """Initialise."""
        super().__init__(runtime, appliance, "under_warranty")

    @property
    def is_on(self) -> bool | None:
        """Whether the warranty is still running."""
        return self.appliance.under_warranty()
