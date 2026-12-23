"""Persistent index of the files kept for each appliance."""

from __future__ import annotations

from typing import Any, TypedDict

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORE_KEY, STORE_VERSION
from .models import StoredFile


class _StoreData(TypedDict):
    files: list[dict[str, Any]]


class _IndexStore(Store[_StoreData]):
    """The on-disk index, with a hook for future format changes."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: Any
    ) -> Any:
        """Upgrade older index data.

        Version 1 is the only format so far. New optional fields are tolerated
        by StoredFile.from_dict, so only a breaking change needs a step here.
        """
        if old_major_version > STORE_VERSION:
            raise NotImplementedError(
                f"index version {old_major_version} is newer than this integration"
            )
        return old_data


class FileStore:
    """Index of stored files, saved under .storage so it is in every backup."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialise the store for one config entry."""
        self._store: Store[_StoreData] = _IndexStore(
            hass, STORE_VERSION, f"{STORE_KEY}.{entry_id}", atomic_writes=True
        )
        self._files: dict[str, StoredFile] = {}

    async def async_load(self) -> None:
        """Load the index from disk."""
        data = await self._store.async_load()
        self._files = {}
        if data:
            for raw in data.get("files", []):
                stored = StoredFile.from_dict(raw)
                self._files[stored.file_id] = stored

    async def async_save(self) -> None:
        """Write the index to disk."""
        await self._store.async_save(
            {"files": [f.as_dict() for f in self._files.values()]}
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
        """Appliance ids that have at least one file."""
        return {f.appliance_id for f in self._files.values()}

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
        """Remove every record for an appliance and save."""
        removed = [f for f in self._files.values() if f.appliance_id == appliance_id]
        for stored in removed:
            self._files.pop(stored.file_id, None)
        if removed:
            await self.async_save()
        return removed
