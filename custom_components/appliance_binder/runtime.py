"""Runtime state shared by the platforms, the HTTP views and the panel."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import date
import logging
from pathlib import Path
import shutil
from typing import Any
import uuid

from homeassistant.auth.models import User
from homeassistant.components import persistent_notification
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import Undefined
from homeassistant.util import dt as dt_util

from . import files as fs
from .const import (
    CATEGORIES,
    CONF_APPLIANCE_ID,
    DOMAIN,
    EVENT_UPDATED,
    NOTIFICATION_PREFIX,
    OPT_ADMIN_ONLY_WRITES,
    SIGNAL_APPLIANCES_UPDATED,
    SIGNAL_FILES_UPDATED,
    SIGNAL_TASKS_UPDATED,
    SUBENTRY_TYPE_APPLIANCE,
    TASK_HISTORY_LIMIT,
    TEMP_MAX_AGE,
)
from .models import Appliance, MaintenanceTask, StorageUsage, StoredFile, utcnow_iso
from .store import FileStore

_LOGGER = logging.getLogger(__name__)


class NotAllowedError(ServiceValidationError):
    """The user may not change appliances (admin-only option)."""

    def __init__(self) -> None:
        """Set the translation key."""
        super().__init__(translation_domain=DOMAIN, translation_key="not_allowed")


class UnknownApplianceError(ServiceValidationError):
    """No appliance with that id."""

    def __init__(self, appliance_id: str) -> None:
        """Set the translation key."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key="unknown_appliance",
            translation_placeholders={"appliance_id": appliance_id},
        )


class UnknownTaskError(ServiceValidationError):
    """No maintenance task with that id or name."""

    def __init__(self, task: str, appliance: str = "") -> None:
        """Set the translation key."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key="unknown_task",
            translation_placeholders={"task": task, "appliance": appliance},
        )


class TaskExistsError(ServiceValidationError):
    """The appliance already has a task with that name."""

    def __init__(self, task: str, appliance: str) -> None:
        """Set the translation key."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key="task_exists",
            translation_placeholders={"task": task, "appliance": appliance},
        )


type ApplianceBinderConfigEntry = ConfigEntry[BinderRuntime]


def notification_id(task_id: str) -> str:
    """Return the persistent notification id for a task."""
    return f"{NOTIFICATION_PREFIX}{task_id}"


@dataclass(frozen=True, slots=True)
class ApplianceChanges:
    """What differed between two views of the subentries."""

    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    # Changed appliance id -> how the appliance looked before the change.
    changed: dict[str, Appliance] = field(default_factory=dict)

    def __bool__(self) -> bool:
        """Whether anything changed."""
        return bool(self.added or self.removed or self.changed)


@dataclass
class BinderRuntime:
    """Everything the integration needs while it runs. Not persisted."""

    entry: ApplianceBinderConfigEntry
    root: Path
    store: FileStore
    is_default_root: bool
    appliances: dict[str, Appliance] = field(default_factory=dict)
    # Free space on the disk that holds the storage folder, refreshed after
    # every upload and delete. None when it cannot be read.
    disk_free: int | None = None
    # The options the entry was set up with. A change to them reloads the
    # entry; a change to the subentries is applied in place.
    options: dict[str, Any] = field(init=False)
    # Held while subentry changes are applied, so a caller that finds
    # nothing left to do still waits for the deletion already in progress.
    apply_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        """Remember the options this runtime was built from."""
        self.options = dict(self.entry.options)

    # Appliances.

    @callback
    def refresh(self) -> None:
        """Rebuild the appliance list from the subentries and the file index."""
        appliances: dict[str, Appliance] = {}
        for subentry in self.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
                continue
            appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
            appliance.files = self.store.files_for(appliance.appliance_id)
            appliance.tasks = self.store.tasks_for(appliance.appliance_id)
            appliances[appliance.appliance_id] = appliance
        self.appliances = appliances

    @callback
    def categories_in_use(self) -> list[str]:
        """Return the categories people typed themselves, each spelling once."""
        typed = {a.category for a in self.appliances.values()} - set(CATEGORIES)
        return sorted(typed, key=str.casefold)

    @callback
    def sync_appliances(self) -> ApplianceChanges:
        """Rebuild the appliance list and report what changed in the subentries."""
        before = self.appliances
        self.refresh()
        after = self.appliances
        changed = {
            appliance_id: before[appliance_id]
            for appliance_id, appliance in after.items()
            if appliance_id in before
            and _details(before[appliance_id]) != _details(appliance)
        }
        return ApplianceChanges(
            added=tuple(a for a in after if a not in before),
            removed=tuple(a for a in before if a not in after),
            changed=changed,
        )

    def appliance(self, appliance_id: str) -> Appliance | None:
        """Return one appliance or None."""
        return self.appliances.get(appliance_id)

    def storage(self) -> StorageUsage:
        """Space taken by every file in the binder."""
        return StorageUsage.of(f for a in self.appliances.values() for f in a.files)

    async def async_update_disk_free(self, hass: HomeAssistant) -> None:
        """Read the free space on the storage folder's disk."""

        def _free() -> int | None:
            try:
                return shutil.disk_usage(self.root).free
            except OSError:
                return None

        self.disk_free = await hass.async_add_executor_job(_free)

    def subentry_for(self, appliance_id: str) -> ConfigSubentry | None:
        """Return the subentry that holds an appliance."""
        for subentry in self.entry.subentries.values():
            if subentry.data.get(CONF_APPLIANCE_ID) == appliance_id:
                return subentry
        return None

    def area_name(self, hass: HomeAssistant, appliance: Appliance) -> str | None:
        """Resolve the appliance's area id to its name."""
        if not appliance.area_id:
            return None
        area = ar.async_get(hass).async_get_area(appliance.area_id)
        return area.name if area else None

    # Permissions.

    def can_write(self, user: User | None) -> bool:
        """Whether a user may add, change or delete appliances and files."""
        if user is None:
            return False
        if self.entry.options.get(OPT_ADMIN_ONLY_WRITES, False):
            return user.is_admin
        return True

    async def async_check_context(
        self, hass: HomeAssistant, context: Context | None
    ) -> None:
        """Raise unless the user behind a service call may write.

        Entity and integration services are open to every user by default,
        so the admin-only option has to be enforced here. A call without a
        user comes from an automation or script and is allowed.
        """
        user_id = context.user_id if context else None
        if not user_id:
            return
        user = await hass.auth.async_get_user(user_id)
        if not self.can_write(user):
            raise NotAllowedError

    # Files.

    async def async_ingest_upload(
        self,
        hass: HomeAssistant,
        appliance_id: str,
        upload_id: str,
        original_name: str | None,
        document_type: str | None,
    ) -> StoredFile:
        """Take a file uploaded through a form (file_upload id) into storage."""

        def _consume() -> StoredFile:
            with process_uploaded_file(hass, upload_id) as path:
                # ingest_file consumes its source; copy out so the context
                # manager can still clean up its own directory.
                staging = fs.new_temp_path(self.root)
                shutil.copyfile(path, staging)
                return fs.ingest_file(
                    self.root,
                    appliance_id,
                    staging,
                    original_name or path.name,
                    document_type,
                )

        stored: StoredFile = await hass.async_add_executor_job(_consume)
        await self._async_record(hass, stored)
        return stored

    async def async_ingest_path(
        self,
        hass: HomeAssistant,
        appliance_id: str,
        path: Path,
        original_name: str,
        document_type: str | None,
    ) -> StoredFile:
        """Take a file already in our temp folder into storage."""
        stored: StoredFile = await hass.async_add_executor_job(
            fs.ingest_file, self.root, appliance_id, path, original_name, document_type
        )
        await self._async_record(hass, stored)
        return stored

    async def _async_record(self, hass: HomeAssistant, stored: StoredFile) -> None:
        await self.store.async_add(stored)
        self.refresh()
        await self.async_update_disk_free(hass)
        self.notify(hass, stored.appliance_id)
        _LOGGER.info(
            "Stored %s %s (%d bytes) for appliance %s",
            stored.kind,
            stored.file_id,
            stored.size,
            self._name_for(stored.appliance_id),
        )
        _LOGGER.debug(
            "File %s was uploaded as %r", stored.file_id, stored.original_name
        )

    def _name_for(self, appliance_id: str) -> str:
        appliance = self.appliance(appliance_id)
        return appliance.name if appliance else appliance_id

    async def async_delete_file(
        self, hass: HomeAssistant, file_id: str
    ) -> StoredFile | None:
        """Delete one file from disk and from the index."""
        stored = await self.store.async_remove(file_id)
        if stored is None:
            return None
        await hass.async_add_executor_job(fs.delete_file, self.root, stored)
        self.refresh()
        await self.async_update_disk_free(hass)
        self.notify(hass, stored.appliance_id)
        _LOGGER.info(
            "Deleted %s %s from appliance %s",
            stored.kind,
            stored.file_id,
            self._name_for(stored.appliance_id),
        )
        return stored

    async def async_update_file(
        self,
        hass: HomeAssistant,
        file_id: str,
        *,
        name: str | Undefined = Undefined,
        document_type: str | Undefined | None = Undefined,
    ) -> StoredFile | None:
        """Rename a file or change a document's type. The file on disk is untouched.

        The stored name is what the panel shows and what a download is
        called; the file itself keeps its generated name. A photo has no
        document type, so one given for it is dropped.
        """
        stored = self.store.get(file_id)
        if stored is None:
            return None
        if name is not Undefined:
            stored.original_name = name.strip()[:255]
        if document_type is not Undefined and stored.kind == "document":
            stored.document_type = document_type
        await self.store.async_add(stored)
        self.refresh()
        self.notify(hass, stored.appliance_id)
        _LOGGER.debug("File %s is now named %r", file_id, stored.original_name)
        return stored

    async def async_remove_orphans(self, hass: HomeAssistant) -> None:
        """Delete files whose appliance no longer exists.

        The Settings form stores its uploads before the subentry exists, so
        files younger than an upload's temp lifetime are left alone: they may
        belong to a form that is still open.
        """
        known: set[str] = {
            subentry.data[CONF_APPLIANCE_ID]
            for subentry in self.entry.subentries.values()
            if CONF_APPLIANCE_ID in subentry.data
        }
        cutoff = (dt_util.utcnow() - TEMP_MAX_AGE).isoformat()
        for appliance_id in self.store.appliance_ids() - known:
            if any(f.uploaded_at > cutoff for f in self.store.files_for(appliance_id)):
                _LOGGER.debug(
                    "Keeping recent files of appliance %s for now", appliance_id
                )
                continue
            count = await self.async_delete_appliance_files(hass, appliance_id)
            _LOGGER.warning(
                "Removed %d file(s) of appliance %s, which no longer exists",
                count,
                appliance_id,
            )

    async def async_delete_appliance_files(
        self, hass: HomeAssistant, appliance_id: str
    ) -> int:
        """Delete every file and task of one appliance. Returns how many files."""
        count = len(self.store.files_for(appliance_id))
        task_ids = tuple(t.task_id for t in self.store.tasks_for(appliance_id))
        await self.store.async_remove_appliance(appliance_id)
        await hass.async_add_executor_job(
            fs.delete_appliance_dir, self.root, appliance_id
        )
        for task_id in task_ids:
            persistent_notification.async_dismiss(hass, notification_id(task_id))
        self.refresh()
        if task_ids:
            self.notify_tasks(hass, appliance_id, removed=task_ids)
        return count

    async def async_delete_everything(self, hass: HomeAssistant) -> None:
        """Remove every file, notification and the index when the entry goes."""
        _LOGGER.info(
            "Removing %d file(s) under %s because the integration was removed",
            len(self.store.files),
            self.root,
        )
        for appliance_id in list(self.store.appliance_ids()):
            await hass.async_add_executor_job(
                fs.delete_appliance_dir, self.root, appliance_id
            )
        for task_id in self.store.tasks:
            persistent_notification.async_dismiss(hass, notification_id(task_id))
        await hass.async_add_executor_job(fs.remove_root_if_empty, self.root)
        await self.store.async_remove_store()

    @callback
    def notify(self, hass: HomeAssistant, appliance_id: str) -> None:
        """Tell entities and the panel that an appliance's files changed."""
        async_dispatcher_send(hass, SIGNAL_FILES_UPDATED, appliance_id)
        hass.bus.async_fire(EVENT_UPDATED, {"appliance_id": appliance_id})

    @callback
    def notify_appliances(self, hass: HomeAssistant, changes: ApplianceChanges) -> None:
        """Tell entities and the panel about added, edited and deleted appliances."""
        async_dispatcher_send(
            hass,
            SIGNAL_APPLIANCES_UPDATED,
            changes.added,
            tuple(changes.changed),
            changes.removed,
        )
        hass.bus.async_fire(EVENT_UPDATED, {"appliance_id": None})

    # Maintenance.

    def task(self, task_id: str) -> MaintenanceTask:
        """Return a task or raise UnknownTaskError."""
        task = self.store.get_task(task_id)
        if task is None:
            raise UnknownTaskError(task_id)
        return task

    def task_by_name(self, appliance_id: str, name: str) -> MaintenanceTask:
        """Return an appliance's task by name (case-insensitive) or raise."""
        wanted = name.strip().lower()
        for task in self.store.tasks_for(appliance_id):
            if task.name.lower() == wanted:
                return task
        raise UnknownTaskError(name, self._name_for(appliance_id))

    async def async_add_task(
        self,
        hass: HomeAssistant,
        appliance_id: str,
        name: str,
        interval_days: int,
        *,
        last_done: date | None = None,
        notes: str | None = None,
    ) -> MaintenanceTask:
        """Add a recurring task to an appliance."""
        if self.appliance(appliance_id) is None:
            raise UnknownApplianceError(appliance_id)
        name = name.strip()
        for existing in self.store.tasks_for(appliance_id):
            if existing.name.lower() == name.lower():
                raise TaskExistsError(name, self._name_for(appliance_id))
        task = MaintenanceTask(
            task_id=uuid.uuid4().hex,
            appliance_id=appliance_id,
            name=name,
            interval_days=interval_days,
            last_done=last_done.isoformat() if last_done else None,
            notes=(notes or "").strip() or None,
        )
        await self.store.async_put_task(task)
        self.refresh()
        self.notify_tasks(hass, appliance_id, added=(task.task_id,))
        _LOGGER.info(
            "Added task %r (every %d days) to %s",
            task.name,
            interval_days,
            self._name_for(appliance_id),
        )
        return task

    async def async_update_task(
        self,
        hass: HomeAssistant,
        task_id: str,
        *,
        name: str | Undefined = Undefined,
        interval_days: int | Undefined = Undefined,
        last_done: date | Undefined | None = Undefined,
        notes: str | Undefined | None = Undefined,
    ) -> MaintenanceTask:
        """Change a task's details. Omitted arguments keep their value."""
        task = self.task(task_id)
        renamed = False
        if name is not Undefined and name.strip() != task.name:
            new_name = name.strip()
            for other in self.store.tasks_for(task.appliance_id):
                if other.task_id != task_id and other.name.lower() == new_name.lower():
                    raise TaskExistsError(new_name, self._name_for(task.appliance_id))
            task.name = new_name
            renamed = True
        if interval_days is not Undefined:
            task.interval_days = interval_days
        if last_done is not Undefined:
            task.last_done = last_done.isoformat() if last_done else None
        if notes is not Undefined:
            task.notes = (notes or "").strip() or None
        await self.store.async_put_task(task)
        self.refresh()
        # A renamed task gets a fresh button entity under the new name.
        changed = (task_id,) if renamed else ()
        self.notify_tasks(hass, task.appliance_id, added=changed, removed=changed)
        return task

    async def async_remove_task(self, hass: HomeAssistant, task_id: str) -> None:
        """Delete a task and its history."""
        task = await self.store.async_remove_task(task_id)
        if task is None:
            raise UnknownTaskError(task_id)
        self.refresh()
        self.notify_tasks(hass, task.appliance_id, removed=(task_id,))
        _LOGGER.info(
            "Removed task %r from %s", task.name, self._name_for(task.appliance_id)
        )

    async def async_log_task(
        self,
        hass: HomeAssistant,
        task_id: str,
        done_on: date | None = None,
        note: str | None = None,
    ) -> MaintenanceTask:
        """Record that a task was done (today unless a date is given)."""
        task = self.task(task_id)
        done_on = done_on or dt_util.now().date()
        task.last_done = done_on.isoformat()
        task.history.insert(
            0,
            {
                "done_on": done_on.isoformat(),
                "logged_at": utcnow_iso(),
                "note": (note or "").strip() or None,
            },
        )
        del task.history[TASK_HISTORY_LIMIT:]
        await self.store.async_put_task(task)
        self.refresh()
        self.notify_tasks(hass, task.appliance_id)
        _LOGGER.info(
            "Logged %r done on %s for %s",
            task.name,
            done_on.isoformat(),
            self._name_for(task.appliance_id),
        )
        return task

    @callback
    def notify_tasks(
        self,
        hass: HomeAssistant,
        appliance_id: str,
        added: tuple[str, ...] = (),
        removed: tuple[str, ...] = (),
    ) -> None:
        """Tell entities and the panel that an appliance's tasks changed."""
        async_dispatcher_send(hass, SIGNAL_TASKS_UPDATED, appliance_id, added, removed)
        hass.bus.async_fire(EVENT_UPDATED, {"appliance_id": appliance_id})

    # Serialisation for the panel.

    def serialize(self, hass: HomeAssistant, appliance: Appliance) -> dict[str, Any]:
        """JSON view of an appliance for the WebSocket API."""
        return {
            "appliance_id": appliance.appliance_id,
            "subentry_id": appliance.subentry_id,
            "name": appliance.name,
            "category": appliance.category,
            "manufacturer": appliance.manufacturer,
            "model": appliance.model,
            "model_id": appliance.model_id,
            "serial_number": appliance.serial_number,
            "area_id": appliance.area_id,
            "area_name": self.area_name(hass, appliance),
            "purchase_date": _iso(appliance.purchase_date),
            "purchase_price": appliance.purchase_price,
            "retailer": appliance.retailer,
            "warranty_months": appliance.warranty_months,
            "warranty_end": _iso(appliance.warranty_end),
            "warranty_end_explicit": _iso(appliance.warranty_end_explicit),
            "warranty_days_left": appliance.warranty_days_left(),
            "under_warranty": appliance.under_warranty(),
            "notes": appliance.notes,
            "website": appliance.website,
            "storage": appliance.storage.as_dict(),
            "files": [f.as_dict() for f in appliance.files],
            "tasks": [serialize_task(t) for t in appliance.tasks],
        }


def serialize_task(task: MaintenanceTask) -> dict[str, Any]:
    """JSON view of a maintenance task for the WebSocket API."""
    return {
        "task_id": task.task_id,
        "appliance_id": task.appliance_id,
        "name": task.name,
        "interval_days": task.interval_days,
        "last_done": task.last_done,
        "next_due": _iso(task.next_due),
        "days_until_due": task.days_until_due(),
        "is_due": task.is_due(),
        "notes": task.notes,
        "history": task.history,
    }


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _details(appliance: Appliance) -> Appliance:
    """Strip files and tasks so two appliances compare on subentry data only."""
    return replace(appliance, files=[], tasks=[])


@callback
def get_runtime(hass: HomeAssistant) -> BinderRuntime | None:
    """Return the runtime of the loaded config entry, if any."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        runtime: BinderRuntime | None = getattr(entry, "runtime_data", None)
        if runtime is not None:
            return runtime
    return None
