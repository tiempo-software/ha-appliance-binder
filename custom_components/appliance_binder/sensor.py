"""Sensors: warranty dates per appliance, counts for the binder."""

from __future__ import annotations

from datetime import date

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SUBENTRY_TYPE_APPLIANCE, WARRANTY_EXPIRING_SOON_DAYS
from .entity import ApplianceEntity, BinderEntity
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors."""
    runtime = entry.runtime_data
    async_add_entities(
        [ApplianceCountSensor(runtime), WarrantiesExpiringSoonSensor(runtime)]
    )
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
            continue
        appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
        async_add_entities(
            [
                WarrantyEndSensor(runtime, appliance),
                WarrantyDaysLeftSensor(runtime, appliance),
            ],
            config_subentry_id=subentry.subentry_id,
        )


class WarrantyEndSensor(ApplianceEntity, SensorEntity):
    """The date the warranty ends."""

    _attr_device_class = SensorDeviceClass.DATE

    def __init__(self, runtime: BinderRuntime, appliance: Appliance) -> None:
        """Initialise."""
        super().__init__(runtime, appliance, "warranty_end")

    @property
    def native_value(self) -> date | None:
        """Warranty end date."""
        return self.appliance.warranty_end


class WarrantyDaysLeftSensor(ApplianceEntity, SensorEntity):
    """Calendar days of warranty left; negative once expired."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _refresh_at_midnight = True

    def __init__(self, runtime: BinderRuntime, appliance: Appliance) -> None:
        """Initialise."""
        super().__init__(runtime, appliance, "warranty_days_left")

    @property
    def native_value(self) -> int | None:
        """Days left."""
        return self.appliance.warranty_days_left()


class ApplianceCountSensor(BinderEntity, SensorEntity):
    """How many appliances are in the binder."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, runtime: BinderRuntime) -> None:
        """Initialise."""
        super().__init__(runtime, "appliance_count")

    @property
    def native_value(self) -> int:
        """Count."""
        return len(self._runtime.appliances)


class WarrantiesExpiringSoonSensor(BinderEntity, SensorEntity):
    """How many warranties end within the next 30 days."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _refresh_at_midnight = True

    def __init__(self, runtime: BinderRuntime) -> None:
        """Initialise."""
        super().__init__(runtime, "warranties_expiring_soon")

    @property
    def native_value(self) -> int:
        """Count of warranties ending in the window."""
        count = 0
        for appliance in self._runtime.appliances.values():
            days = appliance.warranty_days_left()
            if days is not None and 0 <= days <= WARRANTY_EXPIRING_SOON_DAYS:
                count += 1
        return count

    @property
    def extra_state_attributes(self) -> dict[str, list[str]]:
        """Names of the appliances in the window."""
        names = [
            a.name
            for a in self._runtime.appliances.values()
            if (d := a.warranty_days_left()) is not None
            and 0 <= d <= WARRANTY_EXPIRING_SOON_DAYS
        ]
        return {"appliances": sorted(names)}
