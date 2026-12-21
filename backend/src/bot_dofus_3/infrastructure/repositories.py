"""Repositories for the bot-owned tables: one method per access pattern the old
raw SQL had, every query expressed through the declarative models.

Reads that must tolerate a missing (or legacy, partial) table catch
``sqlalchemy.exc.OperationalError`` — the same ``None``/``[]`` fallback the old
call sites got from ``sqlite3.OperationalError`` (it also covers a missing
column, e.g. a pre-``source`` mapping table). Since 012 every optional-table
read tolerates: a missing table reads as "no data", never as an error.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any, cast

from sqlalchemy import ColumnExpressionArgument, case, delete, func, select
from sqlalchemy.dialects.sqlite import Insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from bot_dofus_3.infrastructure.models import (
    Base,
    CellOverride,
    GfxManualAssociation,
    GfxMappingConflict,
    GfxMappingHistory,
    GfxObservation,
    GfxOverride,
    GfxResourceCandidate,
    GfxResourceMapping,
)

__all__ = [
    "CandidateRepository",
    "CellOverrideRepository",
    "ManualRepository",
    "MappingRepository",
    "ObservationRepository",
]

#: column order of ``gfx_observations``, kept for positional row tuples
_OBSERVATION_COLUMNS = (
    "source", "coord", "map_id", "cell_id", "gfx_id", "item_id", "method", "exact", "sub_area_id",
)
#: column order of ``gfx_resource_candidates``
_CANDIDATE_COLUMNS = (
    "gfx_id", "item_id", "obs_count", "maps", "subzones", "verified_count", "share",
)
#: column order of the resolver's ``gfx_resource_mapping`` writes
_MAPPING_COLUMNS = ("gfx_id", "item_id", "status", "confidence", "updated_at", "source")
#: column order of ``gfx_mapping_conflicts``
_CONFLICT_COLUMNS = ("map_id", "gfx_id", "item_id", "reason")


def _insert_many(
    session: Session, stmt: Insert, rows: Sequence[Sequence[Any]], columns: tuple[str, ...]
) -> None:
    """Insert positional row tuples one parameter set per row (``executemany``),
    like the old raw-SQL bulk inserts. A single multi-row ``VALUES`` statement
    would exceed SQLite's bound-parameter limit on real-data-sized snapshots."""
    if rows:
        session.execute(stmt, [dict(zip(columns, row, strict=True)) for row in rows])


class ObservationRepository:
    """``gfx_observations``: the evidence snapshot the pipeline rebuilds."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_all(self, rows: Sequence[Sequence[Any]]) -> None:
        """Delete the snapshot and insert the rebuilt rows (caller sorts/dedups)."""
        self._session.execute(delete(GfxObservation))
        _insert_many(self._session, sqlite_insert(GfxObservation), rows, _OBSERVATION_COLUMNS)

    def count(self) -> int:
        return int(
            self._session.execute(
                select(func.count()).select_from(GfxObservation)
            ).scalar_one()
        )

    def observed_items(self, gfx_id: int) -> list[int]:
        """The distinct item_ids observed for one gfx."""
        rows = self._session.execute(
            select(GfxObservation.item_id)
            .where(GfxObservation.gfx_id == gfx_id)
            .distinct()
        )
        return [int(item) for (item,) in rows]

    def observed_gfxs(self) -> list[int]:
        """Every gfx with at least one observation."""
        rows = self._session.execute(select(GfxObservation.gfx_id).distinct())
        return [int(gfx) for (gfx,) in rows]

    def totals_by_gfx(self) -> dict[int, int]:
        """Observation count per gfx (the candidate-share denominator)."""
        rows = self._session.execute(
            select(GfxObservation.gfx_id, func.count()).group_by(GfxObservation.gfx_id)
        )
        return {int(gfx): int(total) for gfx, total in rows}

    def aggregate_rows(self) -> list[tuple[int, int, int, int, int, int]]:
        """(gfx, item, obs, distinct coords, distinct subzones, verified) per pair."""
        rows = self._session.execute(
            select(
                GfxObservation.gfx_id,
                GfxObservation.item_id,
                func.count(),
                func.count(
                    func.distinct(
                        case((GfxObservation.coord != "*", GfxObservation.coord))
                    )
                ),
                func.count(
                    func.distinct(
                        case((GfxObservation.sub_area_id >= 0, GfxObservation.sub_area_id))
                    )
                ),
                func.sum(
                    case((GfxObservation.source.in_(("runtime", "hand")), 1), else_=0)
                ),
            ).group_by(GfxObservation.gfx_id, GfxObservation.item_id)
        )
        return [(int(g), int(i), int(o), int(m), int(s), int(v)) for g, i, o, m, s, v in rows]

    def tier_counts(self, gfx_id: int, item_id: int) -> tuple[int, int, int, int, int]:
        """(runtime obs, runtime distinct maps, hand obs, dofus exact, dofus hungarian)."""
        base = (GfxObservation.gfx_id == gfx_id, GfxObservation.item_id == item_id)
        runtime = GfxObservation.source == "runtime"
        dofus = GfxObservation.source == "dofus_maps"

        def count(*conditions: ColumnExpressionArgument[bool]) -> int:
            stmt = select(func.count()).select_from(GfxObservation).where(*base, *conditions)
            return int(self._session.execute(stmt).scalar_one())

        return (
            count(runtime),
            int(
                self._session.execute(
                    select(func.count(func.distinct(GfxObservation.map_id))).where(*base, runtime)
                ).scalar_one()
            ),
            count(GfxObservation.source == "hand"),
            count(dofus, GfxObservation.exact == 1),
            count(dofus, GfxObservation.method == "hungarian_counts"),
        )


class CandidateRepository:
    """``gfx_resource_candidates``: the global per-(gfx, item) evidence tally."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_all(self, rows: Sequence[Sequence[Any]]) -> None:
        self._session.execute(delete(GfxResourceCandidate))
        _insert_many(
            self._session, sqlite_insert(GfxResourceCandidate), rows, _CANDIDATE_COLUMNS
        )

    def all_rows(self) -> list[tuple[int, int, int, int, int, int, float]]:
        rows = self._session.execute(
            select(
                GfxResourceCandidate.gfx_id,
                GfxResourceCandidate.item_id,
                GfxResourceCandidate.obs_count,
                GfxResourceCandidate.maps,
                GfxResourceCandidate.subzones,
                GfxResourceCandidate.verified_count,
                GfxResourceCandidate.share,
            )
        )
        return [(int(g), int(i), int(o), int(m), int(s), int(v), float(sh))
                for g, i, o, m, s, v, sh in rows]

    def ranked_for(self, gfx_id: int) -> list[tuple[int, float]]:
        """(item_id, share) best evidence first; [] when the table is not built yet.

        Score order: ``3 * verified_count + maps`` (VERIFY_WEIGHT 3, as the old SQL
        literal), then obs_count, then item_id.
        """
        try:
            rows = self._session.execute(
                select(GfxResourceCandidate.item_id, GfxResourceCandidate.share)
                .where(GfxResourceCandidate.gfx_id == gfx_id)
                .order_by(
                    (3 * GfxResourceCandidate.verified_count + GfxResourceCandidate.maps).desc(),
                    GfxResourceCandidate.obs_count.desc(),
                    GfxResourceCandidate.item_id,
                )
            )
        except OperationalError:
            return []
        return [(int(item), float(share)) for item, share in rows]


class MappingRepository:
    """``gfx_resource_mapping`` + ``gfx_mapping_conflicts``: the resolver output."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_mapping(self, rows: Sequence[Sequence[Any]]) -> None:
        """(gfx, item, status, confidence, updated_at, source); caller sorts."""
        self._session.execute(delete(GfxResourceMapping))
        _insert_many(self._session, sqlite_insert(GfxResourceMapping), rows, _MAPPING_COLUMNS)

    def replace_conflicts(self, rows: Sequence[Sequence[Any]]) -> None:
        """Delete and re-insert, skipping primary-key duplicates (INSERT OR IGNORE)."""
        self._session.execute(delete(GfxMappingConflict))
        _insert_many(
            self._session,
            sqlite_insert(GfxMappingConflict).on_conflict_do_nothing(),
            rows,
            _CONFLICT_COLUMNS,
        )

    def status_of(self, gfx_id: int) -> tuple[int, str, float] | None:
        """(item_id, status, confidence); None when unmapped or the table is missing."""
        try:
            row = self._session.execute(
                select(
                    GfxResourceMapping.item_id,
                    GfxResourceMapping.status,
                    GfxResourceMapping.confidence,
                ).where(GfxResourceMapping.gfx_id == gfx_id)
            ).first()
        except OperationalError:
            return None
        if row is None or row[0] is None:
            return None
        return (int(row[0]), str(row[1]), float(row[2]))

    def full_row(self, gfx_id: int) -> dict[str, Any] | None:
        """The studio's mapping view; None when missing or the table is pre-``source``."""
        try:
            row = self._session.execute(
                select(
                    GfxResourceMapping.item_id,
                    GfxResourceMapping.status,
                    GfxResourceMapping.confidence,
                    GfxResourceMapping.source,
                ).where(GfxResourceMapping.gfx_id == gfx_id)
            ).first()
        except OperationalError:
            return None
        if row is None:
            return None
        return {"item_id": row[0], "status": row[1], "confidence": row[2], "source": row[3]}

    def mapped_pairs(self) -> list[tuple[int, int, str, float]]:
        """Resolved (gfx_id, item_id, status, confidence) for every mapped gfx."""
        rows = self._session.execute(
            select(
                GfxResourceMapping.gfx_id,
                GfxResourceMapping.item_id,
                GfxResourceMapping.status,
                GfxResourceMapping.confidence,
            ).where(GfxResourceMapping.item_id.is_not(None))
        )
        # the Python filter narrows the nullable item_id type; the SQL WHERE
        # already guarantees no NULL reaches it
        return [(int(g), int(i), str(s), float(c)) for g, i, s, c in rows if i is not None]

    def rows_for_gfxs(self, gfx_ids: Collection[int]) -> dict[int, tuple[int, str]]:
        """gfx -> (item_id, status) for the given gfx ids; {} for an empty input."""
        if not gfx_ids:
            return {}
        rows = self._session.execute(
            select(
                GfxResourceMapping.gfx_id,
                GfxResourceMapping.item_id,
                GfxResourceMapping.status,
            ).where(GfxResourceMapping.gfx_id.in_(gfx_ids))
        )
        # cast: the old SQL did the same unguarded int() — a NULL item_id still raises
        return {int(g): (cast(int, i), str(s)) for g, i, s in rows}

    def superseded_items(self, gfx_id: int, reason: str) -> list[int]:
        rows = self._session.execute(
            select(GfxMappingConflict.item_id).where(
                GfxMappingConflict.gfx_id == gfx_id, GfxMappingConflict.reason == reason
            )
        )
        return [int(item) for (item,) in rows]

    def conflict_count(self) -> int:
        return int(
            self._session.execute(
                select(func.count()).select_from(GfxMappingConflict)
            ).scalar_one()
        )


class ManualRepository:
    """``gfx_manual_associations`` + ``gfx_mapping_history`` + ``gfx_overrides``:
    the admin decision workflow, its audit trail and the hand-label channel."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_association(
        self,
        gfx_id: int,
        item_id: int,
        decision: str,
        notes: str,
        now: str,
        confidence: float = 1.0,
        *,
        touch_confidence: bool = False,
    ) -> None:
        """Insert-or-refresh one decision. ``touch_confidence`` refreshes the stored
        confidence on conflict (validate only); reject/ambiguous/bulk keep it."""
        stmt = sqlite_insert(GfxManualAssociation).values(
            gfx_id=gfx_id,
            item_id=item_id,
            decision=decision,
            confidence=confidence,
            notes=notes,
            created_at=now,
            updated_at=now,
        )
        excluded = stmt.excluded
        set_: dict[str, Any] = {
            "decision": decision,
            "notes": excluded.notes,
            "updated_at": excluded.updated_at,
        }
        if touch_confidence:
            set_["confidence"] = excluded.confidence
        self._session.execute(
            stmt.on_conflict_do_update(index_elements=["gfx_id", "item_id"], set_=set_)
        )

    def associations_for(self, gfx_id: int) -> list[tuple[int, str, float]]:
        """(item_id, decision, confidence) for one gfx; [] when the table is missing."""
        try:
            rows = self._session.execute(
                select(
                    GfxManualAssociation.item_id,
                    GfxManualAssociation.decision,
                    GfxManualAssociation.confidence,
                ).where(GfxManualAssociation.gfx_id == gfx_id)
            )
        except OperationalError:
            return []
        return [(int(item), str(decision), float(conf)) for item, decision, conf in rows]

    def all_associations(self) -> list[tuple[int, int, str, float]]:
        """(gfx_id, item_id, decision, confidence) for every decision; [] when missing."""
        try:
            rows = self._session.execute(
                select(
                    GfxManualAssociation.gfx_id,
                    GfxManualAssociation.item_id,
                    GfxManualAssociation.decision,
                    GfxManualAssociation.confidence,
                )
            )
        except OperationalError:
            return []
        return [(int(g), int(i), str(d), float(c)) for g, i, d, c in rows]

    def delete_association(self, gfx_id: int, item_id: int | None) -> None:
        """Remove one association, or every association of the gfx when ``item_id`` is None."""
        stmt = delete(GfxManualAssociation).where(GfxManualAssociation.gfx_id == gfx_id)
        if item_id is not None:
            stmt = stmt.where(GfxManualAssociation.item_id == item_id)
        self._session.execute(stmt)

    def count_for_gfx(self, gfx_id: int) -> int:
        return int(
            self._session.execute(
                select(func.count())
                .select_from(GfxManualAssociation)
                .where(GfxManualAssociation.gfx_id == gfx_id)
            ).scalar_one()
        )

    def add_history(
        self,
        gfx_id: int,
        item_id: int | None,
        event: str,
        old: dict[str, Any] | None,
        new_status: str | None,
        notes: str,
        now: str,
    ) -> None:
        """One audit-trail row; the decision source is always ``admin``."""
        self._session.execute(
            sqlite_insert(GfxMappingHistory).values(
                gfx_id=gfx_id,
                item_id=item_id,
                event=event,
                old_item_id=old["item_id"] if old else None,
                old_status=old["status"] if old else None,
                new_status=new_status,
                source="admin",
                notes=notes,
                created_at=now,
            )
        )

    def upsert_hand_labels(self, pairs: Sequence[tuple[int, int]]) -> None:
        """Idempotent hand-label upsert; creates ``gfx_overrides`` when missing."""
        self._ensure_hand_table()
        if not pairs:
            return
        stmt = sqlite_insert(GfxOverride)
        self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=["gfx_id"], set_={"item_id": stmt.excluded.item_id}
            ),
            [{"gfx_id": gfx, "item_id": item} for gfx, item in pairs],
        )

    def hand_labels(self) -> list[tuple[int, int]]:
        """All (gfx, item) hand labels; [] when the table is missing."""
        try:
            rows = self._session.execute(select(GfxOverride.gfx_id, GfxOverride.item_id))
        except OperationalError:
            return []
        return [(int(g), int(i)) for g, i in rows]

    def hand_label_for(self, gfx_id: int) -> int | None:
        """The hand-labelled item for one gfx; None when unknown or the table is missing."""
        try:
            row = self._session.execute(
                select(GfxOverride.item_id).where(GfxOverride.gfx_id == gfx_id)
            ).first()
        except OperationalError:
            return None
        return int(row[0]) if row is not None else None

    def delete_hand_label(self, gfx_id: int) -> None:
        self._session.execute(delete(GfxOverride).where(GfxOverride.gfx_id == gfx_id))

    def _ensure_hand_table(self) -> None:
        # the session's own connection: the old code ran CREATE TABLE IF NOT EXISTS
        # inside the same write transaction (a second connection would hit the write lock)
        Base.metadata.create_all(
            self._session.connection(), tables=[Base.metadata.tables["gfx_overrides"]]
        )


class CellOverrideRepository:
    """``cell_overrides``: what the bot confirmed in game."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(
        self,
        map_id: int,
        cell_id: int,
        gfx_id: int | None,
        item_id: int,
        source: str,
    ) -> None:
        """Record one cell confirmation; creates ``cell_overrides`` when missing.

        Re-recording the same cell replaces its item and source (the gfx stays).
        """
        # the session's own connection, like the old same-transaction CREATE IF NOT EXISTS
        Base.metadata.create_all(
            self._session.connection(), tables=[Base.metadata.tables["cell_overrides"]]
        )
        stmt = sqlite_insert(CellOverride).values(
            map_id=map_id, cell_id=cell_id, gfx_id=gfx_id, item_id=item_id, source=source
        )
        self._session.execute(
            stmt.on_conflict_do_update(
                index_elements=["map_id", "cell_id"],
                set_={"item_id": stmt.excluded.item_id, "source": stmt.excluded.source},
            )
        )

    def get(self, map_id: int, cell_id: int) -> int | None:
        """The confirmed item_id for one cell; None when unconfirmed or table missing."""
        try:
            row = self._session.execute(
                select(CellOverride.item_id).where(
                    CellOverride.map_id == map_id, CellOverride.cell_id == cell_id
                )
            ).first()
        except OperationalError:
            return None
        # cast: the old code did the same unguarded int() — a NULL item_id still raises
        return cast(int, row[0]) if row is not None else None

    def rows_for_map(self, map_id: int) -> list[tuple[int, int]]:
        """(cell_id, item_id) per confirmed cell — [] when the table is missing.

        The real DB ships without ``cell_overrides`` until the first write; a missing
        table means no overrides exist, so the review grid answers like an empty set
        instead of failing (012 supersedes the old propagate-a-missing-table decision).
        """
        try:
            rows = self._session.execute(
                select(CellOverride.cell_id, CellOverride.item_id).where(
                    CellOverride.map_id == map_id
                )
            )
        except OperationalError:
            return []
        # cast: the old code did the same unguarded int() — a NULL item_id still raises
        return [(int(cell), cast(int, item)) for cell, item in rows]

    def all_rows(self) -> list[tuple[Any, ...]]:
        """(map_id, cell_id, gfx_id, item_id, source) raw; [] when the table is missing.

        Values stay raw (may be None) so callers apply the same null handling as
        the old SQL + Python filter did.
        """
        try:
            rows = self._session.execute(
                select(
                    CellOverride.map_id,
                    CellOverride.cell_id,
                    CellOverride.gfx_id,
                    CellOverride.item_id,
                    CellOverride.source,
                )
            )
        except OperationalError:
            return []
        return [tuple(row) for row in rows]
