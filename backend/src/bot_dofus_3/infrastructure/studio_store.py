"""SQLite studio adapter: review reads + manual mapping decisions.

Implements the :class:`~bot_dofus_3.application.ports.StudioStore` port on the raw
``map_resources.sqlite`` database. Bot-owned tables go through the SQLAlchemy
repositories (:mod:`bot_dofus_3.infrastructure.repositories`); the C#-extracted
client tables (``map_information``, ``i18n``, ``area``, …, the ``resources`` view)
keep their raw SQL — their columns are dynamic per extraction. Reads back the
studio's review workflow; writes keep the manual-association / history /
hand-label bookkeeping and rebuild the resolution pipeline (observations + tier
scoring) so every decision is reflected immediately in the global mapping.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bot_dofus_3.infrastructure.confidence import score_all
from bot_dofus_3.infrastructure.db import session_scope
from bot_dofus_3.infrastructure.gfx_resolution import (
    AMBIGUOUS_DECISION,
    REJECTED,
    VALIDATED,
    build_observations,
    ensure_manual_schema,
)
from bot_dofus_3.infrastructure.repositories import (
    CellOverrideRepository,
    ManualRepository,
    MappingRepository,
)

__all__ = ["SqliteStudioStore"]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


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


class SqliteStudioStore:
    """The studio's database surface: review queries and manual mapping decisions."""

    def __init__(
        self,
        db_path: Path,
        maps_path: Path | None = None,
        resources_path: Path | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._maps_path = maps_path
        self._resources_path = resources_path

    # ------------------------------------------------------------------ reads

    def regions(self) -> list[dict[str, Any]]:
        """The world regions (Amakna, Astrub, Incarnam, …) a map can be filtered by."""
        with _connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT a.id AS area_id, fr.text AS name FROM area a "
                "JOIN i18n fr ON fr.id = a.name_id AND fr.language = 'fr' ORDER BY a.id"
            ).fetchall()
        return [dict(r) for r in rows]

    def english_names(self) -> dict[int, str]:
        """item_id -> English name, for enriching the Dofus Maps resource list."""
        with _connect(self._db_path) as conn:
            return {int(r[0]): r[1] for r in conn.execute("SELECT item_id, name_en FROM resources")}

    def mapping_pairs(self) -> list[tuple[int, int, str, float]]:
        """Resolved (gfx_id, item_id, status, confidence) for every mapped gfx."""
        with session_scope(self._db_path) as session:
            return MappingRepository(session).mapped_pairs()

    def resource_maps(self, item_id: int, region: int | None = None) -> list[dict[str, Any]]:
        """Maps that can hold ``item_id`` (client sub-area chain), optionally region-filtered."""
        sql = _MAP_SQL + """
    JOIN sub_area_harvestables h ON h.parent_rowid = s.rowid AND h.value = ?
    WHERE 1=1"""
        params: list[Any] = [item_id]
        if region is not None:
            sql += " AND a.id = ?"
            params.append(region)
        sql += " ORDER BY m.world_map, m.pos_x, m.pos_y"
        with _connect(self._db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def map_cells(self, map_id: int) -> dict[str, Any]:
        """Per-cell expected resource for one map: verified override, else resolved gfx mapping."""
        with _connect(self._db_path) as conn:
            inter = conn.execute(
                "SELECT cell_id, gfx_id FROM interactions WHERE map_id = ?", (map_id,)
            ).fetchall()
            farm = {int(r[0]) for r in conn.execute("SELECT cell_id FROM farm_cells WHERE map_id = ?", (map_id,))}
        with session_scope(self._db_path) as session:
            over = CellOverrideRepository(session).rows_for_map(map_id)
            gfxs = {int(r[1]) for r in inter if r[1] is not None}
            mapping: dict[int, tuple[int, str]] = MappingRepository(session).rows_for_gfxs(gfxs)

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

    def map_at(self, world: int, x: int, y: int) -> dict[str, Any] | None:
        """The map whose position matches a harvest coordinate."""
        with _connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT id AS map_id, world_map, pos_x, pos_y FROM map_information "
                "WHERE world_map = ? AND pos_x = ? AND pos_y = ? LIMIT 1",
                (world, x, y),
            ).fetchone()
        return dict(row) if row else None

    def world_maps(self, world: int) -> list[dict[str, Any]]:
        """Every map of one world (id-ordered) — the path router's node set.

        Bulk read on purpose: a world holds thousands of maps and the router
        resolves thousands of harvest positions against them in memory.
        """
        with _connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT id AS map_id, world_map, pos_x, pos_y FROM map_information "
                "WHERE world_map = ? ORDER BY id",
                (world,),
            ).fetchall()
        return [dict(r) for r in rows]

    def scroll_actions(self) -> list[dict[str, Any]]:
        """Raw map_scroll_action rows (2k rows total) for the path router's
        adjacency graph; the router filters them to the requested world."""
        with _connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT id, right_exists, bottom_exists, left_exists, top_exists, "
                "right_map_id, bottom_map_id, left_map_id, top_map_id "
                "FROM map_scroll_action"
            ).fetchall()
        return [dict(r) for r in rows]

    def cell_gfx(self, map_id: int, cell_id: int) -> int | None:
        """The interactive gfx_id sitting on this cell (the graphic a human confirms)."""
        with _connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT gfx_id FROM interactions WHERE map_id = ? AND cell_id = ? AND gfx_id IS NOT NULL LIMIT 1",
                (map_id, cell_id),
            ).fetchone()
        return int(row[0]) if row is not None else None

    # --------------------------------------------------------------- writes

    def validate_association(
        self, gfx_id: int, item_id: int, notes: str = "", confidence: float = 1.0
    ) -> dict[str, object]:
        """Validate one gfx -> resource association (idempotent upsert)."""
        ensure_manual_schema(self._db_path)
        now = _now()
        with session_scope(self._db_path) as session:
            manual = ManualRepository(session)
            old = MappingRepository(session).full_row(gfx_id)
            manual.upsert_association(
                gfx_id, item_id, VALIDATED, notes, now,
                confidence=confidence, touch_confidence=True,
            )
            manual.add_history(gfx_id, item_id, "validate", old, "CONFIRMED", notes, now)
            # keep the legacy hand-label channel in sync so exact evidence survives rebuilds
            manual.upsert_hand_labels([(gfx_id, item_id)])
        self._rebuild()
        with session_scope(self._db_path) as session:
            superseded = MappingRepository(session).superseded_items(gfx_id, "manual_superseded")
        return {"old": old, "new": self._mapping_row(gfx_id), "superseded": superseded}

    def reject_association(self, gfx_id: int, item_id: int, notes: str = "") -> dict[str, object]:
        """Reject one candidate: it is excluded from the ranking on every rebuild."""
        ensure_manual_schema(self._db_path)
        now = _now()
        with session_scope(self._db_path) as session:
            manual = ManualRepository(session)
            old = MappingRepository(session).full_row(gfx_id)
            manual.upsert_association(gfx_id, item_id, REJECTED, notes, now)
            manual.add_history(
                gfx_id, item_id, "reject", old, old["status"] if old else None, notes, now
            )
        self._rebuild()
        return {"old": old, "new": self._mapping_row(gfx_id)}

    def mark_ambiguous(
        self, gfx_id: int, item_id: int | None, notes: str = ""
    ) -> dict[str, object]:
        """Mark the gfx (or one of its associations) as deliberately ambiguous."""
        ensure_manual_schema(self._db_path)
        now = _now()
        with session_scope(self._db_path) as session:
            manual = ManualRepository(session)
            old = MappingRepository(session).full_row(gfx_id)
            target = item_id if item_id is not None else (old["item_id"] if old else None)
            if target is not None:
                manual.upsert_association(
                    gfx_id, int(target), AMBIGUOUS_DECISION, notes, now
                )
            manual.add_history(
                gfx_id, target, "ambiguous", old, "AMBIGUOUS", notes, now
            )
        self._rebuild()
        return {"old": old, "new": self._mapping_row(gfx_id)}

    def remove_association(self, gfx_id: int, item_id: int | None) -> dict[str, object]:
        """Remove a manual association; the automatic resolution takes over again."""
        ensure_manual_schema(self._db_path)
        now = _now()
        with session_scope(self._db_path) as session:
            manual = ManualRepository(session)
            old = MappingRepository(session).full_row(gfx_id)
            manual.delete_association(gfx_id, item_id)
            manual.add_history(
                gfx_id, item_id, "remove", old, old["status"] if old else None, "", now
            )
            # same session: sees the uncommitted delete, unlike a second reader
            if not manual.count_for_gfx(gfx_id):
                # no manual decision left: drop the stale hand label so auto evidence decides
                manual.delete_hand_label(gfx_id)
        self._rebuild()
        return {"old": old, "new": self._mapping_row(gfx_id)}

    def bulk_validate(self, pairs: list[tuple[int, int]], notes: str = "") -> dict[str, object]:
        """Validate several explicitly selected pairs in one transaction, then rebuild once."""
        ensure_manual_schema(self._db_path)
        now = _now()
        with session_scope(self._db_path) as session:
            manual = ManualRepository(session)
            mapping = MappingRepository(session)
            # pre-read every old mapping: the old code read each ``old`` from a second
            # connection, so every history row saw the pre-bulk state
            olds = {gfx_id: mapping.full_row(gfx_id) for gfx_id, _ in pairs}
            for gfx_id, item_id in pairs:
                old = olds[gfx_id]
                manual.upsert_association(gfx_id, item_id, VALIDATED, notes, now)
                manual.add_history(gfx_id, item_id, "validate", old, "CONFIRMED", notes, now)
            manual.upsert_hand_labels(pairs)
        self._rebuild()
        return {"validated": len(pairs)}

    # ------------------------------------------------------------- internals

    def _rebuild(self) -> None:
        """Rebuild observations then re-score every gfx with the single tier scorer."""
        build_observations(self._db_path, self._maps_path, self._valid_items())
        score_all(self._db_path)

    def _valid_items(self) -> set[int] | None:
        """The dofus-maps resource whitelist, when the cache is present."""
        if self._resources_path is None or not self._resources_path.exists():
            return None
        items: set[int] = set()
        for row in json.loads(self._resources_path.read_text()):
            try:
                items.add(int(row["id"]))
            except (KeyError, TypeError, ValueError):
                continue  # a malformed whitelist row cannot validate anything
        return items

    def _mapping_row(self, gfx_id: int) -> dict[str, Any] | None:
        """The studio's view of one gfx mapping; None before the pipeline tables exist."""
        with session_scope(self._db_path) as session:
            return MappingRepository(session).full_row(gfx_id)
