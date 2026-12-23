"""WebSocket commands."""

from http import HTTPStatus

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator, WebSocketGenerator

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.const import OPT_ADMIN_ONLY_WRITES

from .conftest import DISHWASHER_ID, FURNACE_ID, MINIMAL_PDF


async def _add_pdf(
    hass: HomeAssistant, entry: MockConfigEntry, appliance_id: str = DISHWASHER_ID
):
    runtime = entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    return await runtime.async_ingest_path(
        hass, appliance_id, src, "Manual.pdf", "manual"
    )


async def test_config_and_list(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": "appliance_binder/config"})
    msg = await client.receive_json()
    assert msg["success"]
    assert msg["result"]["can_write"] is True
    assert msg["result"]["is_default_root"] is True
    assert msg["result"]["help_url"] == (
        "https://github.com/tiempo-software/ha-appliance-binder#help"
    )
    # Neither the server path nor the entry id is sent to the browser.
    assert "storage_root" not in msg["result"]
    assert "entry_id" not in msg["result"]

    await client.send_json_auto_id({"type": "appliance_binder/appliances"})
    msg = await client.receive_json()
    assert msg["success"]
    names = [a["name"] for a in msg["result"]]
    assert names == ["Dishwasher", "Furnace"]
    dishwasher = msg["result"][0]
    assert dishwasher["appliance_id"] == DISHWASHER_ID
    assert dishwasher["warranty_end"] == "2026-03-12"
    assert dishwasher["files"][0]["file_id"] == stored.file_id
    assert dishwasher["files"][0]["original_name"] == "Manual.pdf"


async def test_sign_and_fetch(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id(
        {"type": "appliance_binder/files/sign", "file_id": stored.file_id}
    )
    msg = await ws.receive_json()
    assert msg["success"]
    assert msg["result"]["expires_in"] == 1800
    url = msg["result"]["url"]
    assert "authSig=" in url

    # The signed URL works with no Authorization header, as the panel needs.
    http = await hass_client_no_auth()
    response = await http.get(url)
    assert response.status == HTTPStatus.OK
    assert await response.read() == MINIMAL_PDF

    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/sign",
            "file_id": stored.file_id,
            "download": True,
        }
    )
    msg = await ws.receive_json()
    response = await http.get(msg["result"]["url"])
    assert response.headers["Content-Disposition"].startswith("attachment")

    await ws.send_json_auto_id(
        {"type": "appliance_binder/archive/sign", "appliance_id": DISHWASHER_ID}
    )
    msg = await ws.receive_json()
    assert msg["success"]
    response = await http.get(msg["result"]["url"])
    assert response.status == HTTPStatus.OK
    assert response.headers["Content-Type"] == "application/zip"

    await ws.send_json_auto_id(
        {"type": "appliance_binder/files/sign", "file_id": "nope"}
    )
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"


async def test_delete_file(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry, FURNACE_ID)
    path = fs.file_path(setup_entry.runtime_data.root, stored)
    assert path.is_file()
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id(
        {"type": "appliance_binder/files/delete", "file_id": stored.file_id}
    )
    msg = await ws.receive_json()
    assert msg["success"]
    assert msg["result"] == {"deleted": stored.file_id}
    assert not path.exists()
    assert setup_entry.runtime_data.store.get(stored.file_id) is None

    await ws.send_json_auto_id(
        {"type": "appliance_binder/files/delete", "file_id": stored.file_id}
    )
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_found"


async def test_update_file(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    png_bytes: bytes,
) -> None:
    runtime = setup_entry.runtime_data
    stored = await _add_pdf(hass, setup_entry)
    path = fs.file_path(runtime.root, stored)
    ws = await hass_ws_client(hass)

    # Rename and relabel in one go. The file on disk keeps its generated name.
    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/update",
            "file_id": stored.file_id,
            "name": "  Owner manual 2nd edition  ",
            "document_type": "warranty",
        }
    )
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert msg["result"]["original_name"] == "Owner manual 2nd edition"
    assert msg["result"]["document_type"] == "warranty"
    assert path.is_file()
    assert runtime.store.get(stored.file_id).original_name == "Owner manual 2nd edition"
    appliance = runtime.appliance(DISHWASHER_ID)
    assert appliance.documents[0].document_type == "warranty"

    # Only the fields sent change.
    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/update",
            "file_id": stored.file_id,
            "document_type": "receipt",
        }
    )
    msg = await ws.receive_json()
    assert msg["result"]["original_name"] == "Owner manual 2nd edition"
    assert msg["result"]["document_type"] == "receipt"

    # A download is called by the new name, with the extension added.
    stored = runtime.store.get(stored.file_id)
    assert fs.safe_download_name(stored.original_name, stored.extension) == (
        "Owner manual 2nd edition.pdf"
    )

    # A photo can be renamed but has no document type.
    src = runtime.root / fs.TMP_DIRNAME / "p.bin"
    src.write_bytes(png_bytes)
    photo = await runtime.async_ingest_path(hass, DISHWASHER_ID, src, "IMG_1.png", None)
    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/update",
            "file_id": photo.file_id,
            "name": "Rating plate",
            "document_type": "manual",
        }
    )
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert msg["result"]["original_name"] == "Rating plate"
    assert msg["result"]["document_type"] is None

    # Refusals: blank name, unknown type, unknown file.
    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/update",
            "file_id": stored.file_id,
            "name": "   ",
        }
    )
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_input"
    assert msg["error"]["message"] == "Enter a name."
    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/update",
            "file_id": stored.file_id,
            "document_type": "poem",
        }
    )
    msg = await ws.receive_json()
    assert msg["error"]["code"] == "invalid_format"
    await ws.send_json_auto_id(
        {"type": "appliance_binder/files/update", "file_id": "nope", "name": "X"}
    )
    msg = await ws.receive_json()
    assert msg["error"]["code"] == "not_found"


async def test_update_file_admin_only(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    stored = await _add_pdf(hass, setup_entry)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json_auto_id(
        {
            "type": "appliance_binder/files/update",
            "file_id": stored.file_id,
            "name": "Mine now",
        }
    )
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"
    assert setup_entry.runtime_data.store.get(stored.file_id).original_name == (
        "Manual.pdf"
    )


async def test_delete_file_admin_only(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    stored = await _add_pdf(hass, setup_entry)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json_auto_id({"type": "appliance_binder/config"})
    msg = await ws.receive_json()
    assert msg["result"]["can_write"] is False
    await ws.send_json_auto_id(
        {"type": "appliance_binder/files/delete", "file_id": stored.file_id}
    )
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"
    assert setup_entry.runtime_data.store.get(stored.file_id) is not None


async def test_not_loaded(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    # Load then unload so the commands are registered but no runtime exists.
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "appliance_binder/appliances"})
    msg = await ws.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "not_loaded"
