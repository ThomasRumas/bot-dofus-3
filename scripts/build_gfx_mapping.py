"""Resolve the global gfxId -> resource mapping into the SQLite database.

Usage:
    uv run python scripts/build_gfx_mapping.py [db] [dofus_maps_json] [report_csv]

Defaults: data/map_resources.sqlite, data/dofus_maps_harvest.json, data/gfx_resolution_report.csv

Pipeline (idempotent): drop the superseded guess tables, rebuild every observation
(runtime/hand + Dofus Maps Hungarian + client sub-area correlation), aggregate global
candidates, resolve statused mappings, record conflicts, write the report CSVs.
Candidate resources are restricted to the ones dofus-maps lists
(data/dofus_maps_resources.json), so distractors (e.g. the Rékloot boxes) are dropped.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from bot_dofus_3.services.gfx_resolution import (
    aggregate_candidates,
    build_observations,
    drop_legacy_tables,
    resolve_report,
)

DB = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/map_resources.sqlite")
MAPS = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/dofus_maps_harvest.json")
REPORT = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("data/gfx_resolution_report.csv")
CONFLICTS = REPORT.with_name("gfx_resolution_conflicts.csv")
# the resource whitelist always sits next to the harvest cache
RESOURCES = MAPS.parent / "dofus_maps_resources.json"


def main() -> None:
    valid_items = None
    if RESOURCES.exists():
        valid_items = {r["id"] for r in json.loads(RESOURCES.read_text())}

    drop_legacy_tables(DB)
    observations = build_observations(DB, MAPS if MAPS.exists() else None, valid_items)
    candidates = aggregate_candidates(DB)
    summary = resolve_report(DB, REPORT, MAPS if MAPS.exists() else None, CONFLICTS)

    print(f"observations: {observations}  candidates: {candidates}")
    print(
        "status: "
        + ", ".join(
            f"{k}: {summary[k]}"
            for k in ("confirmed", "probable", "exception", "ambiguous", "candidate", "unknown")
        )
    )
    print(
        f"maps compared: {summary['maps_compared']}  aligned: {summary['maps_aligned']}  "
        f"our_only: {summary['maps_our_only']}  maps_only: {summary['maps_maps_only']}"
    )
    print(f"conflicts: {summary['conflicts']}")
    print(f"report: {REPORT}")
    print(f"conflicts report: {CONFLICTS}")


if __name__ == "__main__":
    main()
