"""Add, edit and delete appliances from outside the config flow.

The panel lets any user with write access manage appliances. The result must
be the same as the Settings path: the same subentry data, device and entities.
So this module reuses the flow's cleaning and validation and then changes the
subentries directly. Subentry changes reload the entry (see the update
listener), and each call waits for that reload so the caller's next request
sees the new state.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from types import MappingProxyType
from typing import Any

from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util, ulid as ulid_util
import probatio

from .config_flow import clean_appliance_input, validate_dates
from .const import (
    CATEGORIES,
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
    SUBENTRY_TYPE_APPLIANCE,
)
from .runtime import BinderRuntime

_LOGGER = logging.getLogger(__name__)

# A reload normally takes well under a second. Past this we answer anyway.
RELOAD_TIMEOUT = 30

_SHORT_TEXT = 200
_NOTES_TEXT = 5000


def _text(limit: int) -> Any:
    return probatio.Any(None, probatio.All(str, probatio.Length(max=limit)))


# The fields the panel may send. Every field is optional so the same schema
# serves add and edit; a missing field clears the value on edit.
FIELD_SCHEMA: dict[Any, Any] = {
    probatio.Optional(CONF_NAME): _text(_SHORT_TEXT),
    probatio.Optional(CONF_CATEGORY): probatio.Any(None, probatio.In(CATEGORIES)),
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
    hass: HomeAssistant, fields: Mapping[str, Any]
) -> dict[str, Any]:
    """Turn panel fields into subentry data, or raise ApplianceInputError.

    Mirrors what the subentry flow does with the form: strip text, drop empty
    values, normalise numbers, then cross-check the dates.
    """
    user_input = {key: fields.get(key) for key in _FIELD_NAMES}
    data = clean_appliance_input(user_input)
    if CONF_NAME not in data:
        raise ApplianceInputError(CONF_NAME, "name_required")
    data.setdefault(CONF_CATEGORY, "other")
    for key in _DATE_FIELDS:
        if key in data and dt_util.parse_date(str(data[key])) is None:
            raise ApplianceInputError(key, "invalid_date")
    if CONF_AREA in data and ar.async_get(hass).async_get_area(data[CONF_AREA]) is None:
        raise ApplianceInputError(CONF_AREA, "unknown_area")
    if errors := validate_dates(data):
        field, code = next(iter(errors.items()))
        raise ApplianceInputError(field, code)
    return data


async def async_create_appliance(
    hass: HomeAssistant, runtime: BinderRuntime, fields: Mapping[str, Any]
) -> str:
    """Add an appliance and wait for it to load. Returns its appliance_id."""
    data = prepare_appliance_data(hass, fields)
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
    await _async_wait_for_reload(hass, runtime)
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
    data = prepare_appliance_data(hass, fields)
    data[CONF_APPLIANCE_ID] = appliance_id
    changed = hass.config_entries.async_update_subentry(
        runtime.entry, subentry, data=data, title=data[CONF_NAME]
    )
    if changed:
        _LOGGER.info("Updated appliance %s from the panel", data[CONF_NAME])
        await _async_wait_for_reload(hass, runtime)
    return changed


async def async_delete_appliance(
    hass: HomeAssistant, runtime: BinderRuntime, appliance_id: str
) -> None:
    """Delete an appliance with its files, device and entities."""
    subentry = runtime.subentry_for(appliance_id)
    if subentry is None:
        raise KeyError(appliance_id)
    name = subentry.title
    await runtime.async_delete_appliance_files(hass, appliance_id)
    hass.config_entries.async_remove_subentry(runtime.entry, subentry.subentry_id)
    _LOGGER.info("Deleted appliance %s from the panel", name)
    await _async_wait_for_reload(hass, runtime)


async def _async_wait_for_reload(hass: HomeAssistant, runtime: BinderRuntime) -> None:
    """Wait until the entry has reloaded with a new runtime.

    The update listener schedules the reload; we only watch for it to finish.
    A reload that fails (storage gone, for example) also ends the wait.
    """
    entry = runtime.entry
    done: asyncio.Future[None] = hass.loop.create_future()

    @callback
    def _check() -> None:
        if done.done():
            return
        if entry.state is ConfigEntryState.LOADED:
            if getattr(entry, "runtime_data", None) is not runtime:
                done.set_result(None)
        elif entry.state in (
            ConfigEntryState.SETUP_ERROR,
            ConfigEntryState.SETUP_RETRY,
        ):
            done.set_result(None)

    unsubscribe = entry.async_on_state_change(_check)
    try:
        _check()
        async with asyncio.timeout(RELOAD_TIMEOUT):
            await done
    except TimeoutError:
        _LOGGER.warning(
            "Appliance Binder did not finish reloading within %d seconds",
            RELOAD_TIMEOUT,
        )
    finally:
        unsubscribe()
