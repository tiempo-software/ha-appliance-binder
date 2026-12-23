"""Cleaning and validation of appliance fields.

Shared by the Settings form (config_flow) and the panel (manage), so both
paths store the same subentry data for the same input.
"""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any
from urllib.parse import urlsplit

from homeassistant.util import dt as dt_util

from .const import (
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
    WEBSITE_MAX_LENGTH,
)

TEXT_FIELDS = (
    CONF_NAME,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_MODEL_ID,
    CONF_SERIAL_NUMBER,
    CONF_RETAILER,
    CONF_WEBSITE,
    CONF_NOTES,
)
UPLOAD_FIELDS = (CONF_MANUAL_UPLOAD, CONF_PHOTO_UPLOAD)
# Anything that starts like a URL scheme, so a typed "javascript:" is not
# turned into https://javascript:. A scheme has no dot, so "www.example.com:8080"
# is a host with a port, not a scheme.
_HAS_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+-]*:")


def clean_appliance_input(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise form input into subentry data (without the upload fields)."""
    data: dict[str, Any] = {}
    for key, value in user_input.items():
        if key in UPLOAD_FIELDS:
            continue
        if key in TEXT_FIELDS:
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
