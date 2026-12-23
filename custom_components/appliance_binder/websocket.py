"""WebSocket commands used by the panel."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar, config_validation as cv
from homeassistant.loader import async_get_loaded_integration
import probatio

from . import manage
from .const import (
    API_ARCHIVE_PATH,
    API_EXPORT_PATH,
    API_FILES_PATH,
    DOCUMENT_TYPES,
    DOMAIN,
    SIGNED_URL_LIFETIME,
    SUGGESTED_TASKS,
    TASK_MAX_INTERVAL_DAYS,
)
from .runtime import BinderRuntime, get_runtime, serialize_task

ERR_NOT_LOADED = "not_loaded"
ERR_INVALID_INPUT = "invalid_input"
_NOT_LOADED_MESSAGE = "Appliance Binder is not running. Check its storage folder."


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
            "Only administrators can make changes",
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
    # The panel's Help link. The manifest's documentation URL is the same
    # page Home Assistant links from the integration's page in Settings.
    docs = async_get_loaded_integration(hass, DOMAIN).documentation or ""
    connection.send_result(
        msg["id"],
        {
            "can_write": runtime.can_write(connection.user),
            "help_url": f"{docs}#help" if docs else "",
            "is_default_root": runtime.is_default_root,
            "storage": {**runtime.storage().as_dict(), "free_bytes": runtime.disk_free},
            "areas": areas,
            "categories_in_use": runtime.categories_in_use(),
            "suggested_tasks": {
                category: [{"name": n, "interval_days": d} for n, d in tasks]
                for category, tasks in SUGGESTED_TASKS.items()
            },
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


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/files/update",
        probatio.Required("file_id"): str,
        probatio.Optional("name"): probatio.All(str, probatio.Length(min=1, max=255)),
        probatio.Optional("document_type"): probatio.In(DOCUMENT_TYPES),
    }
)
@websocket_api.async_response
async def ws_update_file(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Rename a file or change a document's type. Only the fields sent change."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    if "name" in msg and not msg["name"].strip():
        connection.send_error(msg["id"], ERR_INVALID_INPUT, "Enter a name.")
        return
    fields = {k: msg[k] for k in ("name", "document_type") if k in msg}
    stored = await runtime.async_update_file(hass, msg["file_id"], **fields)
    if stored is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown file")
        return
    connection.send_result(msg["id"], stored.as_dict())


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


_TASK_NAME = probatio.All(str, probatio.Length(min=1, max=200))
_INTERVAL = probatio.All(int, probatio.Range(min=1, max=TASK_MAX_INTERVAL_DAYS))
_OPT_DATE = probatio.Any(None, cv.date)
_OPT_TEXT = probatio.Any(None, probatio.All(str, probatio.Length(max=2000)))


def _send_service_error(
    connection: websocket_api.ActiveConnection, msg_id: int, err: ServiceValidationError
) -> None:
    connection.send_error(
        msg_id,
        ERR_INVALID_INPUT,
        str(err),
        translation_domain=err.translation_domain,
        translation_key=err.translation_key,
        translation_placeholders=err.translation_placeholders,
    )


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/tasks/add",
        probatio.Required("appliance_id"): str,
        probatio.Required("name"): _TASK_NAME,
        probatio.Required("interval_days"): _INTERVAL,
        probatio.Optional("last_done", default=None): _OPT_DATE,
        probatio.Optional("notes", default=None): _OPT_TEXT,
    }
)
@websocket_api.async_response
async def ws_add_task(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add a maintenance task to an appliance."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    try:
        task = await runtime.async_add_task(
            hass,
            msg["appliance_id"],
            msg["name"],
            msg["interval_days"],
            last_done=msg["last_done"],
            notes=msg["notes"],
        )
    except ServiceValidationError as err:
        _send_service_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], serialize_task(task))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/tasks/update",
        probatio.Required("task_id"): str,
        probatio.Optional("name"): _TASK_NAME,
        probatio.Optional("interval_days"): _INTERVAL,
        probatio.Optional("last_done"): _OPT_DATE,
        probatio.Optional("notes"): _OPT_TEXT,
    }
)
@websocket_api.async_response
async def ws_update_task(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change a task. Only the fields sent are changed."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    fields = {
        k: msg[k] for k in ("name", "interval_days", "last_done", "notes") if k in msg
    }
    try:
        task = await runtime.async_update_task(hass, msg["task_id"], **fields)
    except ServiceValidationError as err:
        _send_service_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], serialize_task(task))


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/tasks/remove",
        probatio.Required("task_id"): str,
    }
)
@websocket_api.async_response
async def ws_remove_task(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remove a task and its history."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    try:
        await runtime.async_remove_task(hass, msg["task_id"])
    except ServiceValidationError as err:
        _send_service_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"removed": msg["task_id"]})


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/tasks/log",
        probatio.Required("task_id"): str,
        probatio.Optional("done_on", default=None): _OPT_DATE,
        probatio.Optional("note", default=None): _OPT_TEXT,
    }
)
@websocket_api.async_response
async def ws_log_task(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Record a task as done."""
    runtime = _writable_runtime_or_error(hass, connection, msg)
    if runtime is None:
        return
    try:
        task = await runtime.async_log_task(
            hass, msg["task_id"], msg["done_on"], msg["note"]
        )
    except ServiceValidationError as err:
        _send_service_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], serialize_task(task))


COMMANDS = (
    ws_config,
    ws_appliances,
    ws_sign_file,
    ws_sign_archive,
    ws_sign_export,
    ws_delete_file,
    ws_update_file,
    ws_create_appliance,
    ws_update_appliance,
    ws_delete_appliance,
    ws_add_task,
    ws_update_task,
    ws_remove_task,
    ws_log_task,
)
