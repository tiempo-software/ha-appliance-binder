"""Persistent index of the files and maintenance tasks of each appliance."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, TypedDict

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORE_KEY, STORE_VERSION
from .models import MaintenanceTask, StoredFile

_LOGGER = logging.getLogger(__name__)


class _StoreData(TypedDict, total=False):
    files: list[dict[str, Any]]
    tasks: list[dict[str, Any]]


class _IndexStore(Store[_StoreData]):
    """The on-disk index, with a hook for future format changes."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: Any
    ) -> Any:
        """Upgrade older index data.

        Version 1 is the only format so far. New optional fields and the
        `tasks` list (added in phase 3) are tolerated by the loaders, so only
        a breaking change needs a step here.
        """
        if old_major_version > STORE_VERSION:
            raise NotImplementedError(
                f"index version {old_major_version} is newer than this integration"
            )
        return old_data


def _record_id(raw: Any, key: str) -> str:
    """Name a bad record by its id when it has one, for the log."""
    if isinstance(raw, Mapping) and isinstance(raw.get(key), str):
        return str(raw[key])
    return repr(raw)[:80]


class FileStore:
    """Index of files and tasks, saved under .storage so it is in every backup."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialise the store for one config entry."""
        self._store: Store[_StoreData] = _IndexStore(
            hass, STORE_VERSION, f"{STORE_KEY}.{entry_id}", atomic_writes=True
        )
        self._files: dict[str, StoredFile] = {}
        self._tasks: dict[str, MaintenanceTask] = {}

    async def async_load(self) -> None:
        """Load the index from disk.

        A record this version cannot read is skipped with a warning rather
        than taking the whole binder down. Its file, if any, stays on disk
        and is reported by name so it can be recovered by hand.
        """
        data = await self._store.async_load()
        self._files = {}
        self._tasks = {}
        if not data:
            return
        for raw in data.get("files", []):
            try:
                stored = StoredFile.from_dict(raw)
            except TypeError, ValueError, AttributeError:
                _LOGGER.warning(
                    "Skipping an unreadable file record in the index: %s",
                    _record_id(raw, "file_id"),
                )
                continue
            self._files[stored.file_id] = stored
        for raw in data.get("tasks", []):
            try:
                task = MaintenanceTask.from_dict(raw)
            except TypeError, ValueError, AttributeError:
                _LOGGER.warning(
                    "Skipping an unreadable task record in the index: %s",
                    _record_id(raw, "task_id"),
                )
                continue
            self._tasks[task.task_id] = task

    async def async_save(self) -> None:
        """Write the index to disk."""
        await self._store.async_save(
            {
                "files": [f.as_dict() for f in self._files.values()],
                "tasks": [t.as_dict() for t in self._tasks.values()],
            }
        )

    async def async_remove_store(self) -> None:
        """Delete the index file. Used when the integration is removed."""
        await self._store.async_remove()

    @property
    def files(self) -> dict[str, StoredFile]:
        """All files by id."""
        return self._files

    def get(self, file_id: str) -> StoredFile | None:
        """Return one file or None."""
        return self._files.get(file_id)

    def files_for(self, appliance_id: str) -> list[StoredFile]:
        """Files for one appliance, oldest first."""
        return sorted(
            (f for f in self._files.values() if f.appliance_id == appliance_id),
            key=lambda f: f.uploaded_at,
        )

    def appliance_ids(self) -> set[str]:
        """Appliance ids that have at least one file or task."""
        return {f.appliance_id for f in self._files.values()} | {
            t.appliance_id for t in self._tasks.values()
        }

    async def async_add(self, stored: StoredFile) -> None:
        """Add a file and save."""
        self._files[stored.file_id] = stored
        await self.async_save()

    async def async_remove(self, file_id: str) -> StoredFile | None:
        """Remove a file record and save."""
        stored = self._files.pop(file_id, None)
        if stored is not None:
            await self.async_save()
        return stored

    async def async_remove_appliance(self, appliance_id: str) -> list[StoredFile]:
        """Remove every file and task record for an appliance and save."""
        removed = [f for f in self._files.values() if f.appliance_id == appliance_id]
        for stored in removed:
            self._files.pop(stored.file_id, None)
        tasks = [t for t in self._tasks.values() if t.appliance_id == appliance_id]
        for task in tasks:
            self._tasks.pop(task.task_id, None)
        if removed or tasks:
            await self.async_save()
        return removed

    # Tasks.

    @property
    def tasks(self) -> dict[str, MaintenanceTask]:
        """All tasks by id."""
        return self._tasks

    def get_task(self, task_id: str) -> MaintenanceTask | None:
        """Return one task or None."""
        return self._tasks.get(task_id)

    def tasks_for(self, appliance_id: str) -> list[MaintenanceTask]:
        """Tasks for one appliance, in name order."""
        return sorted(
            (t for t in self._tasks.values() if t.appliance_id == appliance_id),
            key=lambda t: t.name.lower(),
        )

    async def async_put_task(self, task: MaintenanceTask) -> None:
        """Add or replace a task and save."""
        self._tasks[task.task_id] = task
        await self.async_save()

    async def async_remove_task(self, task_id: str) -> MaintenanceTask | None:
        """Remove a task and save."""
        task = self._tasks.pop(task_id, None)
        if task is not None:
            await self.async_save()
        return task
