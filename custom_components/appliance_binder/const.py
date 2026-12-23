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
# The product or support page for the appliance. http(s) only.
CONF_WEBSITE: Final = "website"
WEBSITE_MAX_LENGTH: Final = 2000
# Upload fields in the form. They hold a file_upload id and are consumed on submit.
CONF_MANUAL_UPLOAD: Final = "manual_upload"
CONF_PHOTO_UPLOAD: Final = "photo_upload"

# Options keys.
OPT_STORAGE_DIR: Final = "storage_dir"
OPT_ADMIN_ONLY_WRITES: Final = "admin_only_writes"
OPT_NOTIFY_WHEN_DUE: Final = "notify_when_due"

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
    "snow_blower",
    "generator",
    "pressure_washer",
    "garage_door_opener",
    "tool",
    "electronics",
    "other",
)
# The English names, so a typed category can be matched to a built-in one.
# strings.json and the panel's labels.ts carry the same list; a test keeps
# the three in step.
CATEGORY_LABELS: Final[dict[str, str]] = {
    "dishwasher": "Dishwasher",
    "refrigerator": "Refrigerator",
    "freezer": "Freezer",
    "oven": "Oven",
    "range": "Range or cooktop",
    "microwave": "Microwave",
    "washer": "Washing machine",
    "dryer": "Dryer",
    "furnace": "Furnace",
    "air_conditioner": "Air conditioner",
    "heat_pump": "Heat pump",
    "water_heater": "Water heater",
    "water_softener": "Water softener",
    "garbage_disposal": "Garbage disposal",
    "range_hood": "Range hood",
    "coffee_maker": "Coffee maker",
    "vacuum": "Vacuum",
    "lawn_mower": "Lawn mower",
    "snow_blower": "Snow blower",
    "generator": "Generator",
    "pressure_washer": "Pressure washer",
    "garage_door_opener": "Garage door opener",
    "tool": "Tool",
    "electronics": "Electronics",
    "other": "Other",
}
# A category someone types themselves, when none of the built-in ones fits.
CATEGORY_MAX_LENGTH: Final = 60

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
# Sent with (appliance_id, added task ids, removed task ids) when tasks change.
SIGNAL_TASKS_UPDATED: Final = f"{DOMAIN}_tasks_updated"
# Sent with (added ids, changed ids, removed ids) when appliances are added,
# edited or deleted. The entry is not reloaded for these.
SIGNAL_APPLIANCES_UPDATED: Final = f"{DOMAIN}_appliances_updated"
EVENT_UPDATED: Final = f"{DOMAIN}_updated"

# Maintenance.
SERVICE_LOG_MAINTENANCE: Final = "log_maintenance"
SERVICE_ADD_TASK: Final = "add_maintenance_task"
SERVICE_REMOVE_TASK: Final = "remove_maintenance_task"
ATTR_TASK: Final = "task"
ATTR_INTERVAL_DAYS: Final = "interval_days"
ATTR_DONE_ON: Final = "done_on"
ATTR_LAST_DONE: Final = "last_done"
ATTR_NOTE: Final = "note"
TASK_MAX_INTERVAL_DAYS: Final = 3660
TASK_HISTORY_LIMIT: Final = 50
# Persistent notification ids are this prefix plus the task id.
NOTIFICATION_PREFIX: Final = f"{DOMAIN}_task_"
# Care tasks typical for each category, offered in the panel as suggestions.
# (name, interval in days)
SUGGESTED_TASKS: Final[dict[str, tuple[tuple[str, int], ...]]] = {
    "dishwasher": (("Run a cleaning cycle", 30), ("Clean the filter", 30)),
    "refrigerator": (("Clean condenser coils", 180), ("Replace water filter", 180)),
    "freezer": (("Defrost and clean", 365),),
    "oven": (("Run the self-clean cycle", 90),),
    "range": (("Deep clean burners and grates", 90),),
    "microwave": (("Clean the grease filter", 90),),
    "washer": (("Run a drum clean cycle", 30), ("Check inlet hoses", 365)),
    "dryer": (("Clean the dryer vent duct", 365), ("Clean the lint trap housing", 90)),
    "furnace": (("Replace filter", 90), ("Annual service", 365)),
    "air_conditioner": (("Replace or clean filter", 90), ("Annual service", 365)),
    "heat_pump": (("Replace or clean filter", 90), ("Annual service", 365)),
    "water_heater": (("Flush the tank", 365), ("Test the pressure relief valve", 365)),
    "water_softener": (("Refill salt", 60), ("Clean the brine tank", 365)),
    "garbage_disposal": (("Clean with ice and citrus", 30),),
    "range_hood": (("Wash grease filters", 60),),
    "coffee_maker": (("Descale", 90),),
    "vacuum": (("Replace filter", 180), ("Clean brush roll", 30)),
    "lawn_mower": (("Change oil", 365), ("Sharpen blade", 365)),
    "snow_blower": (
        ("Change oil", 365),
        ("Replace spark plug", 365),
        ("Stabilise fuel before storage", 365),
    ),
    "generator": (("Run for 20 minutes", 30), ("Change oil", 365)),
    "pressure_washer": (("Change pump oil", 365), ("Winterise", 365)),
    "garage_door_opener": (("Lubricate rails and hinges", 180),),
}
BLUEPRINT_NAME: Final = "maintenance_due.yaml"
