"""WebSocket commands used by the panel."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback
import probatio

from .const import API_ARCHIVE_PATH, API_FILES_PATH, DOMAIN, SIGNED_URL_LIFETIME
from .runtime import get_runtime

ERR_NOT_LOADED = "not_loaded"


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/config"})
@callback
def ws_config(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return what the panel needs to know about this install."""
    runtime = get_runtime(hass)
    if runtime is None:
        connection.send_error(msg["id"], ERR_NOT_LOADED, "Appliance Binder not loaded")
        return
    connection.send_result(
        msg["id"],
        {
            "can_write": runtime.can_write(connection.user),
            "storage_root": str(runtime.root),
            "is_default_root": runtime.is_default_root,
            "entry_id": runtime.entry.entry_id,
        },
    )


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/appliances"})
@callback
def ws_appliances(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """List every appliance with its files."""
    runtime = get_runtime(hass)
    if runtime is None:
        connection.send_error(msg["id"], ERR_NOT_LOADED, "Appliance Binder not loaded")
        return
    connection.send_result(
        msg["id"],
        sorted(
            (runtime.serialize(hass, a) for a in runtime.appliances.values()),
            key=lambda a: (a["area_name"] or "", a["name"].lower()),
        ),
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/files/sign",
        probatio.Required("file_id"): str,
        probatio.Optional("download", default=False): bool,
    }
)
@callback
def ws_sign_file(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return a short-lived signed URL for a file."""
    runtime = get_runtime(hass)
    if runtime is None:
        connection.send_error(msg["id"], ERR_NOT_LOADED, "Appliance Binder not loaded")
        return
    stored = runtime.store.get(msg["file_id"])
    if stored is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown file")
        return
    path = f"{API_FILES_PATH}/{stored.file_id}"
    if msg["download"]:
        path = f"{path}?download=1"
    connection.send_result(
        msg["id"],
        {
            "url": async_sign_path(hass, path, SIGNED_URL_LIFETIME),
            "expires_in": int(SIGNED_URL_LIFETIME.total_seconds()),
        },
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/archive/sign",
        probatio.Required("appliance_id"): str,
    }
)
@callback
def ws_sign_archive(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return a short-lived signed URL for an appliance's ZIP."""
    runtime = get_runtime(hass)
    if runtime is None:
        connection.send_error(msg["id"], ERR_NOT_LOADED, "Appliance Binder not loaded")
        return
    if runtime.appliance(msg["appliance_id"]) is None:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown appliance"
        )
        return
    path = f"{API_ARCHIVE_PATH}/{msg['appliance_id']}/archive"
    connection.send_result(
        msg["id"], {"url": async_sign_path(hass, path, SIGNED_URL_LIFETIME)}
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/files/delete",
        probatio.Required("file_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete_file(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete one file."""
    runtime = get_runtime(hass)
    if runtime is None:
        connection.send_error(msg["id"], ERR_NOT_LOADED, "Appliance Binder not loaded")
        return
    if not runtime.can_write(connection.user):
        connection.send_error(
            msg["id"], websocket_api.ERR_UNAUTHORIZED, "Not allowed to delete files"
        )
        return
    stored = await runtime.async_delete_file(hass, msg["file_id"])
    if stored is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown file")
        return
    connection.send_result(msg["id"], {"deleted": stored.file_id})


COMMANDS = (ws_config, ws_appliances, ws_sign_file, ws_sign_archive, ws_delete_file)
