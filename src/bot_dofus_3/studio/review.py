"""Human review workflow: harvest resource -> maps -> isometric grid -> cell association.

Backs the studio's "Review" view. All queries are read-only except
:func:`associate_cell`, which writes a human-confirmed ``cell_overrides`` row
(source ``hand``) so the resolution pipeline treats it as exact evidence.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

__all__ = [
    "cell_gfx",
    "harvest_resources",
    "map_cells",
    "regions",
    "resource_dashboard",
    "resource_maps",
]


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def regions(db_path: Path) -> list[dict[str, Any]]:
    """The world regions (Amakna, Astrub, Incarnam, …) a map can be filtered by."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT a.id AS area_id, fr.text AS name FROM area a "
            "JOIN i18n fr ON fr.id = a.name_id AND fr.language = 'fr' ORDER BY a.id"
        ).fetchall()
    return [dict(r) for r in rows]


def harvest_resources(dofus_resources: Path, db_path: Path) -> list[dict[str, Any]]:
    """The harvest resources Dofus Maps lists, enriched with the English name."""
    data = json.loads(dofus_resources.read_text()) if dofus_resources.exists() else []
    with _connect(db_path) as conn:
        en = {int(r[0]): r[1] for r in conn.execute("SELECT item_id, name_en FROM resources")}
    return [
        {
            "item_id": r["id"],
            "name_fr": r["name"],
            "name_en": en.get(r["id"], ""),
            "level": r.get("level"),
            "job": r.get("job"),
            "icon": r.get("icon"),
            "total": r.get("total"),
        }
        for r in data
    ]


def resource_dashboard(dofus_resources: Path, db_path: Path) -> list[dict[str, Any]]:
    """One row per harvest resource with its associated gfx pairs + confidence score."""
    resources = harvest_resources(dofus_resources, db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT gfx_id, item_id, status, confidence FROM gfx_resource_mapping "
            "WHERE item_id IS NOT NULL"
        ).fetchall()
    by_item: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        by_item.setdefault(int(r["item_id"]), []).append(
            {"gfx_id": int(r["gfx_id"]), "status": r["status"], "confidence": float(r["confidence"])}
        )
    return [
        {**res, "pairs": sorted(by_item.get(res["item_id"], []), key=lambda p: -p["confidence"])}
        for res in resources
    ]


_MAP_SQL = """
    SELECT m.id AS map_id, m.world_map, m.pos_x, m.pos_y,
           sa.text AS sub_area, ar.text AS region, a.id AS area_id
    FROM map_information m
    LEFT JOIN sub_area s ON s.id = m.sub_area_id
    LEFT JOIN i18n sa ON sa.id = s.name_id AND sa.language = 'fr'
    LEFT JOIN area_subarea_ids asub ON asub.value = s.id
    LEFT JOIN area a ON a.rowid = asub.parent_rowid
    LEFT JOIN i18n ar ON ar.id = a.name_id AND ar.language = 'fr'
"""


def resource_maps(db_path: Path, item_id: int, region: int | None = None) -> list[dict[str, Any]]:
    """Maps that can hold ``item_id`` (client sub-area chain), optionally region-filtered."""
    sql = _MAP_SQL + """
    JOIN sub_area_harvestables h ON h.parent_rowid = s.rowid AND h.value = ?
    WHERE 1=1"""
    params: list[Any] = [item_id]
    if region is not None:
        sql += " AND a.id = ?"
        params.append(region)
    sql += " ORDER BY m.world_map, m.pos_x, m.pos_y"
    with _connect(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def map_cells(db_path: Path, map_id: int) -> dict[str, Any]:
    """Per-cell expected resource for one map: verified override, else resolved gfx mapping."""
    with _connect(db_path) as conn:
        inter = conn.execute(
            "SELECT cell_id, gfx_id FROM interactions WHERE map_id = ?", (map_id,)
        ).fetchall()
        over = conn.execute(
            "SELECT cell_id, item_id FROM cell_overrides WHERE map_id = ?", (map_id,)
        ).fetchall()
        farm = {int(r[0]) for r in conn.execute("SELECT cell_id FROM farm_cells WHERE map_id = ?", (map_id,))}
        gfxs = {int(r[1]) for r in inter if r[1] is not None}
        mapping: dict[int, tuple[int, str]] = {}  # gfx -> (item_id, status)
        if gfxs:
            for g, item, status in conn.execute(
                f"SELECT gfx_id, item_id, status FROM gfx_resource_mapping "
                f"WHERE gfx_id IN ({','.join('?' * len(gfxs))})",
                list(gfxs),
            ):
                mapping[int(g)] = (int(item), str(status))

    cells: dict[int, dict[str, Any]] = {}
    for r in inter:
        c = cells.setdefault(int(r[0]), {"cell_id": int(r[0]), "gfx_ids": [], "item_id": None, "verified": False})
        if r[1] is not None:
            c["gfx_ids"].append(int(r[1]))
    for r in over:
        c = cells.setdefault(int(r[0]), {"cell_id": int(r[0]), "gfx_ids": [], "item_id": None, "verified": False})
        c["item_id"] = int(r[1])
        c["verified"] = True
    for f in farm:  # farm-flagged cells with no interaction still show on the grid
        cells.setdefault(f, {"cell_id": f, "gfx_ids": [], "item_id": None, "verified": False})
    for c in cells.values():
        c["farm"] = c["cell_id"] in farm
        if c["item_id"] is None:
            for g in c["gfx_ids"]:
                if g in mapping:
                    item, status = mapping[g]
                    c["item_id"] = item
                    c["verified"] = status == "CONFIRMED"  # global human-confirmed gfx
                    break
    return {"cells": sorted(cells.values(), key=lambda c: c["cell_id"]), "farm_cells": sorted(farm)}


def cell_gfx(db_path: Path, map_id: int, cell_id: int) -> int | None:
    """The interactive gfx_id sitting on this cell (the graphic a human confirms)."""
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT gfx_id FROM interactions WHERE map_id = ? AND cell_id = ? AND gfx_id IS NOT NULL LIMIT 1",
            (map_id, cell_id),
        ).fetchone()
    return int(row[0]) if row is not None else None
