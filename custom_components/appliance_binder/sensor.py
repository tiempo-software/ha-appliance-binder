"""Sensors: warranty, maintenance and storage per appliance, plus binder totals."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfInformation, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    SIGNAL_TASKS_UPDATED,
    SUBENTRY_TYPE_APPLIANCE,
    WARRANTY_EXPIRING_SOON_DAYS,
)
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
        [
            ApplianceCountSensor(runtime),
            WarrantiesExpiringSoonSensor(runtime),
            MaintenanceDueSensor(runtime),
            StorageUsedSensor(runtime),
        ]
    )
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
            continue
        appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
        async_add_entities(
            [
                WarrantyEndSensor(runtime, appliance),
                WarrantyDaysLeftSensor(runtime, appliance),
                NextMaintenanceSensor(runtime, appliance),
                ApplianceStorageSensor(runtime, appliance),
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


class _TasksMixin(SensorEntity):
    """Refresh when tasks change anywhere."""

    async def async_added_to_hass(self) -> None:
        """Subscribe to task changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_TASKS_UPDATED, self._on_tasks)
        )

    @callback
    def _on_tasks(self, *_: object) -> None:
        self.async_write_ha_state()


class NextMaintenanceSensor(_TasksMixin, ApplianceEntity):
    """The date the appliance's soonest task is due."""

    _attr_device_class = SensorDeviceClass.DATE
    _refresh_at_midnight = True

    def __init__(self, runtime: BinderRuntime, appliance: Appliance) -> None:
        """Initialise."""
        super().__init__(runtime, appliance, "next_maintenance")

    @property
    def native_value(self) -> date | None:
        """Soonest due date, or None when no task has been done yet."""
        task = self.appliance.next_task()
        return task.next_due if task else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Which task, and every task's schedule."""
        today = dt_util.now().date()
        soonest = self.appliance.next_task(today)
        return {
            "task": soonest.name if soonest else None,
            "tasks": [
                {
                    "name": t.name,
                    "interval_days": t.interval_days,
                    "last_done": t.last_done,
                    "next_due": t.next_due.isoformat() if t.next_due else None,
                }
                for t in self.appliance.tasks
            ],
        }


class MaintenanceDueSensor(_TasksMixin, BinderEntity):
    """How many tasks are due today or overdue, across every appliance."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _refresh_at_midnight = True

    def __init__(self, runtime: BinderRuntime) -> None:
        """Initialise."""
        super().__init__(runtime, "maintenance_due")

    def _due(self) -> list[str]:
        today = dt_util.now().date()
        return sorted(
            f"{a.name}: {t.name}"
            for a in self._runtime.appliances.values()
            for t in a.tasks
            if t.is_due(today)
        )

    @property
    def native_value(self) -> int:
        """Count of due tasks."""
        return len(self._due())

    @property
    def extra_state_attributes(self) -> dict[str, list[str]]:
        """The due tasks as "Appliance: task"."""
        return {"tasks": self._due()}


class _StorageMixin(SensorEntity):
    """Bytes on disk, shown in megabytes, with long-term statistics."""

    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.MEGABYTES
    _attr_suggested_display_precision = 1


class StorageUsedSensor(BinderEntity, _StorageMixin):
    """Space taken by every file in the binder."""

    def __init__(self, runtime: BinderRuntime) -> None:
        """Initialise."""
        super().__init__(runtime, "storage_used")

    @property
    def native_value(self) -> int:
        """Total bytes."""
        return self._runtime.storage().bytes

    @property
    def extra_state_attributes(self) -> dict[str, int | None]:
        """Counts and bytes per kind, and free space on the disk."""
        usage: dict[str, int | None] = dict(self._runtime.storage().as_dict())
        del usage["bytes"]
        usage["free_bytes"] = self._runtime.disk_free
        return usage


class ApplianceStorageSensor(ApplianceEntity, _StorageMixin):
    """Space taken by one appliance's files. Off by default."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, runtime: BinderRuntime, appliance: Appliance) -> None:
        """Initialise."""
        super().__init__(runtime, appliance, "storage_used")

    @property
    def native_value(self) -> int:
        """Total bytes."""
        return self.appliance.storage.bytes

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        """Counts and bytes per kind."""
        usage = self.appliance.storage.as_dict()
        del usage["bytes"]
        return usage
