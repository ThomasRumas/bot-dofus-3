"""Manual mapping operations: validate / reject / mark ambiguous / remove.

Every decision is written transactionally into ``gfx_manual_associations`` with a
``gfx_mapping_history`` entry, kept in sync with the legacy ``gfx_overrides`` hand-label
channel, and then the whole resolution pipeline is rebuilt so global statistics,
candidate rankings, conflicts and the unresolved queue reflect the decision. A manual
decision that contradicts the automatic mapping is recorded as a
``manual_superseded`` conflict — never silently overwritten.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bot_dofus_3.services.gfx_resolution import (
    AMBIGUOUS_DECISION,
    REJECTED,
    VALIDATED,
    build_observations,
    ensure_manual_schema,
)
from bot_dofus_3.studio import confidence
from bot_dofus_3.studio.config import StudioConfig

__all__ = ["bulk_validate", "mark_ambiguous", "reject", "remove_association", "validate"]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _valid_items(cfg: StudioConfig) -> set[int] | None:
    """The dofus-maps resource whitelist, when the cache is present."""
    if not cfg.dofus_resources.exists():
        return None
    return {int(r["id"]) for r in json.loads(cfg.dofus_resources.read_text())}


def _rebuild(db_path: Path, cfg: StudioConfig) -> None:
    """Rebuild observations then re-score every gfx with the single tier scorer."""
    build_observations(db_path, cfg.maps_path, _valid_items(cfg))
    confidence.score_all(db_path)


def _mapping_row(db_path: Path, gfx_id: int) -> dict[str, Any] | None:
    try:
        with sqlite3.connect(db_path) as conn:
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


def validate(
    db_path: Path,
    cfg: StudioConfig,
    gfx_id: int,
    item_id: int,
    notes: str = "",
    confidence: float = 1.0,
) -> dict[str, object]:
    ensure_manual_schema(db_path)
    """Validate one gfx -> resource association (idempotent upsert)."""
    now = _now()
    with sqlite3.connect(db_path) as conn:
        old = _mapping_row(db_path, gfx_id)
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
    _rebuild(db_path, cfg)
    with sqlite3.connect(db_path) as conn:
        superseded = [
            int(r[0])
            for r in conn.execute(
                "SELECT item_id FROM gfx_mapping_conflicts WHERE gfx_id = ? AND reason = 'manual_superseded'",
                (gfx_id,),
            )
        ]
    return {"old": old, "new": _mapping_row(db_path, gfx_id), "superseded": superseded}


def reject(
    db_path: Path, cfg: StudioConfig, gfx_id: int, item_id: int, notes: str = ""
) -> dict[str, object]:
    ensure_manual_schema(db_path)
    """Reject one candidate: it is excluded from the ranking on every rebuild."""
    with sqlite3.connect(db_path) as conn:
        old = _mapping_row(db_path, gfx_id)
        conn.execute(
            "INSERT INTO gfx_manual_associations "
            "(gfx_id, item_id, decision, confidence, notes, created_at, updated_at) "
            "VALUES (?, ?, ?, 1.0, ?, ?, ?) "
            "ON CONFLICT(gfx_id, item_id) DO UPDATE SET "
            "decision = 'REJECTED', notes = excluded.notes, updated_at = excluded.updated_at",
            (gfx_id, item_id, REJECTED, notes, _now(), _now()),
        )
        _history(conn, gfx_id, item_id, "reject", old, old["status"] if old else None, notes)
    _rebuild(db_path, cfg)
    return {"old": old, "new": _mapping_row(db_path, gfx_id)}


def mark_ambiguous(
    db_path: Path, cfg: StudioConfig, gfx_id: int, item_id: int | None, notes: str = ""
) -> dict[str, object]:
    ensure_manual_schema(db_path)
    """Mark the gfx (or one of its associations) as deliberately ambiguous."""
    with sqlite3.connect(db_path) as conn:
        old = _mapping_row(db_path, gfx_id)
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
    _rebuild(db_path, cfg)
    return {"old": old, "new": _mapping_row(db_path, gfx_id)}


def remove_association(
    db_path: Path, cfg: StudioConfig, gfx_id: int, item_id: int | None
) -> dict[str, object]:
    ensure_manual_schema(db_path)
    """Remove a manual association; the automatic resolution takes over again."""
    with sqlite3.connect(db_path) as conn:
        old = _mapping_row(db_path, gfx_id)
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
    _rebuild(db_path, cfg)
    return {"old": old, "new": _mapping_row(db_path, gfx_id)}


def bulk_validate(
    db_path: Path, cfg: StudioConfig, pairs: list[tuple[int, int]], notes: str = ""
) -> dict[str, object]:
    ensure_manual_schema(db_path)
    """Validate several explicitly selected pairs in one transaction, then rebuild once."""
    now = _now()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS gfx_overrides (gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL)"
        )
        for gfx_id, item_id in pairs:
            old = _mapping_row(db_path, gfx_id)
            conn.execute(
                "INSERT INTO gfx_manual_associations "
                "(gfx_id, item_id, decision, confidence, notes, created_at, updated_at) "
                "VALUES (?, ?, 'VALIDATED', 1.0, ?, ?, ?) "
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
    _rebuild(db_path, cfg)
    return {"validated": len(pairs)}
