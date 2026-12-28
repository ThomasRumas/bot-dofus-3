"""Feature: map resource lookup.

Reads the sqlite produced by ``tools/map-extractor`` (extracted from a local Dofus 3
client) and answers, for a Dofus map coordinate ``(x, y)``, which cells carry
interactive (harvestable) elements and which resource each cell holds.

The client ships no gfxId -> resource join, so the mapping is built in priority order:

1. ``cell_overrides`` / ``gfx_overrides`` — runtime (OCR in game) or hand confirmations
   (authoritative, exact).
2. ``gfx_resource_mapping`` — the resolved global mapping from :mod:`gfx_resolution`
   (status + confidence: CONFIRMED / PROBABLE / AMBIGUOUS / EXCEPTION / CANDIDATE).

:meth:`ResourceDatabase.get_resource` resolves a gfxId to its best resource with its
status; :meth:`ResourceDatabase.resolved_resource` returns the resource the bot may
target on a cell (runtime-confirmed, or a PROBABLE/CONFIRMED mapping);
:meth:`ResourceDatabase.record_cell_resource` writes what the bot confirmed in game
back into ``cell_overrides``.

Note: ``(x, y)`` is not globally unique in ``MapInformationData`` (instance/dungeon maps
share coordinates, e.g. many at ``(0, 0)``). Results therefore carry ``map_id`` so the
caller can disambiguate.
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from bot_dofus_3.domain.resources import ResourceCell, ResourceSummary
from bot_dofus_3.domain.tooltip import normalize_name
from bot_dofus_3.infrastructure.db import session_scope
from bot_dofus_3.infrastructure.repositories import (
    CandidateRepository,
    CellOverrideRepository,
    ManualRepository,
    MappingRepository,
)

__all__ = [
    "ResourceCell",
    "ResourceDatabase",
    "ResourceInfo",
    "ResourceSummary",
    "apply_gfx_overrides",
]


@dataclass(frozen=True)
class ResourceInfo:
    """The resource a gfxId resolves to: localized names + resolution status."""

    item_id: int
    name_en: str | None
    name_fr: str | None
    match_score: float
    verified: bool = False  # hand/runtime-labelled, not guessed by the resolver
    status: str = ""  # CONFIRMED / PROBABLE / AMBIGUOUS / EXCEPTION / CANDIDATE / UNKNOWN
    confidence: float = 0.0


def apply_gfx_overrides(db_path: str | Path, csv_path: str | Path) -> int:
    """Load the hand labels of a worklist CSV into ``gfx_overrides`` (idempotent).

    Rows whose ``label_item_id`` is empty are skipped; every other row is a confirmed
    gfxId -> resource, and wins over the distribution matcher. Returns the number loaded.
    The page that ``tools/sprite-export/build_page.py`` builds downloads the same thing as
    ``gfx_id,item_id``, so either column name is read.
    """
    rows: list[tuple[int, int]] = []
    with open(csv_path, newline="") as f:
        for row in csv.DictReader(f):
            label = (row.get("label_item_id") or row.get("item_id") or "").strip()
            if label:
                rows.append((int(row["gfx_id"]), int(label)))
    with session_scope(db_path) as session:
        ManualRepository(session).upsert_hand_labels(rows)
    return len(rows)


class ResourceDatabase:
    """Query harvested map interactives and their resources by world-map coordinate."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)

    def get_map_resources(
        self,
        x: int,
        y: int,
        *,
        world_map: int | None = None,
    ) -> list[ResourceCell]:
        """Return the cells with an interactive element at map ``(x, y)``.

        ``world_map`` narrows the lookup when several maps share ``(x, y)``. Cells
        without a position (``cell_id`` NULL) are skipped.
        """
        sql = (
            "SELECT i.map_id, i.cell_id, i.gfx_id FROM interactions i "
            "JOIN maps m ON m.map_id = i.map_id "
            "WHERE m.pos_x = ? AND m.pos_y = ? AND i.cell_id IS NOT NULL"
        )
        params: list[object] = [x, y]
        if world_map is not None:
            sql += " AND m.world_map = ?"
            params.append(world_map)
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [ResourceCell(map_id=int(r[0]), cell_id=int(r[1]), gfx_id=r[2]) for r in rows]

    def count_at(self, x: int, y: int, *, world_map: int | None = None) -> int:
        """How many interactive elements sit on map ``(x, y)``."""
        return len(self.get_map_resources(x, y, world_map=world_map))

    def get_resource_summary(
        self,
        x: int,
        y: int,
        *,
        world_map: int | None = None,
    ) -> list[ResourceSummary]:
        """The harvestable resources of map ``(x, y)``, grouped by resource with their cells.

        Cells whose gfxId has no resolved resource are left out.
        """
        cells_by_resource: dict[tuple[int, bool], list[int]] = {}
        names: dict[int, tuple[str | None, str | None]] = {}
        for cell in self.get_map_resources(x, y, world_map=world_map):
            # a runtime/hand confirmation for this exact cell wins over the gfx mapping
            override = self._cell_override(cell.map_id, cell.cell_id)
            if override is not None:
                item_id, verified = override
                if item_id not in names:
                    names[item_id] = self._resource_names(item_id)
                cells_by_resource.setdefault((item_id, verified), []).append(cell.cell_id)
                continue
            resolved = self.mapping_of(cell.gfx_id)
            if resolved is None:
                continue
            item_id = resolved[0]
            cells_by_resource.setdefault((item_id, False), []).append(cell.cell_id)
            if item_id not in names:
                names[item_id] = self._resource_names(item_id)
        return [
            ResourceSummary(
                item_id=item,
                name_en=names[item][0],
                name_fr=names[item][1],
                cells=tuple(sorted(cells)),
                verified=verified,
            )
            for (item, verified), cells in cells_by_resource.items()
        ]

    def mapping_of(self, gfx_id: int | None) -> tuple[int, str, float] | None:
        """The resolved mapping for a gfx: ``(item_id, status, confidence)`` or None."""
        if gfx_id is None:
            return None
        with session_scope(self._db_path) as session:
            return MappingRepository(session).status_of(gfx_id)

    def resolved_resource(self, map_id: int, cell_id: int, gfx_id: int | None) -> int | None:
        """The resource the bot may target on this cell: runtime-confirmed, else a
        PROBABLE/CONFIRMED gfx mapping. None when the association is not trustworthy
        enough to harvest automatically."""
        override = self._cell_override(map_id, cell_id)
        if override is not None:
            return override[0]
        resolved = self.mapping_of(gfx_id)
        if resolved is not None and resolved[1] in ("PROBABLE", "CONFIRMED"):
            return resolved[0]
        return None

    def get_resource(self, gfx_id: int | None) -> ResourceInfo | None:
        """Resolve a gfxId to its harvestable resource, or None when unknown.

        Priority: a hand label in ``gfx_overrides`` wins; then the resolved mapping
        (any status). The table is optional, so None is returned before it is built.
        """
        if gfx_id is None:
            return None
        with session_scope(self._db_path) as session:
            item_id = ManualRepository(session).hand_label_for(gfx_id)
        if item_id is not None:
            name_en, name_fr = self._resource_names(item_id)
            return ResourceInfo(
                item_id=item_id, name_en=name_en, name_fr=name_fr,
                match_score=1.0, verified=True, status="CONFIRMED", confidence=1.0,
            )
        resolved = self.mapping_of(gfx_id)
        if resolved is None:
            return None
        item_id, status, confidence = resolved
        name_en, name_fr = self._resource_names(item_id)
        return ResourceInfo(
            item_id=item_id, name_en=name_en, name_fr=name_fr,
            match_score=confidence, verified=False, status=status, confidence=confidence,
        )

    def get_candidates(self, gfx_id: int | None) -> list[ResourceInfo]:
        """Every resource a gfxId could be, best evidence first.

        A hand label collapses to a single verified candidate; otherwise the
        aggregated candidates from :mod:`gfx_resolution` are returned. Empty when
        the graphic has no known resource.
        """
        if gfx_id is None:
            return []
        with session_scope(self._db_path) as session:
            item_id = ManualRepository(session).hand_label_for(gfx_id)
        if item_id is not None:
            name_en, name_fr = self._resource_names(item_id)
            return [
                ResourceInfo(
                    item_id=item_id, name_en=name_en, name_fr=name_fr,
                    match_score=1.0, verified=True, status="CONFIRMED", confidence=1.0,
                )
            ]
        with session_scope(self._db_path) as session:
            ranked = CandidateRepository(session).ranked_for(gfx_id)
        out: list[ResourceInfo] = []
        for item, share in ranked:
            name_en, name_fr = self._resource_names(item)
            out.append(
                ResourceInfo(
                    item_id=item, name_en=name_en, name_fr=name_fr,
                    match_score=float(share), verified=False,
                )
            )
        return out

    def record_cell_resource(
        self, map_id: int, cell_id: int, gfx_id: int | None, item_id: int, source: str = "runtime"
    ) -> None:
        """Store what the bot confirmed in game: this cell holds this resource.

        A runtime/hand confirmation for a specific cell outranks every gfx-level guess.
        Idempotent: re-recording the same cell replaces its resource.
        """
        with session_scope(self._db_path) as session:
            CellOverrideRepository(session).upsert(map_id, cell_id, gfx_id, item_id, source)

    def resolve_item_id(self, normalized_text: str) -> int | None:
        """The item_id whose fr/en name appears in the normalised tooltip text.

        The OCR text also carries noise ("+0%", "XP", "Faucher"). A resource matches
        when its normalised name appears as a whole word (word boundaries), so a short
        name like "Or" does not falsely match inside "Orge". Returns ``None`` when no
        known resource name is present.
        """
        if not normalized_text:
            return None
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute("SELECT item_id, name_en, name_fr FROM resources").fetchall()
        except sqlite3.OperationalError as exc:
            # The resources view is optional (a fresh DB has none): absent -> no names.
            # Any other failure (locked, malformed) must surface, not read as empty.
            if "no such" not in str(exc):
                raise
            return None
        for item_id, name_en, name_fr in rows:
            for name in (name_en, name_fr):
                if name and re.search(rf"\b{re.escape(normalize_name(name))}\b", normalized_text):
                    return int(item_id)
        return None

    def cell_resource(self, map_id: int, cell_id: int) -> int | None:
        """The runtime-confirmed item_id for one cell, or ``None`` if unverified."""
        with session_scope(self._db_path) as session:
            return CellOverrideRepository(session).get(map_id, cell_id)

    def _cell_override(self, map_id: int, cell_id: int) -> tuple[int, bool] | None:
        """The confirmed resource of one cell, or None."""
        with session_scope(self._db_path) as session:
            item_id = CellOverrideRepository(session).get(map_id, cell_id)
        return (item_id, True) if item_id is not None else None

    def _resource_names(self, item_id: int) -> tuple[str | None, str | None]:
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT name_en, name_fr FROM resources WHERE item_id = ?", (item_id,)
                ).fetchone()
        except sqlite3.OperationalError as exc:
            # Same optional-view rule as resolve_item_id: absent -> no names,
            # any other failure surfaces.
            if "no such" not in str(exc):
                raise
            return (None, None)
        return (row[0], row[1]) if row is not None else (None, None)
