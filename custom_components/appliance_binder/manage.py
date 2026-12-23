"""Add, edit and delete appliances from outside the config flow.

The panel lets any user with write access manage appliances. The result must
be the same as the Settings path: the same subentry data, device and entities.
So this module uses the same cleaning and validation (see validation.py) and
then changes the subentries directly. Each call applies the change to devices,
entities and files before it returns, so the caller's next request sees the
new state; the entry's update listener finds nothing left to do.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from types import MappingProxyType
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.typing import VolDictType
from homeassistant.util import dt as dt_util, ulid as ulid_util
import probatio

from .const import (
    CATEGORY_MAX_LENGTH,
    CONF_APPLIANCE_ID,
    CONF_AREA,
    CONF_CATEGORY,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_MODEL_ID,
    CONF_NAME,
    CONF_NOTES,
    CONF_PURCHASE_DATE,
    CONF_PURCHASE_PRICE,
    CONF_RETAILER,
    CONF_SERIAL_NUMBER,
    CONF_WARRANTY_END,
    CONF_WARRANTY_MONTHS,
    CONF_WEBSITE,
    SUBENTRY_TYPE_APPLIANCE,
    WEBSITE_MAX_LENGTH,
)
from .devices import async_apply_appliance_changes
from .runtime import BinderRuntime
from .validation import clean_appliance_input, validate_input

_LOGGER = logging.getLogger(__name__)

_SHORT_TEXT = 200
_NOTES_TEXT = 5000


def _text(limit: int) -> Any:
    return probatio.Any(None, probatio.All(str, probatio.Length(max=limit)))


# The fields the panel may send. Every field is optional so the same schema
# serves add and edit; a missing field clears the value on edit.
FIELD_SCHEMA: VolDictType = {
    probatio.Optional(CONF_NAME): _text(_SHORT_TEXT),
    probatio.Optional(CONF_CATEGORY): _text(_SHORT_TEXT),
    probatio.Optional(CONF_MANUFACTURER): _text(_SHORT_TEXT),
    probatio.Optional(CONF_MODEL): _text(_SHORT_TEXT),
    probatio.Optional(CONF_MODEL_ID): _text(_SHORT_TEXT),
    probatio.Optional(CONF_SERIAL_NUMBER): _text(_SHORT_TEXT),
    probatio.Optional(CONF_AREA): _text(_SHORT_TEXT),
    probatio.Optional(CONF_PURCHASE_DATE): _text(_SHORT_TEXT),
    probatio.Optional(CONF_PURCHASE_PRICE): probatio.Any(
        None, probatio.All(probatio.Coerce(float), probatio.Range(min=0, max=1e9))
    ),
    probatio.Optional(CONF_RETAILER): _text(_SHORT_TEXT),
    probatio.Optional(CONF_WARRANTY_MONTHS): probatio.Any(
        None, probatio.All(int, probatio.Range(min=0, max=240))
    ),
    probatio.Optional(CONF_WARRANTY_END): _text(_SHORT_TEXT),
    probatio.Optional(CONF_WEBSITE): _text(WEBSITE_MAX_LENGTH),
    probatio.Optional(CONF_NOTES): _text(_NOTES_TEXT),
}

_FIELD_NAMES = tuple(str(key) for key in FIELD_SCHEMA)
_DATE_FIELDS = (CONF_PURCHASE_DATE, CONF_WARRANTY_END)

MESSAGES = {
    "name_required": "Enter a name.",
    "invalid_date": "Enter dates as YYYY-MM-DD.",
    "warranty_end_before_purchase": (
        "The warranty end date is before the purchase date."
    ),
    "unknown_area": "That area does not exist.",
    "invalid_website": "Enter a web address such as the maker's support page.",
    "invalid_category": (
        f"Enter a category of up to {CATEGORY_MAX_LENGTH} characters on one line."
    ),
}


class ApplianceInputError(Exception):
    """A field failed validation. `code` names the reason, `field` the field."""

    def __init__(self, field: str, code: str) -> None:
        """Record which field failed and why."""
        super().__init__(MESSAGES[code])
        self.field = field
        self.code = code
        self.message = MESSAGES[code]


@callback
def prepare_appliance_data(
    hass: HomeAssistant, runtime: BinderRuntime, fields: Mapping[str, Any]
) -> dict[str, Any]:
    """Turn panel fields into subentry data, or raise ApplianceInputError.

    Mirrors what the subentry flow does with the form: strip text, drop empty
    values, normalise numbers, then cross-check the dates.
    """
    user_input = {key: fields.get(key) for key in _FIELD_NAMES}
    data = clean_appliance_input(user_input, runtime.categories_in_use())
    if CONF_NAME not in data:
        raise ApplianceInputError(CONF_NAME, "name_required")
    data.setdefault(CONF_CATEGORY, "other")
    for key in _DATE_FIELDS:
        if key in data and dt_util.parse_date(str(data[key])) is None:
            raise ApplianceInputError(key, "invalid_date")
    if CONF_AREA in data and ar.async_get(hass).async_get_area(data[CONF_AREA]) is None:
        raise ApplianceInputError(CONF_AREA, "unknown_area")
    if errors := validate_input(data):
        field, code = next(iter(errors.items()))
        raise ApplianceInputError(field, code)
    return data


async def async_create_appliance(
    hass: HomeAssistant, runtime: BinderRuntime, fields: Mapping[str, Any]
) -> str:
    """Add an appliance with its device and entities. Returns its appliance_id."""
    data = prepare_appliance_data(hass, runtime, fields)
    appliance_id: str = ulid_util.ulid_now()
    data[CONF_APPLIANCE_ID] = appliance_id
    subentry = ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type=SUBENTRY_TYPE_APPLIANCE,
        title=data[CONF_NAME],
        unique_id=None,
    )
    hass.config_entries.async_add_subentry(runtime.entry, subentry)
    _LOGGER.info("Added appliance %s from the panel", data[CONF_NAME])
    await async_apply_appliance_changes(hass, runtime.entry, runtime)
    return appliance_id


async def async_update_appliance(
    hass: HomeAssistant,
    runtime: BinderRuntime,
    appliance_id: str,
    fields: Mapping[str, Any],
) -> bool:
    """Replace an appliance's details. Returns whether anything changed."""
    subentry = runtime.subentry_for(appliance_id)
    if subentry is None:
        raise KeyError(appliance_id)
    data = prepare_appliance_data(hass, runtime, fields)
    data[CONF_APPLIANCE_ID] = appliance_id
    changed = hass.config_entries.async_update_subentry(
        runtime.entry, subentry, data=data, title=data[CONF_NAME]
    )
    if changed:
        _LOGGER.info("Updated appliance %s from the panel", data[CONF_NAME])
        await async_apply_appliance_changes(hass, runtime.entry, runtime)
    return changed


async def async_delete_appliance(
    hass: HomeAssistant, runtime: BinderRuntime, appliance_id: str
) -> None:
    """Delete an appliance with its files, device and entities."""
    subentry = runtime.subentry_for(appliance_id)
    if subentry is None:
        raise KeyError(appliance_id)
    _LOGGER.info("Deleting appliance %s from the panel", subentry.title)
    hass.config_entries.async_remove_subentry(runtime.entry, subentry.subentry_id)
    await async_apply_appliance_changes(hass, runtime.entry, runtime)
