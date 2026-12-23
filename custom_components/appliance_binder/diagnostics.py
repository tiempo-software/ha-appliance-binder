"""Diagnostics with personal details redacted."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import (
    CONF_NOTES,
    CONF_PURCHASE_PRICE,
    CONF_RETAILER,
    CONF_SERIAL_NUMBER,
    OPT_STORAGE_DIR,
)
from .runtime import ApplianceBinderConfigEntry

TO_REDACT = {
    CONF_SERIAL_NUMBER,
    CONF_PURCHASE_PRICE,
    CONF_RETAILER,
    CONF_NOTES,
    OPT_STORAGE_DIR,
    "original_name",
    "storage_root",
    # A task's history entries: what was done is personal detail too.
    "note",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ApplianceBinderConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for the binder."""
    runtime = entry.runtime_data
    return async_redact_data(
        {
            "entry": entry.as_dict(),
            "storage_root": str(runtime.root),
            "is_default_root": runtime.is_default_root,
            "appliances": [
                runtime.serialize(hass, a) for a in runtime.appliances.values()
            ],
            "file_count": len(runtime.store.files),
        },
        TO_REDACT,
    )
