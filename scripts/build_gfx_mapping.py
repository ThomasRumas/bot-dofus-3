"""Build the gfxId -> resource mapping and export it into the SQLite database.

Usage:
    uv run python scripts/build_gfx_mapping.py [db] [dofus_maps_json] [report_csv]

Defaults: data/map_resources.sqlite, data/dofus_maps_harvest.json, data/gfx_mapping_report.csv
Candidate resources are restricted to the ones dofus-maps lists (data/dofus_maps_resources.json),
so distractors (e.g. the Rékloot boxes) are dropped.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from bot_dofus_3.services.gfx_mapping import (
    build_mapping,
    export_mapping,
    report_csv,
    validate_against_dofus_maps,
)

DB = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/map_resources.sqlite")
MAPS = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/dofus_maps_harvest.json")
REPORT = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("data/gfx_mapping_report.csv")
# the resource whitelist always sits next to the harvest cache
RESOURCES = MAPS.parent / "dofus_maps_resources.json"


def main() -> None:
    valid_items = None
    if RESOURCES.exists():
        valid_items = {r["id"] for r in json.loads(RESOURCES.read_text())}
    mapping = build_mapping(DB, MAPS if MAPS.exists() else None, valid_items)
    rows = export_mapping(DB, mapping)
    report_csv(mapping, REPORT)

    tiers: dict[str, int] = {}
    for m in mapping.values():
        tiers[m.confidence] = tiers.get(m.confidence, 0) + 1
    grouped = sum(1 for m in mapping.values() if len(m.item_ids) > 1)
    print(f"gfx mapped: {len(mapping)}  resource rows written: {rows}")
    print(f"confidence: {tiers}")
    print(f"groups with >1 resource: {grouped}")
    if MAPS.exists():
        v = validate_against_dofus_maps(DB, MAPS)
        print(f"validation vs dofus-maps: {v}")
    print(f"report: {REPORT}")


if __name__ == "__main__":
    main()
