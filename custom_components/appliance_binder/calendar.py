"""Calendar: every maintenance task's due dates, on the binder's service device."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import PANEL_URL_PATH, SIGNAL_TASKS_UPDATED
from .entity import BinderEntity
from .models import Appliance, MaintenanceTask
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

PARALLEL_UPDATES = 0

# How many future occurrences of one task to produce for a range query.
_MAX_OCCURRENCES = 200


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the maintenance calendar."""
    async_add_entities([MaintenanceCalendar(entry.runtime_data)])


def occurrences(task: MaintenanceTask, today: date) -> list[date]:
    """Due dates from today on: an overdue task shows today until it is logged."""
    due = task.next_due
    if due is None:
        return []
    first = max(due, today)
    step = timedelta(days=task.interval_days)
    return [first + step * k for k in range(_MAX_OCCURRENCES)]


def event_for(appliance: Appliance, task: MaintenanceTask, day: date) -> CalendarEvent:
    """Build the all-day event for one due date."""
    last = f" Last done {task.last_done}." if task.last_done else ""
    return CalendarEvent(
        start=day,
        end=day + timedelta(days=1),
        summary=f"{appliance.name}: {task.name}",
        description=f"Every {task.interval_days} days.{last}",
        location=f"/{PANEL_URL_PATH}/{appliance.appliance_id}",
        uid=f"{task.task_id}-{day.isoformat()}",
    )


class MaintenanceCalendar(BinderEntity, CalendarEntity):
    """All due dates of all tasks."""

    _refresh_at_midnight = True

    def __init__(self, runtime: BinderRuntime) -> None:
        """Initialise."""
        super().__init__(runtime, "maintenance")

    async def async_added_to_hass(self) -> None:
        """Refresh when tasks change."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_TASKS_UPDATED, self._on_tasks)
        )

    @callback
    def _on_tasks(self, *_: object) -> None:
        self.async_write_ha_state()

    @property
    def event(self) -> CalendarEvent | None:
        """The soonest due date across every task."""
        today = dt_util.now().date()
        best: tuple[date, Appliance, MaintenanceTask] | None = None
        for appliance in self._runtime.appliances.values():
            for task in appliance.tasks:
                days = occurrences(task, today)
                if days and (best is None or days[0] < best[0]):
                    best = (days[0], appliance, task)
        if best is None:
            return None
        day, appliance, task = best
        return event_for(appliance, task, day)

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Due dates within a range."""
        today = dt_util.now().date()
        first = dt_util.as_local(start_date).date()
        last = dt_util.as_local(end_date).date()
        events: list[CalendarEvent] = []
        for appliance in self._runtime.appliances.values():
            for task in appliance.tasks:
                for day in occurrences(task, today):
                    if day >= last:
                        break
                    if day >= first:
                        events.append(event_for(appliance, task, day))
        events.sort(key=lambda e: (e.start, e.summary))
        return events
