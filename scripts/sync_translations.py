"""Regenerate translations/en.json from strings.json, resolving [%key:...%] refs.

Home Assistant core does this with its own tooling; custom integrations ship
the resolved file. Run after editing strings.json:

    .venv/bin/python scripts/sync_translations.py
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "appliance_binder"
_REF = re.compile(r"\[%key:(.+?)%\]")


def main() -> None:
    """Write translations/en.json."""
    source = json.loads((ROOT / "strings.json").read_text())

    def lookup(path: str) -> Any:
        node: Any = source
        for part in path.split("::")[2:]:
            node = node[part]
        return node

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, str) and (match := _REF.fullmatch(node)):
            return lookup(match.group(1))
        return node

    target = ROOT / "translations" / "en.json"
    target.write_text(json.dumps(resolve(source), indent=2) + "\n")


if __name__ == "__main__":
    main()
