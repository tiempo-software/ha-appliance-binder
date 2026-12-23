"""The category list is kept in three places; they must agree."""

from __future__ import annotations

import json
from pathlib import Path
import re

from custom_components.appliance_binder.const import (
    CATEGORIES,
    CATEGORY_LABELS,
    SUGGESTED_TASKS,
)
from custom_components.appliance_binder.validation import clean_category

ROOT = Path(__file__).resolve().parents[1]


def test_category_labels_agree() -> None:
    strings = json.loads(
        (ROOT / "custom_components/appliance_binder/strings.json").read_text()
    )
    translated = strings["selector"]["category"]["options"]
    assert list(translated) == list(CATEGORIES)
    assert translated == CATEGORY_LABELS

    labels_ts = (ROOT / "frontend-src/src/labels.ts").read_text()
    block = labels_ts.split("CATEGORY_LABELS")[1].split("};")[0]
    frontend = dict(re.findall(r'^\s+(\w+): "([^"]+)",$', block, re.M))
    assert frontend == CATEGORY_LABELS

    assert set(SUGGESTED_TASKS) <= set(CATEGORIES)


def test_clean_category() -> None:
    in_use = ["Snow blower", "Hot tub"]
    assert clean_category(None) == "other"
    assert clean_category("   ") == "other"
    assert clean_category("Garbage Disposal") == "garbage_disposal"
    assert clean_category("garbage_disposal") == "garbage_disposal"
    assert clean_category("washing machine") == "washer"
    assert clean_category("hot   TUB", in_use) == "Hot tub"
    assert clean_category("Hot tub", in_use) == "Hot tub"
    assert clean_category("Kiln", in_use) == "Kiln"
    # Control characters are left for validate_input to refuse.
    assert clean_category("a\tb") == "a\tb"
