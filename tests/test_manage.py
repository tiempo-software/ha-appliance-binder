"""Adding, editing and deleting appliances from the panel."""

from http import HTTPStatus
import io
import json
import time
from unittest.mock import patch
import zipfile

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator, WebSocketGenerator

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.const import (
    API_EXPORT_PATH,
    CONF_APPLIANCE_ID,
    DOMAIN,
    OPT_ADMIN_ONLY_WRITES,
)

from .conftest import DISHWASHER_ID, FURNACE_ID, MINIMAL_PDF, get_device


async def _add_pdf(
    hass: HomeAssistant, entry: MockConfigEntry, appliance_id: str, name: str
):
    runtime = entry.runtime_data
    src = runtime.root / fs.TMP_DIRNAME / "u.bin"
    src.write_bytes(MINIMAL_PDF)
    return await runtime.async_ingest_path(hass, appliance_id, src, name, "manual")


async def _call(ws, message: dict):
    await ws.send_json_auto_id(message)
    return await ws.receive_json()


async def test_create_appliance(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    before = setup_entry.runtime_data
    ws = await hass_ws_client(hass)
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/create",
            "name": "  Range  ",
            "category": "range",
            "manufacturer": "GE",
            "model": "",
            "area": kitchen.id,
            "purchase_date": "2025-01-15",
            "purchase_price": "1299.999",
            "warranty_months": 12,
            "notes": None,
        },
    )
    assert msg["success"], msg
    appliance_id = msg["result"]["appliance_id"]

    # Applied in place: the same runtime already knows it when the answer comes.
    assert setup_entry.state is ConfigEntryState.LOADED
    runtime = setup_entry.runtime_data
    assert runtime is before
    appliance = runtime.appliance(appliance_id)
    assert appliance is not None
    assert appliance.name == "Range"
    assert appliance.manufacturer == "GE"
    assert appliance.model is None
    assert appliance.purchase_price == 1300.0
    assert appliance.area_id == kitchen.id

    subentry = runtime.subentry_for(appliance_id)
    assert subentry is not None
    assert subentry.title == "Range"
    assert subentry.data[CONF_APPLIANCE_ID] == appliance_id
    assert "notes" not in subentry.data
    assert "model" not in subentry.data

    # Same device and entities as the Settings path.
    device = get_device(hass, setup_entry, appliance_id)
    assert device is not None
    assert device.manufacturer == "GE"
    assert device.area_id == kitchen.id
    # Home Assistant prefixes the area to the entity id, as for any device.
    assert hass.states.get("sensor.kitchen_range_warranty_end").state == "2026-01-15"
    assert hass.states.get("sensor.appliance_binder_appliances").state == "3"

    msg = await _call(ws, {"type": "appliance_binder/appliances"})
    assert [a["name"] for a in msg["result"]] == ["Dishwasher", "Furnace", "Range"]


async def test_website(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    ws = await hass_ws_client(hass)
    # An address typed without a scheme gets https.
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/create",
            "name": "Kettle",
            "website": " www.example.com/kettle ",
        },
    )
    assert msg["success"], msg
    appliance = setup_entry.runtime_data.appliance(msg["result"]["appliance_id"])
    assert appliance.website == "https://www.example.com/kettle"

    msg = await _call(ws, {"type": "appliance_binder/appliances"})
    kettle = next(a for a in msg["result"] if a["name"] == "Kettle")
    assert kettle["website"] == "https://www.example.com/kettle"

    # A host with a port is not a scheme.
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/create",
            "name": "Mixer",
            "website": "www.example.com:8080/support",
        },
    )
    assert msg["success"], msg
    mixer = setup_entry.runtime_data.appliance(msg["result"]["appliance_id"])
    assert mixer.website == "https://www.example.com:8080/support"

    # Anything but http(s) with a host is refused, scripts included.
    for website in (
        "javascript:alert(1)",
        "ftp://example.com/manual.pdf",
        "https://",
        "https://exa mple.com",
        "not a url",
    ):
        msg = await _call(
            ws,
            {
                "type": "appliance_binder/appliances/create",
                "name": "Toaster",
                "website": website,
            },
        )
        assert not msg["success"], website
        assert msg["error"]["code"] == "invalid_input"
        assert msg["error"]["message"].startswith("Enter a web address")

    # Clearing it on edit removes it.
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": appliance.appliance_id,
            "name": "Kettle",
            "website": "",
        },
    )
    assert msg["success"], msg
    assert setup_entry.runtime_data.appliance(appliance.appliance_id).website is None


async def test_typed_categories(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """A category is picked from the list or typed; typed ones keep one spelling."""
    ws = await hass_ws_client(hass)

    async def create(category: str) -> str:
        msg = await _call(
            ws,
            {
                "type": "appliance_binder/appliances/create",
                "name": "X",
                "category": category,
            },
        )
        assert msg["success"], msg
        appliance = setup_entry.runtime_data.appliance(msg["result"]["appliance_id"])
        assert appliance is not None
        return appliance.category

    # Built-in categories by key or by name, in any case.
    assert await create("dishwasher") == "dishwasher"
    assert await create("Dishwasher") == "dishwasher"
    assert await create("DISHWASHER") == "dishwasher"
    assert await create("Range or cooktop") == "range"
    assert await create("air conditioner") == "air_conditioner"
    assert await create("") == "other"
    # Anything else is kept as typed, tidied, and the first spelling wins.
    assert await create("  Hot   tub ") == "Hot tub"
    assert await create("hot tub") == "Hot tub"
    assert await create("yacht") == "yacht"

    msg = await _call(ws, {"type": "appliance_binder/config"})
    assert msg["result"]["categories_in_use"] == ["Hot tub", "yacht"]

    msg = await _call(ws, {"type": "appliance_binder/appliances"})
    assert [a["category"] for a in msg["result"]].count("Hot tub") == 2


async def test_create_validation(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    ws = await hass_ws_client(hass)
    cases = [
        ({"name": "   "}, "Enter a name."),
        ({"name": "X", "purchase_date": "yesterday"}, "Enter dates as YYYY-MM-DD."),
        ({"name": "X", "area": "nowhere"}, "That area does not exist."),
        (
            {"name": "X", "purchase_date": "2025-01-01", "warranty_end": "2024-12-31"},
            "The warranty end date is before the purchase date.",
        ),
    ]
    for fields, message in cases:
        msg = await _call(ws, {"type": "appliance_binder/appliances/create", **fields})
        assert not msg["success"], fields
        assert msg["error"]["code"] == "invalid_input"
        assert msg["error"]["message"] == message

    # A category can be anything on one line, up to 60 characters.
    for category in ("Y" * 61, "snow\nblower"):
        msg = await _call(
            ws,
            {
                "type": "appliance_binder/appliances/create",
                "name": "X",
                "category": category,
            },
        )
        assert not msg["success"], category
        assert msg["error"]["code"] == "invalid_input"
        assert msg["error"]["message"] == (
            "Enter a category of up to 60 characters on one line."
        )
    # Schema-level refusal: text over the limit.
    msg = await _call(
        ws, {"type": "appliance_binder/appliances/create", "name": "X" * 201}
    )
    assert msg["error"]["code"] == "invalid_format"

    # Nothing was added.
    assert len(setup_entry.runtime_data.appliances) == 2


async def test_update_appliance(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry, DISHWASHER_ID, "Manual.pdf")
    ws = await hass_ws_client(hass)
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": DISHWASHER_ID,
            "name": "Kitchen dishwasher",
            "category": "dishwasher",
            "manufacturer": "Bosch",
            "purchase_date": "2024-03-12",
            "warranty_months": 36,
        },
    )
    assert msg["success"], msg
    assert msg["result"] == {"appliance_id": DISHWASHER_ID, "changed": True}

    runtime = setup_entry.runtime_data
    appliance = runtime.appliance(DISHWASHER_ID)
    assert appliance.name == "Kitchen dishwasher"
    assert appliance.warranty_months == 36
    # Fields left out of the message are cleared.
    assert appliance.model is None
    assert appliance.serial_number is None
    # Files survive an edit.
    assert runtime.store.get(stored.file_id) is not None
    assert appliance.files[0].file_id == stored.file_id
    device = get_device(hass, setup_entry, DISHWASHER_ID)
    assert device.name == "Kitchen dishwasher"
    assert hass.states.get("sensor.dishwasher_warranty_end").state == "2027-03-12"

    # Sending the same data again changes nothing.
    before = setup_entry.runtime_data
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": DISHWASHER_ID,
            "name": "Kitchen dishwasher",
            "category": "dishwasher",
            "manufacturer": "Bosch",
            "purchase_date": "2024-03-12",
            "warranty_months": 36,
        },
    )
    assert msg["result"]["changed"] is False
    assert setup_entry.runtime_data is before

    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": "nope",
            "name": "X",
        },
    )
    assert msg["error"]["code"] == "not_found"


async def test_edits_leave_other_appliances_alone(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """No entity goes unavailable while another appliance is added or edited."""
    changes = []

    @callback
    def _record(event: Event) -> None:
        if event.data["entity_id"].startswith(
            ("sensor.dishwasher", "binary_sensor.dishwasher", "date.dishwasher")
        ):
            changes.append(event.data["entity_id"])

    hass.bus.async_listen("state_changed", _record)
    ws = await hass_ws_client(hass)
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": FURNACE_ID,
            "name": "Furnace",
            "category": "furnace",
            "manufacturer": "Carrier",
        },
    )
    assert msg["success"], msg
    msg = await _call(ws, {"type": "appliance_binder/appliances/create", "name": "X"})
    assert msg["success"], msg
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/delete",
            "appliance_id": msg["result"]["appliance_id"],
        },
    )
    assert msg["success"], msg
    await hass.async_block_till_done()
    assert changes == []
    assert hass.states.get("sensor.dishwasher_warranty_end").state == "2026-03-12"
    assert get_device(hass, setup_entry, FURNACE_ID).manufacturer == "Carrier"


async def test_delete_appliance(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    stored = await _add_pdf(hass, setup_entry, FURNACE_ID, "Manual.pdf")
    root = setup_entry.runtime_data.root
    folder = fs.appliance_dir(root, FURNACE_ID)
    assert fs.file_path(root, stored).is_file()
    device = get_device(hass, setup_entry, FURNACE_ID)
    assert device is not None

    ws = await hass_ws_client(hass)
    msg = await _call(
        ws, {"type": "appliance_binder/appliances/delete", "appliance_id": FURNACE_ID}
    )
    assert msg["success"], msg
    assert msg["result"] == {"deleted": FURNACE_ID}

    runtime = setup_entry.runtime_data
    assert runtime.appliance(FURNACE_ID) is None
    assert runtime.subentry_for(FURNACE_ID) is None
    assert runtime.store.get(stored.file_id) is None
    assert not folder.exists()
    assert dr.async_get(hass).async_get(device.id) is None
    assert hass.states.get("sensor.furnace_warranty_end") is None
    assert hass.states.get("sensor.appliance_binder_appliances").state == "1"

    msg = await _call(
        ws, {"type": "appliance_binder/appliances/delete", "appliance_id": FURNACE_ID}
    )
    assert msg["error"]["code"] == "not_found"


async def test_delete_answers_after_files_are_gone(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Removing the subentry also fires the entry's update listener, which
    may start the deletion first. The answer must still wait for the folder."""
    stored = await _add_pdf(hass, setup_entry, FURNACE_ID, "Manual.pdf")
    root = setup_entry.runtime_data.root
    folder = fs.appliance_dir(root, FURNACE_ID)
    assert fs.file_path(root, stored).is_file()

    real_delete = fs.delete_appliance_dir

    def slow_delete(root, appliance_id):
        time.sleep(0.3)
        real_delete(root, appliance_id)

    ws = await hass_ws_client(hass)
    with patch.object(fs, "delete_appliance_dir", slow_delete):
        msg = await _call(
            ws,
            {"type": "appliance_binder/appliances/delete", "appliance_id": FURNACE_ID},
        )
    assert msg["success"], msg
    assert not folder.exists()


async def test_writes_respect_admin_only(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry, options={OPT_ADMIN_ONLY_WRITES: True}
    )
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for message in (
        {"type": "appliance_binder/appliances/create", "name": "X"},
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": DISHWASHER_ID,
            "name": "X",
        },
        {"type": "appliance_binder/appliances/delete", "appliance_id": DISHWASHER_ID},
    ):
        msg = await _call(ws, message)
        assert not msg["success"], message
        assert msg["error"]["code"] == "unauthorized"
    runtime = setup_entry.runtime_data
    assert len(runtime.appliances) == 2
    assert runtime.appliance(DISHWASHER_ID).name == "Dishwasher"

    # Without the option a non-admin user may write.
    hass.config_entries.async_update_entry(setup_entry, options={})
    await hass.async_block_till_done()
    msg = await _call(
        ws, {"type": "appliance_binder/appliances/create", "name": "Kettle"}
    )
    assert msg["success"], msg
    assert setup_entry.runtime_data.appliance(msg["result"]["appliance_id"]).name == (
        "Kettle"
    )


async def test_config_lists_areas(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    registry = ar.async_get(hass)
    kitchen = registry.async_get_or_create("Kitchen")
    basement = registry.async_get_or_create("basement")
    ws = await hass_ws_client(hass)
    msg = await _call(ws, {"type": "appliance_binder/config"})
    assert msg["result"]["areas"] == [
        {"area_id": basement.id, "name": "basement"},
        {"area_id": kitchen.id, "name": "Kitchen"},
    ]


async def test_export(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    await _add_pdf(hass, setup_entry, DISHWASHER_ID, "Manual.pdf")
    await _add_pdf(hass, setup_entry, DISHWASHER_ID, "Manual.pdf")
    await _add_pdf(hass, setup_entry, FURNACE_ID, "Furnace guide.pdf")
    basement = ar.async_get(hass).async_get_or_create("Basement")

    ws = await hass_ws_client(hass)
    msg = await _call(
        ws,
        {
            "type": "appliance_binder/appliances/update",
            "appliance_id": FURNACE_ID,
            "name": "Furnace",
            "area": basement.id,
        },
    )
    assert msg["success"], msg
    msg = await _call(ws, {"type": "appliance_binder/export/sign"})
    assert msg["success"]
    assert msg["result"]["url"].startswith(API_EXPORT_PATH)

    http = await hass_client_no_auth()
    response = await http.get(msg["result"]["url"])
    assert response.status == HTTPStatus.OK
    assert response.headers["Content-Type"] == "application/zip"
    assert response.headers["Content-Disposition"].startswith(
        'attachment; filename="appliance-binder-'
    )
    body = await response.read()
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert sorted(archive.namelist()) == [
            "Dishwasher/Manual-2.pdf",
            "Dishwasher/Manual.pdf",
            "Dishwasher/appliance.json",
            "Furnace/Furnace guide.pdf",
            "Furnace/appliance.json",
            "binder.json",
        ]
        index = json.loads(archive.read("binder.json"))
        assert [a["folder"] for a in index["appliances"]] == ["Dishwasher", "Furnace"]
        assert index["appliances"][0]["serial_number"] == "SN-12345"
        # The area is written by name, the website as stored.
        assert index["appliances"][0]["area"] is None
        assert index["appliances"][1]["area"] == "Basement"
        assert "website" in index["appliances"][0]
        furnace = json.loads(archive.read("Furnace/appliance.json"))
        assert furnace["area"] == "Basement"
        assert [f["file"] for f in index["appliances"][0]["files"]] == [
            "Manual.pdf",
            "Manual-2.pdf",
        ]
        assert archive.read("Furnace/Furnace guide.pdf") == MINIMAL_PDF

    # Unsigned and unauthenticated: refused.
    response = await http.get(API_EXPORT_PATH)
    assert response.status == HTTPStatus.UNAUTHORIZED
    # Nothing left behind.
    assert not list((setup_entry.runtime_data.root / fs.TMP_DIRNAME).glob("archive-*"))


def test_export_folders_are_unique_and_safe(tmp_path) -> None:
    from custom_components.appliance_binder.models import Appliance  # noqa: PLC0415

    appliances = [
        Appliance(
            subentry_id="a", appliance_id="1", name="Washer/Dryer", category="washer"
        ),
        Appliance(
            subentry_id="b", appliance_id="2", name="Washer_Dryer", category="dryer"
        ),
        Appliance(subentry_id="c", appliance_id="3", name="../etc", category="other"),
    ]
    dst = tmp_path / "out.zip"
    fs.build_export(tmp_path, appliances, dst, exported_at="2026-12-23T00:00:00+00:00")
    with zipfile.ZipFile(dst) as archive:
        assert sorted(archive.namelist()) == [
            "Washer_Dryer-2/appliance.json",
            "Washer_Dryer/appliance.json",
            "_etc/appliance.json",
            "binder.json",
        ]


async def test_refresh_event_after_setup(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    events = []
    hass.bus.async_listen(f"{DOMAIN}_updated", events.append)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert [e.data for e in events] == [{"appliance_id": None}]
