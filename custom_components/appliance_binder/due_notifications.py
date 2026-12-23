"""Home Assistant notifications for maintenance that is due.

One persistent notification per due task, created when the task becomes due
and dismissed when it is logged or removed. Needs no setup; the options flow
can turn it off. Push to phones is the blueprint's job.
"""

from __future__ import annotations

from datetime import date
import logging

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import OPT_NOTIFY_WHEN_DUE, PANEL_URL_PATH, SIGNAL_TASKS_UPDATED
from .models import MaintenanceTask
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

_LOGGER = logging.getLogger(__name__)

NOTIFICATION_PREFIX = "appliance_binder_task_"


def notification_id(task_id: str) -> str:
    """Return the persistent notification id for a task."""
    return f"{NOTIFICATION_PREFIX}{task_id}"


def message_for(appliance_name: str, task: MaintenanceTask, today: date) -> str:
    """Return the notification text, with a link to the appliance's page."""
    days = task.days_until_due(today)
    if days is None or days == 0:
        when = "is due today"
    elif days == -1:
        when = "was due yesterday"
    else:
        when = f"was due {-days} days ago"
    link = f"/{PANEL_URL_PATH}/{task.appliance_id}"
    return (
        f"{task.name} on {appliance_name} {when}. "
        f"Every {task.interval_days} days. [Open {appliance_name}]({link})"
    )


@callback
def async_setup_due_notifications(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry, runtime: BinderRuntime
) -> None:
    """Keep the notifications in step with the tasks while the entry is loaded."""

    @callback
    def _sync(*_: object) -> None:
        enabled = entry.options.get(OPT_NOTIFY_WHEN_DUE, True)
        today = dt_util.now().date()
        for appliance in runtime.appliances.values():
            for task in appliance.tasks:
                if enabled and task.is_due(today):
                    persistent_notification.async_create(
                        hass,
                        message_for(appliance.name, task, today),
                        title="Maintenance due",
                        notification_id=notification_id(task.task_id),
                    )
                else:
                    persistent_notification.async_dismiss(
                        hass, notification_id(task.task_id)
                    )

    @callback
    def _on_tasks_updated(
        _appliance_id: str, _added: tuple[str, ...], removed: tuple[str, ...]
    ) -> None:
        for task_id in removed:
            persistent_notification.async_dismiss(hass, notification_id(task_id))
        _sync()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_TASKS_UPDATED, _on_tasks_updated)
    )
    entry.async_on_unload(
        async_track_time_change(hass, _sync, hour=0, minute=0, second=5)
    )
    _sync()
