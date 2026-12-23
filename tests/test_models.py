"""Pure model logic."""

from datetime import date

import pytest

from custom_components.appliance_binder.const import (
    CONF_APPLIANCE_ID,
    CONF_NAME,
    CONF_PURCHASE_DATE,
    CONF_WARRANTY_END,
    CONF_WARRANTY_MONTHS,
)
from custom_components.appliance_binder.models import Appliance, add_months


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2024, 3, 12), 24, date(2026, 3, 12)),
        (date(2024, 1, 31), 1, date(2024, 2, 29)),
        (date(2023, 1, 31), 1, date(2023, 2, 28)),
        (date(2024, 11, 30), 3, date(2025, 2, 28)),
        (date(2024, 5, 31), 12, date(2025, 5, 31)),
    ],
)
def test_add_months(start: date, months: int, expected: date) -> None:
    assert add_months(start, months) == expected


def test_warranty_from_months() -> None:
    appliance = Appliance.from_subentry(
        "s",
        {
            CONF_APPLIANCE_ID: "a",
            CONF_NAME: "X",
            CONF_PURCHASE_DATE: "2024-03-12",
            CONF_WARRANTY_MONTHS: 24,
        },
    )
    assert appliance.warranty_end == date(2026, 3, 12)
    assert appliance.warranty_days_left(date(2026, 3, 1)) == 11
    assert appliance.under_warranty(date(2026, 3, 12)) is True
    assert appliance.under_warranty(date(2026, 3, 13)) is False


def test_explicit_end_wins() -> None:
    appliance = Appliance.from_subentry(
        "s",
        {
            CONF_APPLIANCE_ID: "a",
            CONF_NAME: "X",
            CONF_PURCHASE_DATE: "2024-03-12",
            CONF_WARRANTY_MONTHS: 24,
            CONF_WARRANTY_END: "2030-01-01",
        },
    )
    assert appliance.warranty_end == date(2030, 1, 1)


def test_no_warranty_data() -> None:
    appliance = Appliance.from_subentry("s", {CONF_APPLIANCE_ID: "a", CONF_NAME: "X"})
    assert appliance.warranty_end is None
    assert appliance.warranty_days_left() is None
    assert appliance.under_warranty() is None
