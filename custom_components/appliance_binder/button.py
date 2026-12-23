"""Buttons: one per maintenance task, pressing it logs the task as done today."""

from __future__ import annotations

from functools import partial

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SIGNAL_TASKS_UPDATED, SUBENTRY_TYPE_APPLIANCE
from .entity import ApplianceEntity
from .models import Appliance, MaintenanceTask
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a button per task, and follow tasks added later."""
    runtime = entry.runtime_data
    subentry_ids: dict[str, str] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
            continue
        appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
        subentry_ids[appliance.appliance_id] = subentry.subentry_id
        current = runtime.appliance(appliance.appliance_id) or appliance
        async_add_entities(
            [LogTaskButton(runtime, appliance, task) for task in current.tasks],
            config_subentry_id=subentry.subentry_id,
        )

    @callback
    def _on_tasks_updated(
        appliance_id: str, added: tuple[str, ...], _removed: tuple[str, ...]
    ) -> None:
        appliance = runtime.appliance(appliance_id)
        if not added or appliance is None or appliance_id not in subentry_ids:
            return
        tasks = [t for t in appliance.tasks if t.task_id in added]
        # A renamed task is removed and added in one signal. Let the old
        # entity drop its registry entry first, or the new one is refused as
        # a duplicate unique id.
        hass.loop.call_soon(
            partial(
                async_add_entities,
                [LogTaskButton(runtime, appliance, task) for task in tasks],
                config_subentry_id=subentry_ids[appliance_id],
            )
        )

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_TASKS_UPDATED, _on_tasks_updated)
    )


class LogTaskButton(ApplianceEntity, ButtonEntity):
    """Logs one task as done today. Removed with its task."""

    _attr_translation_key = "log_task"

    def __init__(
        self, runtime: BinderRuntime, appliance: Appliance, task: MaintenanceTask
    ) -> None:
        """Initialise for one task."""
        super().__init__(runtime, appliance, f"task_{task.task_id}")
        self._task_id = task.task_id
        self._attr_translation_key = "log_task"
        self._attr_translation_placeholders = {"task": task.name}

    async def async_added_to_hass(self) -> None:
        """Watch for the task's removal."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_TASKS_UPDATED, self._on_tasks_updated
            )
        )

    @callback
    def _on_tasks_updated(
        self, _appliance_id: str, _added: tuple[str, ...], removed: tuple[str, ...]
    ) -> None:
        if self._task_id in removed:
            # Drop the registry entry too, or a stale entity lingers.
            er.async_get(self.hass).async_remove(self.entity_id)
        else:
            self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Last done and next due, for dashboards."""
        task = self._runtime.store.get_task(self._task_id)
        if task is None:
            return {}
        return {
            "task": task.name,
            "interval_days": task.interval_days,
            "last_done": task.last_done,
            "next_due": task.next_due.isoformat() if task.next_due else None,
        }

    async def async_press(self) -> None:
        """Log the task as done today."""
        await self._runtime.async_check_context(self.hass, self._context)
        await self._runtime.async_log_task(self.hass, self._task_id)
