from __future__ import annotations

import json
from pathlib import Path

try:
    import yaml  # type: ignore
except Exception:  # noqa: BLE001
    yaml = None

from research_toolkit.site.core.entities import NamedSelector


def load_named_selectors(path: str) -> list[NamedSelector]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(path)

    if p.suffix.lower() in {".json"}:
        data = json.loads(p.read_text(encoding="utf-8"))
    elif p.suffix.lower() in {".yml", ".yaml"}:
        if yaml is None:
            raise RuntimeError("YAML selectors file requires PyYAML. Install `pyyaml`.")
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    else:
        raise ValueError("selectors-file must be .json or .yml/.yaml")

    if isinstance(data, dict) and "selectors" in data:
        data = data["selectors"]

    if not isinstance(data, list):
        raise ValueError("selectors-file must contain a list of {name, selector}")

    out: list[NamedSelector] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        selector = str(item.get("selector") or "").strip()
        if not name or not selector:
            continue
        out.append(NamedSelector(name=name, selector=selector))
    return out
