"""Image entity: the most recent photo of an appliance."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import files as fs
from .const import SUBENTRY_TYPE_APPLIANCE
from .entity import ApplianceEntity
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up image entities."""
    runtime = entry.runtime_data
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
            continue
        appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
        async_add_entities(
            [AppliancePhoto(hass, runtime, appliance)],
            config_subentry_id=subentry.subentry_id,
        )


class AppliancePhoto(ApplianceEntity, ImageEntity):
    """The newest photo. Unavailable until a photo is uploaded."""

    def __init__(
        self, hass: HomeAssistant, runtime: BinderRuntime, appliance: Appliance
    ) -> None:
        """Initialise."""
        ApplianceEntity.__init__(self, runtime, appliance, "photo")
        ImageEntity.__init__(self, hass)
        self._sync()

    @callback
    def _sync(self) -> None:
        photo = self.appliance.primary_photo
        self._attr_available = photo is not None
        if photo is None:
            self._attr_content_type = "image/jpeg"
            self._attr_image_last_updated = None
            return
        self._attr_content_type = photo.content_type
        uploaded: datetime | None = dt_util.parse_datetime(photo.uploaded_at)
        self._attr_image_last_updated = uploaded

    @callback
    def _on_files_updated(self) -> None:
        self._sync()

    async def async_image(self) -> bytes | None:
        """Read the photo from disk."""
        photo = self.appliance.primary_photo
        if photo is None:
            return None
        path = fs.file_path(self._runtime.root, photo)
        data: bytes = await self.hass.async_add_executor_job(fs.read_bytes, path)
        return data
