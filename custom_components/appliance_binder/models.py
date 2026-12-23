"""Data model for the Appliance Binder integration."""

from __future__ import annotations

import calendar
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, timedelta
from typing import Any, Self

from homeassistant.util import dt as dt_util

from .const import (
    CONF_APPLIANCE_ID,
    CONF_AREA,
    CONF_CATEGORY,
    CONF_MANUFACTURER,
    CONF_MODEL,
    CONF_MODEL_ID,
    CONF_NAME,
    CONF_NOTES,
    CONF_PURCHASE_DATE,
    CONF_PURCHASE_PRICE,
    CONF_RETAILER,
    CONF_SERIAL_NUMBER,
    CONF_WARRANTY_END,
    CONF_WARRANTY_MONTHS,
    CONF_WEBSITE,
)


@dataclass(slots=True, kw_only=True)
class StoredFile:
    """A document or photo kept on disk for an appliance."""

    file_id: str
    appliance_id: str
    kind: str  # "document" or "photo"
    document_type: str | None  # manual, receipt, warranty, service_record, other
    original_name: str
    content_type: str
    extension: str
    size: int
    sha256: str
    uploaded_at: str  # ISO 8601, UTC
    width: int | None = None
    height: int | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Build from a stored dictionary, ignoring keys this version lacks."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    @property
    def filename(self) -> str:
        """Name of the file on disk."""
        return f"{self.file_id}.{self.extension}"


@dataclass(slots=True, kw_only=True)
class MaintenanceTask:
    """A recurring care task: do `name` every `interval_days`."""

    task_id: str
    appliance_id: str
    name: str
    interval_days: int
    last_done: str | None = None  # ISO date
    notes: str | None = None
    # Most recent first. Each entry: done_on (ISO date), logged_at (ISO
    # datetime), note (str or None).
    history: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Build from a stored dictionary, ignoring keys this version lacks."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    @property
    def last_done_date(self) -> date | None:
        """The last-done date, parsed."""
        return _opt_date(self.last_done)

    @property
    def next_due(self) -> date | None:
        """When the task is next due; None until it has been done once."""
        last = self.last_done_date
        if last is None:
            return None
        return last + timedelta(days=self.interval_days)

    def days_until_due(self, today: date | None = None) -> int | None:
        """Calendar days until due, negative once overdue."""
        due = self.next_due
        if due is None:
            return None
        today = today or dt_util.now().date()
        return (due - today).days

    def is_due(self, today: date | None = None) -> bool:
        """Whether the task is due today or overdue."""
        days = self.days_until_due(today)
        return days is not None and days <= 0


@dataclass(frozen=True, slots=True)
class StorageUsage:
    """How much space a set of files takes, split by kind."""

    files: int = 0
    bytes: int = 0
    documents: int = 0
    document_bytes: int = 0
    photos: int = 0
    photo_bytes: int = 0

    @classmethod
    def of(cls, files: Iterable[StoredFile]) -> StorageUsage:
        """Total up a list of files."""
        docs = doc_bytes = photos = photo_bytes = 0
        for f in files:
            if f.kind == "document":
                docs += 1
                doc_bytes += f.size
            else:
                photos += 1
                photo_bytes += f.size
        return cls(
            files=docs + photos,
            bytes=doc_bytes + photo_bytes,
            documents=docs,
            document_bytes=doc_bytes,
            photos=photos,
            photo_bytes=photo_bytes,
        )

    def as_dict(self) -> dict[str, int]:
        """Plain dict for the WebSocket API and entity attributes."""
        return asdict(self)


@dataclass(slots=True, kw_only=True)
class Appliance:
    """A typed view of an appliance subentry."""

    subentry_id: str
    appliance_id: str
    name: str
    category: str
    manufacturer: str | None = None
    model: str | None = None
    model_id: str | None = None
    serial_number: str | None = None
    area_id: str | None = None
    purchase_date: date | None = None
    purchase_price: float | None = None
    retailer: str | None = None
    warranty_months: int | None = None
    warranty_end_explicit: date | None = None
    notes: str | None = None
    website: str | None = None
    files: list[StoredFile] = field(default_factory=list)
    tasks: list[MaintenanceTask] = field(default_factory=list)

    @classmethod
    def from_subentry(cls, subentry_id: str, data: Mapping[str, Any]) -> Self:
        """Build from subentry data."""
        return cls(
            subentry_id=subentry_id,
            appliance_id=data[CONF_APPLIANCE_ID],
            name=data[CONF_NAME],
            category=data.get(CONF_CATEGORY, "other"),
            manufacturer=_opt_str(data.get(CONF_MANUFACTURER)),
            model=_opt_str(data.get(CONF_MODEL)),
            model_id=_opt_str(data.get(CONF_MODEL_ID)),
            serial_number=_opt_str(data.get(CONF_SERIAL_NUMBER)),
            area_id=_opt_str(data.get(CONF_AREA)),
            purchase_date=_opt_date(data.get(CONF_PURCHASE_DATE)),
            purchase_price=data.get(CONF_PURCHASE_PRICE),
            retailer=_opt_str(data.get(CONF_RETAILER)),
            warranty_months=data.get(CONF_WARRANTY_MONTHS),
            warranty_end_explicit=_opt_date(data.get(CONF_WARRANTY_END)),
            notes=_opt_str(data.get(CONF_NOTES)),
            website=_opt_str(data.get(CONF_WEBSITE)),
        )

    @property
    def warranty_end(self) -> date | None:
        """Warranty end date: an explicit date wins over months from purchase."""
        if self.warranty_end_explicit is not None:
            return self.warranty_end_explicit
        if self.purchase_date is not None and self.warranty_months:
            return add_months(self.purchase_date, self.warranty_months)
        return None

    def warranty_days_left(self, today: date | None = None) -> int | None:
        """Calendar days of warranty left, negative once expired."""
        end = self.warranty_end
        if end is None:
            return None
        today = today or dt_util.now().date()
        return (end - today).days

    def under_warranty(self, today: date | None = None) -> bool | None:
        """Whether the warranty still runs today."""
        days = self.warranty_days_left(today)
        if days is None:
            return None
        return days >= 0

    def next_task(self, today: date | None = None) -> MaintenanceTask | None:
        """Return the task due soonest, ignoring tasks never done."""
        dated = [t for t in self.tasks if t.next_due is not None]
        if not dated:
            return None
        return min(dated, key=lambda t: t.next_due or date.max)

    @property
    def storage(self) -> StorageUsage:
        """Space taken by this appliance's files."""
        return StorageUsage.of(self.files)

    @property
    def documents(self) -> list[StoredFile]:
        """Documents (PDFs) for this appliance."""
        return [f for f in self.files if f.kind == "document"]

    @property
    def photos(self) -> list[StoredFile]:
        """Photos for this appliance."""
        return [f for f in self.files if f.kind == "photo"]

    @property
    def primary_photo(self) -> StoredFile | None:
        """The photo shown on the image entity: the most recent upload."""
        photos = self.photos
        if not photos:
            return None
        return max(photos, key=lambda f: f.uploaded_at)


def add_months(start: date, months: int) -> date:
    """Add calendar months, clamping the day to the end of the target month."""
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(start.day, last_day))


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return dt_util.parse_date(str(value))


def utcnow_iso() -> str:
    """Return the current UTC time as ISO 8601 text, for stored timestamps."""
    now: datetime = dt_util.utcnow()
    return now.isoformat()
