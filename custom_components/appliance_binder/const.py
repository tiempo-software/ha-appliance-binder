"""Constants for the Appliance Binder integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "appliance_binder"

SUBENTRY_TYPE_APPLIANCE: Final = "appliance"

# Subentry data keys (the appliance form).
# appliance_id is a ULID generated when the appliance is added. It keys the file
# folder and the device identifier, so files can be stored before the subentry
# itself exists.
CONF_APPLIANCE_ID: Final = "appliance_id"
CONF_NAME: Final = "name"
CONF_CATEGORY: Final = "category"
CONF_MANUFACTURER: Final = "manufacturer"
CONF_MODEL: Final = "model"
CONF_MODEL_ID: Final = "model_id"
CONF_SERIAL_NUMBER: Final = "serial_number"
CONF_AREA: Final = "area"
CONF_PURCHASE_DATE: Final = "purchase_date"
CONF_PURCHASE_PRICE: Final = "purchase_price"
CONF_RETAILER: Final = "retailer"
CONF_WARRANTY_MONTHS: Final = "warranty_months"
CONF_WARRANTY_END: Final = "warranty_end"
CONF_NOTES: Final = "notes"
# Upload fields in the form. They hold a file_upload id and are consumed on submit.
CONF_MANUAL_UPLOAD: Final = "manual_upload"
CONF_PHOTO_UPLOAD: Final = "photo_upload"

# Options keys.
OPT_STORAGE_DIR: Final = "storage_dir"
OPT_ADMIN_ONLY_WRITES: Final = "admin_only_writes"

CATEGORIES: Final = (
    "dishwasher",
    "refrigerator",
    "freezer",
    "oven",
    "range",
    "microwave",
    "washer",
    "dryer",
    "furnace",
    "air_conditioner",
    "heat_pump",
    "water_heater",
    "water_softener",
    "garbage_disposal",
    "range_hood",
    "coffee_maker",
    "vacuum",
    "lawn_mower",
    "garage_door_opener",
    "tool",
    "electronics",
    "other",
)

DOCUMENT_TYPES: Final = ("manual", "receipt", "warranty", "service_record", "other")

STORAGE_SUBDIR: Final = "appliance_binder"
STORE_KEY: Final = f"{DOMAIN}.files"
STORE_VERSION: Final = 1

# Served paths.
API_FILES_PATH: Final = f"/api/{DOMAIN}/files"
API_UPLOAD_PATH: Final = f"/api/{DOMAIN}/upload"
API_ARCHIVE_PATH: Final = f"/api/{DOMAIN}/appliances"
API_EXPORT_PATH: Final = f"/api/{DOMAIN}/export"
STATIC_URL_PATH: Final = f"/{DOMAIN}_static"
PANEL_URL_PATH: Final = "appliance-binder"
PANEL_ELEMENT: Final = "appliance-binder-panel"

SIGNED_URL_LIFETIME: Final = timedelta(minutes=30)

# Upload limits, enforced while streaming.
MAX_PDF_BYTES: Final = 50 * 1024 * 1024
MAX_IMAGE_BYTES: Final = 20 * 1024 * 1024
IMAGE_MAX_EDGE: Final = 2048
# Declared pixel count above which an image is refused before decoding.
IMAGE_MAX_PIXELS: Final = 40_000_000
# Upload temp files older than this are removed at setup.
TEMP_MAX_AGE: Final = timedelta(hours=1)
IMAGE_JPEG_QUALITY: Final = 85

WARRANTY_EXPIRING_SOON_DAYS: Final = 30

SIGNAL_FILES_UPDATED: Final = f"{DOMAIN}_files_updated"
EVENT_UPDATED: Final = f"{DOMAIN}_updated"
