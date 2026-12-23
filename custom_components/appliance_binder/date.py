"""Date entity: the purchase date, editable from the device page."""

from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_PURCHASE_DATE, DOMAIN, SUBENTRY_TYPE_APPLIANCE
from .entity import ApplianceEntity
from .models import Appliance
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApplianceBinderConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up date entities."""
    runtime = entry.runtime_data
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
            continue
        appliance = Appliance.from_subentry(subentry.subentry_id, subentry.data)
        async_add_entities(
            [PurchaseDateEntity(runtime, appliance)],
            config_subentry_id=subentry.subentry_id,
        )


class PurchaseDateEntity(ApplianceEntity, DateEntity):
    """Purchase date. Setting it updates the subentry, which reloads the entry."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, runtime: BinderRuntime, appliance: Appliance) -> None:
        """Initialise."""
        super().__init__(runtime, appliance, "purchase_date")

    @property
    def native_value(self) -> date | None:
        """The purchase date."""
        return self.appliance.purchase_date

    async def async_set_value(self, value: date) -> None:
        """Store the new date in the subentry.

        Honours the admin-only option: entity services are open to every user
        by default, so the check has to happen here. A call without a user
        comes from an automation or script and is allowed.
        """
        user_id = self._context.user_id if self._context else None
        if user_id:
            user = await self.hass.auth.async_get_user(user_id)
            if not self._runtime.can_write(user):
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="not_allowed"
                )
        subentry = self._runtime.subentry_for(self._appliance.appliance_id)
        if subentry is None:
            return
        self.hass.config_entries.async_update_subentry(
            self._runtime.entry,
            subentry,
            data={**subentry.data, CONF_PURCHASE_DATE: value.isoformat()},
        )
