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
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bot_dofus_3.services.ocr import normalize_name

__all__ = [
    "ResourceCell",
    "ResourceDatabase",
    "ResourceInfo",
    "ResourceSummary",
    "apply_gfx_overrides",
    "build_gfx_worklist",
]


@dataclass(frozen=True)
class ResourceCell:
    """One interactive element on a map: which map, which cell, which graphic."""

    map_id: int
    cell_id: int
    gfx_id: int | None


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


@dataclass(frozen=True)
class ResourceSummary:
    """One resource on a map: what it is and which cells hold it."""

    item_id: int
    name_en: str | None
    name_fr: str | None
    cells: tuple[int, ...]
    verified: bool = False


def _count_jaccard(a: Mapping[int, int], b: Mapping[int, int]) -> float:
    """Generalized Jaccard over per-sub-area counts: 1.0 iff the distributions match."""
    keys = a.keys() | b.keys()
    inter = sum(min(a.get(k, 0), b.get(k, 0)) for k in keys)
    union = sum(max(a.get(k, 0), b.get(k, 0)) for k in keys)
    return inter / union if union else 0.0


def _observed_distributions(db_path: str | Path) -> dict[int, dict[int, int]]:
    """gfxId -> {subAreaId: interactive count}, over maps with a real sub-area."""
    sql = (
        "SELECT i.gfx_id, m.sub_area_id, COUNT(*) FROM interactions i "
        "JOIN maps m ON m.map_id = i.map_id "
        "WHERE i.gfx_id IS NOT NULL AND m.sub_area_id > 0 "
        "GROUP BY i.gfx_id, m.sub_area_id"
    )
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(sql).fetchall()
    observed: dict[int, dict[int, int]] = {}
    for gfx, sub, cnt in rows:
        observed.setdefault(int(gfx), {})[int(sub)] = int(cnt)
    return observed


def _expected_distributions(db_path: str | Path) -> dict[int, dict[int, int]]:
    """itemId -> {subAreaId: node count} from resource_subarea_counts."""
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT item_id, sub_area_id, count FROM resource_subarea_counts"
        ).fetchall()
    expected: dict[int, dict[int, int]] = {}
    for item, sub, cnt in rows:
        expected.setdefault(int(item), {})[int(sub)] = int(cnt)
    return expected


def build_gfx_worklist(db_path: str | Path, out_path: str | Path) -> int:
    """Write the CSV of gfxIds to label by hand, one row per gfxId the client uses.

    Each row carries the matcher's best guess (so only the wrong ones need editing) and an
    empty ``label_item_id`` column to fill in. :func:`apply_gfx_overrides` loads the rows
    you filled. Returns the number of rows written.
    """
    observed = _observed_distributions(db_path)
    expected = _expected_distributions(db_path)
    with sqlite3.connect(db_path) as conn:
        names = {
            int(i): (name_en, name_fr)
            for i, name_en, name_fr in conn.execute(
                "SELECT item_id, name_en, name_fr FROM resources"
            )
        }
    with open(out_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "gfx_id",
                "nodes",
                "sub_areas",
                "guess_item_id",
                "guess_name",
                "guess_score",
                "label_item_id",
            ]
        )
        for gfx, obs in sorted(observed.items()):
            ranked = sorted(
                ((item, _count_jaccard(obs, exp)) for item, exp in expected.items()),
                key=lambda e: -e[1],
            )
            item, score = ranked[0] if ranked else (None, 0.0)
            name = names.get(item, (None, None))[1] or names.get(item, (None, None))[0] or ""
            nodes = sum(obs.values())
            writer.writerow([gfx, nodes, len(obs), item or "", name, f"{score:.2f}", ""])
    return len(observed)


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
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS gfx_overrides "
            "(gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL)"
        )
        conn.executemany(
            "INSERT INTO gfx_overrides VALUES (?, ?) "
            "ON CONFLICT(gfx_id) DO UPDATE SET item_id = excluded.item_id",
            rows,
        )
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
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT item_id, status, confidence FROM gfx_resource_mapping WHERE gfx_id = ?",
                    (gfx_id,),
                ).fetchone()
        except sqlite3.OperationalError:
            return None  # table not built yet
        if row is None or row[0] is None:
            return None
        return (int(row[0]), str(row[1]), float(row[2]))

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
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT o.item_id, r.name_en, r.name_fr FROM gfx_overrides o "
                    "LEFT JOIN resources r ON r.item_id = o.item_id WHERE o.gfx_id = ?",
                    (gfx_id,),
                ).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row is not None:
            return ResourceInfo(
                item_id=int(row[0]), name_en=row[1], name_fr=row[2],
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
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT o.item_id, r.name_en, r.name_fr FROM gfx_overrides o "
                    "LEFT JOIN resources r ON r.item_id = o.item_id WHERE o.gfx_id = ?",
                    (gfx_id,),
                ).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row is not None:
            return [
                ResourceInfo(
                    item_id=int(row[0]), name_en=row[1], name_fr=row[2],
                    match_score=1.0, verified=True, status="CONFIRMED", confidence=1.0,
                )
            ]
        try:
            with sqlite3.connect(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT c.item_id, c.share, r.name_en, r.name_fr "
                    "FROM gfx_resource_candidates c "
                    "LEFT JOIN resources r ON r.item_id = c.item_id "
                    "WHERE c.gfx_id = ? "
                    "ORDER BY (? * c.verified_count + c.maps) DESC, c.obs_count DESC, c.item_id",
                    (gfx_id, 3),
                ).fetchall()
        except sqlite3.OperationalError:
            rows = []
        return [
            ResourceInfo(
                item_id=int(r[0]), name_en=r[2], name_fr=r[3],
                match_score=float(r[1]), verified=False,
            )
            for r in rows
        ]

    def record_cell_resource(
        self, map_id: int, cell_id: int, gfx_id: int | None, item_id: int, source: str = "runtime"
    ) -> None:
        """Store what the bot confirmed in game: this cell holds this resource.

        A runtime/hand confirmation for a specific cell outranks every gfx-level guess.
        Idempotent: re-recording the same cell replaces its resource.
        """
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS cell_overrides ("
                "map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT,"
                "PRIMARY KEY (map_id, cell_id))"
            )
            conn.execute(
                "INSERT INTO cell_overrides VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(map_id, cell_id) DO UPDATE SET "
                "item_id = excluded.item_id, source = excluded.source",
                (map_id, cell_id, gfx_id, item_id, source),
            )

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
        except sqlite3.OperationalError:
            return None
        for item_id, name_en, name_fr in rows:
            for name in (name_en, name_fr):
                if name and re.search(rf"\b{re.escape(normalize_name(name))}\b", normalized_text):
                    return int(item_id)
        return None

    def cell_resource(self, map_id: int, cell_id: int) -> int | None:
        """The runtime-confirmed item_id for one cell, or ``None`` if unverified."""
        override = self._cell_override(map_id, cell_id)
        return override[0] if override is not None else None

    def _cell_override(self, map_id: int, cell_id: int) -> tuple[int, bool] | None:
        """The confirmed resource of one cell, or None."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT item_id FROM cell_overrides WHERE map_id = ? AND cell_id = ?",
                    (map_id, cell_id),
                ).fetchone()
        except sqlite3.OperationalError:
            return None
        return (int(row[0]), True) if row is not None else None

    def _resource_names(self, item_id: int) -> tuple[str | None, str | None]:
        try:
            with sqlite3.connect(self._db_path) as conn:
                row = conn.execute(
                    "SELECT name_en, name_fr FROM resources WHERE item_id = ?", (item_id,)
                ).fetchone()
        except sqlite3.OperationalError:
            return (None, None)
        return (row[0], row[1]) if row is not None else (None, None)
