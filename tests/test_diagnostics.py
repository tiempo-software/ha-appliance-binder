"""Diagnostics redaction."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.appliance_binder import files as fs

from .conftest import DISHWASHER_ID, MINIMAL_PDF


async def test_diagnostics_redacts(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    runtime = setup_entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    await runtime.async_ingest_path(
        hass, DISHWASHER_ID, src, "Secret receipt.pdf", "receipt"
    )
    task = await runtime.async_add_task(hass, DISHWASHER_ID, "Clean filter", 30)
    await runtime.async_log_task(hass, task.task_id, note="Bought at Costco")

    result = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)
    dumped = str(result)
    assert "SN-12345" not in dumped
    assert "Secret receipt.pdf" not in dumped
    assert "Costco" not in dumped
    assert str(runtime.root) not in dumped
    assert result["file_count"] == 1
    dishwasher = next(
        a for a in result["appliances"] if a["appliance_id"] == DISHWASHER_ID
    )
    assert dishwasher["serial_number"] == "**REDACTED**"
    assert dishwasher["files"][0]["original_name"] == "**REDACTED**"
    assert dishwasher["model"] == "SHPM88Z75N"
