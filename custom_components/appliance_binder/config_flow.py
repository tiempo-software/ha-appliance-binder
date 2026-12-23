"""Config, options and appliance subentry flows."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any
from urllib.parse import urlsplit

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    AreaSelector,
    BooleanSelector,
    DateSelector,
    FileSelector,
    FileSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util, ulid as ulid_util
import probatio

from . import files as fs
from .const import (
    CATEGORIES,
    CONF_APPLIANCE_ID,
    CONF_AREA,
    CONF_CATEGORY,
    CONF_MANUAL_UPLOAD,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_MODEL_ID,
    CONF_NAME,
    CONF_NOTES,
    CONF_PHOTO_UPLOAD,
    CONF_PURCHASE_DATE,
    CONF_PURCHASE_PRICE,
    CONF_RETAILER,
    CONF_SERIAL_NUMBER,
    CONF_WARRANTY_END,
    CONF_WARRANTY_MONTHS,
    CONF_WEBSITE,
    DOMAIN,
    OPT_ADMIN_ONLY_WRITES,
    OPT_NOTIFY_WHEN_DUE,
    OPT_STORAGE_DIR,
    SUBENTRY_TYPE_APPLIANCE,
    WEBSITE_MAX_LENGTH,
)
from .runtime import ApplianceBinderConfigEntry, BinderRuntime

_TEXT_FIELDS = (
    CONF_NAME,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_MODEL_ID,
    CONF_SERIAL_NUMBER,
    CONF_RETAILER,
    CONF_WEBSITE,
    CONF_NOTES,
)
_UPLOAD_FIELDS = (CONF_MANUAL_UPLOAD, CONF_PHOTO_UPLOAD)
# Anything that starts like a URL scheme, so a typed "javascript:" is not
# turned into https://javascript:.
_HAS_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


class ApplianceBinderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create the single binder entry."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm and create the entry. There is nothing to configure yet."""
        if user_input is not None:
            return self.async_create_entry(title="Appliance Binder", data={})
        return self.async_show_form(step_id="user", data_schema=probatio.Schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        """Return the options flow."""
        return OptionsFlowHandler()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Appliances are subentries."""
        return {SUBENTRY_TYPE_APPLIANCE: ApplianceSubentryFlow}


class OptionsFlowHandler(OptionsFlow):
    """Storage location and write permissions.

    Plain OptionsFlow: the entry's update listener reloads it on any change.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the options."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options = dict(self.config_entry.options)
            chosen = (user_input.get(OPT_STORAGE_DIR) or "").strip()
            if chosen:
                try:
                    resolved = await self.hass.async_add_executor_job(
                        fs.validate_storage_dir, self.hass, chosen
                    )
                except fs.InvalidStorageDirError:
                    errors[OPT_STORAGE_DIR] = "invalid_storage_dir"
                else:
                    if not await self.hass.async_add_executor_job(resolved.is_dir):
                        errors[OPT_STORAGE_DIR] = "storage_dir_missing"
                    else:
                        options[OPT_STORAGE_DIR] = str(resolved)
            else:
                options.pop(OPT_STORAGE_DIR, None)
            options[OPT_ADMIN_ONLY_WRITES] = bool(
                user_input.get(OPT_ADMIN_ONLY_WRITES, False)
            )
            options[OPT_NOTIFY_WHEN_DUE] = bool(
                user_input.get(OPT_NOTIFY_WHEN_DUE, True)
            )
            if not errors:
                return self.async_create_entry(data=options)

        current = self.config_entry.options
        schema = probatio.Schema(
            {
                probatio.Optional(OPT_STORAGE_DIR): TextSelector(),
                probatio.Optional(OPT_ADMIN_ONLY_WRITES, default=False): (
                    BooleanSelector()
                ),
                probatio.Optional(OPT_NOTIFY_WHEN_DUE, default=True): (
                    BooleanSelector()
                ),
            }
        )
        suggested = {
            OPT_STORAGE_DIR: current.get(OPT_STORAGE_DIR, ""),
            OPT_ADMIN_ONLY_WRITES: current.get(OPT_ADMIN_ONLY_WRITES, False),
            OPT_NOTIFY_WHEN_DUE: current.get(OPT_NOTIFY_WHEN_DUE, True),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders={
                "default_dir": str(fs.default_root(self.hass)),
            },
        )


def appliance_schema() -> probatio.Schema:
    """Build the add/edit appliance form."""
    return probatio.Schema(
        {
            probatio.Required(CONF_NAME): TextSelector(),
            probatio.Required(CONF_CATEGORY, default="other"): SelectSelector(
                SelectSelectorConfig(
                    options=list(CATEGORIES),
                    translation_key="category",
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            probatio.Optional(CONF_MANUFACTURER): TextSelector(),
            probatio.Optional(CONF_MODEL): TextSelector(),
            probatio.Optional(CONF_MODEL_ID): TextSelector(),
            probatio.Optional(CONF_SERIAL_NUMBER): TextSelector(),
            probatio.Optional(CONF_AREA): AreaSelector(),
            probatio.Optional(CONF_PURCHASE_DATE): DateSelector(),
            probatio.Optional(CONF_PURCHASE_PRICE): NumberSelector(
                NumberSelectorConfig(min=0, step=0.01, mode=NumberSelectorMode.BOX)
            ),
            probatio.Optional(CONF_RETAILER): TextSelector(),
            probatio.Optional(CONF_WARRANTY_MONTHS): NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=240,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="months",
                )
            ),
            probatio.Optional(CONF_WARRANTY_END): DateSelector(),
            probatio.Optional(CONF_WEBSITE): TextSelector(
                TextSelectorConfig(type=TextSelectorType.URL)
            ),
            probatio.Optional(CONF_NOTES): TextSelector(
                TextSelectorConfig(multiline=True)
            ),
            probatio.Optional(CONF_MANUAL_UPLOAD): FileSelector(
                FileSelectorConfig(accept=".pdf,application/pdf")
            ),
            probatio.Optional(CONF_PHOTO_UPLOAD): FileSelector(
                FileSelectorConfig(accept="image/*")
            ),
        }
    )


def clean_appliance_input(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise form input into subentry data (without the upload fields)."""
    data: dict[str, Any] = {}
    for key, value in user_input.items():
        if key in _UPLOAD_FIELDS:
            continue
        if key in _TEXT_FIELDS:
            text = str(value).strip() if value is not None else ""
            if text:
                data[key] = text
            continue
        if value is None or value == "":
            continue
        data[key] = value
    if CONF_WARRANTY_MONTHS in data:
        months = int(data[CONF_WARRANTY_MONTHS])
        if months > 0:
            data[CONF_WARRANTY_MONTHS] = months
        else:
            data.pop(CONF_WARRANTY_MONTHS)
    if CONF_PURCHASE_PRICE in data:
        data[CONF_PURCHASE_PRICE] = round(float(data[CONF_PURCHASE_PRICE]), 2)
    if CONF_WEBSITE in data and not _HAS_SCHEME.match(data[CONF_WEBSITE]):
        # People type the address as the browser bar shows it, without https.
        data[CONF_WEBSITE] = f"https://{data[CONF_WEBSITE]}"
    return data


def is_web_url(value: str) -> bool:
    """Whether a string is an http or https address with a host."""
    if len(value) > WEBSITE_MAX_LENGTH or any(c.isspace() for c in value):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def validate_input(data: Mapping[str, Any]) -> dict[str, str]:
    """Check date order and the website address. Returns form errors."""
    errors: dict[str, str] = {}
    purchase = dt_util.parse_date(str(data.get(CONF_PURCHASE_DATE, "")))
    end = dt_util.parse_date(str(data.get(CONF_WARRANTY_END, "")))
    if purchase and end and end < purchase:
        errors[CONF_WARRANTY_END] = "warranty_end_before_purchase"
    if CONF_WEBSITE in data and not is_web_url(data[CONF_WEBSITE]):
        errors[CONF_WEBSITE] = "invalid_website"
    return errors


class ApplianceSubentryFlow(ConfigSubentryFlow):
    """Add or edit one appliance."""

    _appliance_id: str | None = None

    def _runtime(self) -> BinderRuntime | None:
        entry: ApplianceBinderConfigEntry = self._get_entry()
        return getattr(entry, "runtime_data", None)

    async def _async_handle_uploads(
        self,
        hass: HomeAssistant,
        runtime: BinderRuntime,
        appliance_id: str,
        user_input: dict[str, Any],
        errors: dict[str, str],
    ) -> None:
        """Move the form's uploads into storage, recording errors per field."""
        for field, document_type in (
            (CONF_MANUAL_UPLOAD, "manual"),
            (CONF_PHOTO_UPLOAD, None),
        ):
            upload_id = user_input.get(field)
            if not upload_id:
                continue
            try:
                await runtime.async_ingest_upload(
                    hass, appliance_id, upload_id, None, document_type
                )
            except fs.UnsupportedFileTypeError:
                errors[field] = "unsupported_file_type"
            except fs.UploadTooLargeError:
                errors[field] = "file_too_large"
            except ValueError:
                # The upload expired or was already consumed.
                errors[field] = "upload_missing"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add an appliance."""
        runtime = self._runtime()
        if runtime is None:
            return self.async_abort(reason="entry_not_loaded")
        if self._appliance_id is None:
            self._appliance_id = ulid_util.ulid_now()

        errors: dict[str, str] = {}
        if user_input is not None:
            data = clean_appliance_input(user_input)
            errors = validate_input(data)
            if not errors:
                await self._async_handle_uploads(
                    self.hass, runtime, self._appliance_id, user_input, errors
                )
            if not errors:
                data[CONF_APPLIANCE_ID] = self._appliance_id
                return self.async_create_entry(title=data[CONF_NAME], data=data)

        schema = appliance_schema()
        if user_input is not None:
            shown = {k: v for k, v in user_input.items() if k not in _UPLOAD_FIELDS}
            schema = self.add_suggested_values_to_schema(schema, shown)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edit an appliance."""
        runtime = self._runtime()
        if runtime is None:
            return self.async_abort(reason="entry_not_loaded")
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        appliance_id: str = subentry.data[CONF_APPLIANCE_ID]

        errors: dict[str, str] = {}
        if user_input is not None:
            data = clean_appliance_input(user_input)
            errors = validate_input(data)
            if not errors:
                await self._async_handle_uploads(
                    self.hass, runtime, appliance_id, user_input, errors
                )
            if not errors:
                data[CONF_APPLIANCE_ID] = appliance_id
                return self.async_update_and_abort(
                    entry, subentry, title=data[CONF_NAME], data=data
                )

        shown: dict[str, Any] = dict(subentry.data)
        if user_input is not None:
            shown = {k: v for k, v in user_input.items() if k not in _UPLOAD_FIELDS}
        shown.pop(CONF_APPLIANCE_ID, None)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(appliance_schema(), shown),
            errors=errors,
        )
