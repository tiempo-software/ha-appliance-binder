"""Runtime state shared by the platforms, the HTTP views and the panel."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from pathlib import Path
import shutil
from typing import Any

from homeassistant.auth.models import User
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.dispatcher import async_dispatcher_send

from . import files as fs
from .const import (
    CONF_APPLIANCE_ID,
    DOMAIN,
    EVENT_UPDATED,
    OPT_ADMIN_ONLY_WRITES,
    SIGNAL_FILES_UPDATED,
    SUBENTRY_TYPE_APPLIANCE,
)
from .models import Appliance, StoredFile
from .store import FileStore

_LOGGER = logging.getLogger(__name__)

type ApplianceBinderConfigEntry = ConfigEntry[BinderRuntime]


@dataclass
class BinderRuntime:
    """Everything the integration needs while it runs. Not persisted."""

    entry: ApplianceBinderConfigEntry
    root: Path
    store: FileStore
    is_default_root: bool
    appliances: dict[str, Appliance] = field(default_factory=dict)

    # -- appliances ---------------------------------------------------------

    @callback
    def refresh(self) -> None:
        """Rebuild the appliance list from the subentries and the file index."""
        appliances: dict[str, Appliance] = {}
        for subentry in self.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
                continue
            appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
            appliance.files = self.store.files_for(appliance.appliance_id)
            appliances[appliance.appliance_id] = appliance
        self.appliances = appliances

    def appliance(self, appliance_id: str) -> Appliance | None:
        """Return one appliance or None."""
        return self.appliances.get(appliance_id)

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

    # -- permissions --------------------------------------------------------

    def can_write(self, user: User | None) -> bool:
        """Whether a user may add, change or delete appliances and files."""
        if user is None:
            return False
        if self.entry.options.get(OPT_ADMIN_ONLY_WRITES, False):
            return user.is_admin
        return True

    # -- files --------------------------------------------------------------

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
        self.notify(hass, stored.appliance_id)
        _LOGGER.info(
            "Deleted %s %s from appliance %s",
            stored.kind,
            stored.file_id,
            self._name_for(stored.appliance_id),
        )
        return stored

    async def async_remove_orphans(self, hass: HomeAssistant) -> None:
        """Delete files whose appliance no longer exists."""
        known: set[str] = {
            subentry.data[CONF_APPLIANCE_ID]
            for subentry in self.entry.subentries.values()
            if CONF_APPLIANCE_ID in subentry.data
        }
        for appliance_id in self.store.appliance_ids() - known:
            count = await self.async_delete_appliance_files(hass, appliance_id)
            _LOGGER.warning(
                "Removed %d file(s) of appliance %s, which no longer exists",
                count,
                appliance_id,
            )

    async def async_delete_appliance_files(
        self, hass: HomeAssistant, appliance_id: str
    ) -> int:
        """Delete every file of one appliance. Returns how many there were."""
        count = len(self.store.files_for(appliance_id))
        await self.store.async_remove_appliance(appliance_id)
        await hass.async_add_executor_job(
            fs.delete_appliance_dir, self.root, appliance_id
        )
        self.refresh()
        return count

    async def async_delete_everything(self, hass: HomeAssistant) -> None:
        """Remove every file and the index. Used when the entry is removed."""
        _LOGGER.info(
            "Removing %d file(s) under %s because the integration was removed",
            len(self.store.files),
            self.root,
        )
        for appliance_id in list(self.store.appliance_ids()):
            await hass.async_add_executor_job(
                fs.delete_appliance_dir, self.root, appliance_id
            )
        await hass.async_add_executor_job(fs.remove_root_if_empty, self.root)
        await self.store.async_remove_store()

    @callback
    def notify(self, hass: HomeAssistant, appliance_id: str) -> None:
        """Tell entities and the panel that an appliance's files changed."""
        async_dispatcher_send(hass, SIGNAL_FILES_UPDATED, appliance_id)
        hass.bus.async_fire(EVENT_UPDATED, {"appliance_id": appliance_id})

    # -- serialisation for the panel -----------------------------------------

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
            "files": [f.as_dict() for f in appliance.files],
        }


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


@callback
def get_runtime(hass: HomeAssistant) -> BinderRuntime | None:
    """Return the runtime of the loaded config entry, if any."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        runtime: BinderRuntime | None = getattr(entry, "runtime_data", None)
        if runtime is not None:
            return runtime
    return None


ExecutorFunc = Callable[..., Any]
