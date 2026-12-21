"""SQLite studio adapter: review reads + manual mapping decisions.

Implements the :class:`~bot_dofus_3.application.ports.StudioStore` port on the raw
``map_resources.sqlite`` database (raw SQL kept until feature 007 migrates the
bot-owned tables to an ORM). Reads back the studio's review workflow; writes keep
the manual-association / history / hand-label bookkeeping and rebuild the
resolution pipeline (observations + tier scoring) so every decision is reflected
immediately in the global mapping.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bot_dofus_3.infrastructure.confidence import score_all
from bot_dofus_3.infrastructure.gfx_resolution import (
    AMBIGUOUS_DECISION,
    REJECTED,
    VALIDATED,
    build_observations,
    ensure_manual_schema,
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
        with _connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT gfx_id, item_id, status, confidence FROM gfx_resource_mapping "
                "WHERE item_id IS NOT NULL"
            ).fetchall()
        return [(int(r[0]), int(r[1]), str(r[2]), float(r[3])) for r in rows]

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

    def map_at(self, world: int, x: int, y: int) -> dict[str, Any] | None:
        """The map whose position matches a harvest coordinate."""
        with _connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT id AS map_id, world_map, pos_x, pos_y FROM map_information "
                "WHERE world_map = ? AND pos_x = ? AND pos_y = ? LIMIT 1",
                (world, x, y),
            ).fetchone()
        return dict(row) if row else None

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
        with sqlite3.connect(self._db_path) as conn:
            old = self._mapping_row(gfx_id)
            conn.execute(
                "INSERT INTO gfx_manual_associations "
                "(gfx_id, item_id, decision, confidence, notes, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(gfx_id, item_id) DO UPDATE SET "
                "decision = 'VALIDATED', confidence = excluded.confidence, "
                "notes = excluded.notes, updated_at = excluded.updated_at",
                (gfx_id, item_id, VALIDATED, confidence, notes, now, now),
            )
            _history(conn, gfx_id, item_id, "validate", old, "CONFIRMED", notes)
            # keep the legacy hand-label channel in sync so exact evidence survives rebuilds
            conn.execute(
                "CREATE TABLE IF NOT EXISTS gfx_overrides (gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL)"
            )
            conn.execute(
                "INSERT INTO gfx_overrides VALUES (?, ?) "
                "ON CONFLICT(gfx_id) DO UPDATE SET item_id = excluded.item_id",
                (gfx_id, item_id),
            )
        self._rebuild()
        with sqlite3.connect(self._db_path) as conn:
            superseded = [
                int(r[0])
                for r in conn.execute(
                    "SELECT item_id FROM gfx_mapping_conflicts WHERE gfx_id = ? AND reason = 'manual_superseded'",
                    (gfx_id,),
                )
            ]
        return {"old": old, "new": self._mapping_row(gfx_id), "superseded": superseded}

    def reject_association(self, gfx_id: int, item_id: int, notes: str = "") -> dict[str, object]:
        """Reject one candidate: it is excluded from the ranking on every rebuild."""
        ensure_manual_schema(self._db_path)
        with sqlite3.connect(self._db_path) as conn:
            old = self._mapping_row(gfx_id)
            conn.execute(
                "INSERT INTO gfx_manual_associations "
                "(gfx_id, item_id, decision, confidence, notes, created_at, updated_at) "
                "VALUES (?, ?, ?, 1.0, ?, ?, ?) "
                "ON CONFLICT(gfx_id, item_id) DO UPDATE SET "
                "decision = 'REJECTED', notes = excluded.notes, updated_at = excluded.updated_at",
                (gfx_id, item_id, REJECTED, notes, _now(), _now()),
            )
            _history(conn, gfx_id, item_id, "reject", old, old["status"] if old else None, notes)
        self._rebuild()
        return {"old": old, "new": self._mapping_row(gfx_id)}

    def mark_ambiguous(
        self, gfx_id: int, item_id: int | None, notes: str = ""
    ) -> dict[str, object]:
        """Mark the gfx (or one of its associations) as deliberately ambiguous."""
        ensure_manual_schema(self._db_path)
        with sqlite3.connect(self._db_path) as conn:
            old = self._mapping_row(gfx_id)
            target = item_id if item_id is not None else (old["item_id"] if old else None)
            if target is not None:
                conn.execute(
                    "INSERT INTO gfx_manual_associations "
                    "(gfx_id, item_id, decision, confidence, notes, created_at, updated_at) "
                    "VALUES (?, ?, ?, 1.0, ?, ?, ?) "
                    "ON CONFLICT(gfx_id, item_id) DO UPDATE SET "
                    "decision = 'AMBIGUOUS', notes = excluded.notes, updated_at = excluded.updated_at",
                    (gfx_id, int(target), AMBIGUOUS_DECISION, notes, _now(), _now()),
                )
            _history(conn, gfx_id, target, "ambiguous", old, "AMBIGUOUS", notes)
        self._rebuild()
        return {"old": old, "new": self._mapping_row(gfx_id)}

    def remove_association(self, gfx_id: int, item_id: int | None) -> dict[str, object]:
        """Remove a manual association; the automatic resolution takes over again."""
        ensure_manual_schema(self._db_path)
        with sqlite3.connect(self._db_path) as conn:
            old = self._mapping_row(gfx_id)
            if item_id is not None:
                conn.execute(
                    "DELETE FROM gfx_manual_associations WHERE gfx_id = ? AND item_id = ?",
                    (gfx_id, item_id),
                )
            else:
                conn.execute("DELETE FROM gfx_manual_associations WHERE gfx_id = ?", (gfx_id,))
            _history(conn, gfx_id, item_id, "remove", old, old["status"] if old else None, "")
            # same connection: sees the uncommitted delete, unlike a second reader
            remaining = conn.execute(
                "SELECT COUNT(*) FROM gfx_manual_associations WHERE gfx_id = ?", (gfx_id,)
            ).fetchone()[0]
            if not remaining:
                # no manual decision left: drop the stale hand label so auto evidence decides
                conn.execute("DELETE FROM gfx_overrides WHERE gfx_id = ?", (gfx_id,))
        self._rebuild()
        return {"old": old, "new": self._mapping_row(gfx_id)}

    def bulk_validate(self, pairs: list[tuple[int, int]], notes: str = "") -> dict[str, object]:
        """Validate several explicitly selected pairs in one transaction, then rebuild once."""
        ensure_manual_schema(self._db_path)
        now = _now()
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS gfx_overrides (gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL)"
            )
            for gfx_id, item_id in pairs:
                old = self._mapping_row(gfx_id)
                conn.execute(
                    "INSERT INTO gfx_manual_associations "
                    "(gfx_id, item_id, decision, confidence, notes, created_at, updated_at) "
                    "VALUES (?, ?, ?, 1.0, ?, ?, ?) "
                    "ON CONFLICT(gfx_id, item_id) DO UPDATE SET "
                    "decision = 'VALIDATED', notes = excluded.notes, updated_at = excluded.updated_at",
                    (gfx_id, item_id, notes, now, now),
                )
                _history(conn, gfx_id, item_id, "validate", old, "CONFIRMED", notes)
                conn.execute(
                    "INSERT INTO gfx_overrides VALUES (?, ?) "
                    "ON CONFLICT(gfx_id) DO UPDATE SET item_id = excluded.item_id",
                    (gfx_id, item_id),
                )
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
        return {int(r["id"]) for r in json.loads(self._resources_path.read_text())}

    def _mapping_row(self, gfx_id: int) -> dict[str, Any] | None:
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT item_id, status, confidence, source FROM gfx_resource_mapping WHERE gfx_id = ?",
                    (gfx_id,),
                ).fetchone()
        except sqlite3.OperationalError:
            return None  # pipeline tables not built yet
        if row is None:
            return None
        return {"item_id": row[0], "status": row[1], "confidence": row[2], "source": row[3]}


def _history(
    conn: sqlite3.Connection,
    gfx_id: int,
    item_id: int | None,
    event: str,
    old: dict[str, Any] | None,
    new_status: str | None,
    notes: str,
) -> None:
    conn.execute(
        "INSERT INTO gfx_mapping_history "
        "(gfx_id, item_id, event, old_item_id, old_status, new_status, source, notes, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 'admin', ?, ?)",
        (
            gfx_id,
            item_id,
            event,
            old["item_id"] if old else None,
            old["status"] if old else None,
            new_status,
            notes,
            _now(),
        ),
    )
