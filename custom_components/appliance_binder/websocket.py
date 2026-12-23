"""WebSocket commands used by the panel."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
import probatio

from . import manage
from .const import (
    API_ARCHIVE_PATH,
    API_EXPORT_PATH,
    API_FILES_PATH,
    DOMAIN,
    SIGNED_URL_LIFETIME,
)
from .runtime import BinderRuntime, get_runtime

ERR_NOT_LOADED = "not_loaded"
ERR_INVALID_INPUT = "invalid_input"
_NOT_LOADED_MESSAGE = "Appliance Binder not loaded"


def _runtime_or_error(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> BinderRuntime | None:
    """Return the runtime, or answer the message with not_loaded."""
    runtime = get_runtime(hass)
    if runtime is None:
        connection.send_error(msg["id"], ERR_NOT_LOADED, _NOT_LOADED_MESSAGE)
    return runtime


def _writable_runtime_or_error(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> BinderRuntime | None:
    """Return the runtime if this user may change things, else answer with an error."""
    runtime = _runtime_or_error(hass, connection, msg)
    if runtime is None:
        return None
    if not runtime.can_write(connection.user):
        connection.send_error(
            msg["id"],
            websocket_api.ERR_UNAUTHORIZED,
            "Only administrators can change appliances on this Home Assistant",
        )
        return None
    return runtime


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/config"})
@callback
def ws_config(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return what the panel needs to know about this install."""
    runtime = _runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    areas = sorted(
        (
            {"area_id": a.id, "name": a.name}
            for a in ar.async_get(hass).async_list_areas()
        ),
        key=lambda a: a["name"].lower(),
    )
    connection.send_result(
        msg["id"],
        {
            "can_write": runtime.can_write(connection.user),
            "is_default_root": runtime.is_default_root,
            "entry_id": runtime.entry.entry_id,
            "areas": areas,
        },
    )


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/appliances"})
@callback
def ws_appliances(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """List every appliance with its files."""
    runtime = _runtime_or_error(hass, connection, msg)
    if runtime is None:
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
    runtime = _runtime_or_error(hass, connection, msg)
    if runtime is None:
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
    runtime = _runtime_or_error(hass, connection, msg)
    if runtime is None:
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
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    stored = await runtime.async_delete_file(hass, msg["file_id"])
    if stored is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown file")
        return
    connection.send_result(msg["id"], {"deleted": stored.file_id})


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/export/sign"})
@callback
def ws_sign_export(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return a short-lived signed URL for the whole-binder ZIP."""
    if _runtime_or_error(hass, connection, msg) is None:
        return
    connection.send_result(
        msg["id"], {"url": async_sign_path(hass, API_EXPORT_PATH, SIGNED_URL_LIFETIME)}
    )


@websocket_api.websocket_command(
    {probatio.Required("type"): f"{DOMAIN}/appliances/create", **manage.FIELD_SCHEMA}
)
@websocket_api.async_response
async def ws_create_appliance(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add an appliance. Answers once the new appliance is loaded."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    try:
        appliance_id = await manage.async_create_appliance(hass, runtime, msg)
    except manage.ApplianceInputError as err:
        connection.send_error(msg["id"], ERR_INVALID_INPUT, err.message)
        return
    connection.send_result(msg["id"], {"appliance_id": appliance_id})


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/appliances/update",
        probatio.Required("appliance_id"): str,
        **manage.FIELD_SCHEMA,
    }
)
@websocket_api.async_response
async def ws_update_appliance(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Replace an appliance's details. Answers once the change is loaded."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    try:
        changed = await manage.async_update_appliance(
            hass, runtime, msg["appliance_id"], msg
        )
    except KeyError:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown appliance"
        )
        return
    except manage.ApplianceInputError as err:
        connection.send_error(msg["id"], ERR_INVALID_INPUT, err.message)
        return
    connection.send_result(
        msg["id"], {"appliance_id": msg["appliance_id"], "changed": changed}
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/appliances/delete",
        probatio.Required("appliance_id"): str,
    }
)
@websocket_api.async_response
async def ws_delete_appliance(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete an appliance with its files. Answers once it is gone."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    try:
        await manage.async_delete_appliance(hass, runtime, msg["appliance_id"])
    except KeyError:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown appliance"
        )
        return
    connection.send_result(msg["id"], {"deleted": msg["appliance_id"]})


COMMANDS = (
    ws_config,
    ws_appliances,
    ws_sign_file,
    ws_sign_archive,
    ws_sign_export,
    ws_delete_file,
    ws_create_appliance,
    ws_update_appliance,
    ws_delete_appliance,
)
