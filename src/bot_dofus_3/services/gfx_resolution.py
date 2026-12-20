"""Global gfx_id -> resource_id resolution with persistent, provenance-tracked evidence.

The Dofus 3 client ships no gfxId -> resource join, so the association is reconstructed
from three evidence sources, in strength order:

1. ``runtime`` / ``hand`` — **exact** observations: the OCR'd harvest tooltip in game
   (``cell_overrides``) and hand labels (``gfx_overrides``).
2. ``dofus_maps`` — **inferred** per-map pairs: for every coordinate present in both
   datasets, the deduplicated graphic counts are matched against the Dofus Maps resource
   counts with the Hungarian algorithm; only pairs whose counts match exactly become
   observations. This is map-level evidence — no cell identity is claimed.
3. ``client_subarea`` — **aggregate** distribution correlation (client-internal
   ``resource_subarea_counts``); only the best-ranked resource per graphic is kept.
4. ``manual`` — **administrator decisions** (the mapping studio) stored in
   ``gfx_manual_associations``: validated pairs win as exact evidence, rejected
   candidates are excluded from the ranking, ambiguous decisions force AMBIGUOUS.
   Manual state is re-applied on every resolve, so it survives pipeline rebuilds,
   and every decision is kept in ``gfx_mapping_history``.

Every assertion is stored as an observation with its provenance (source, method, exact
flag, coordinate, sub-area). Candidates aggregate them globally per gfx — distinct maps
and subareas are weighted above raw observation counts — and the resolver turns
candidates into statused mappings, recording every contradiction as a conflict.

Reprocessing the same dataset is deterministic and idempotent: observations are a
rebuilt snapshot of the current evidence, the raw tables are never touched, and a
previously confirmed mapping is reconsidered automatically when new evidence appears.
"""

from __future__ import annotations

import contextlib
import csv
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from bot_dofus_3.services.gfx_mapping import _expected, _observed, correlate, load_dofus_maps

__all__ = [
    "AMBIGUOUS",
    "CANDIDATE",
    "CONFIRMED",
    "EXCEPTION",
    "PROBABLE",
    "UNKNOWN",
    "Candidate",
    "Resolved",
    "aggregate_candidates",
    "build_observations",
    "drop_legacy_tables",
    "ensure_manual_schema",
    "resolve",
    "resolve_report",
]

UNKNOWN, CANDIDATE, PROBABLE, CONFIRMED, AMBIGUOUS, EXCEPTION = (
    "UNKNOWN",
    "CANDIDATE",
    "PROBABLE",
    "CONFIRMED",
    "AMBIGUOUS",
    "EXCEPTION",
)

#: distinct map coordinates a candidate needs to reach PROBABLE (a single map is a fluke)
MIN_MAPS = 3
#: evidence weight of an exact (runtime/hand) observation versus one supporting map
VERIFY_WEIGHT = 3
#: the best candidate must beat the runner-up by this factor to be PROBABLE
MARGIN = 1.5

#: status order for reports (best first)
STATUS_ORDER = {CONFIRMED: 0, PROBABLE: 1, EXCEPTION: 2, AMBIGUOUS: 3, CANDIDATE: 4, UNKNOWN: 5}

#: admin decisions stored in ``gfx_manual_associations``
VALIDATED, REJECTED, AMBIGUOUS_DECISION = "VALIDATED", "REJECTED", "AMBIGUOUS"


@dataclass(frozen=True)
class Candidate:
    """One aggregated gfx -> resource candidate with its evidence counts."""

    gfx_id: int
    item_id: int
    obs_count: int
    maps: int  # distinct coordinates supporting (runtime + Dofus Maps)
    subzones: int  # distinct sub-areas (runtime evidence only)
    verified_count: int  # exact runtime/hand observations
    share: float  # observation share of this candidate within its gfx

    @property
    def score(self) -> int:
        """Evidence score: exact observations dominate, then distinct maps."""
        return VERIFY_WEIGHT * self.verified_count + self.maps


@dataclass(frozen=True)
class Resolved:
    """The accepted global mapping for one gfx_id."""

    gfx_id: int
    item_id: int | None
    status: str
    confidence: float
    source: str = "auto"  # 'auto' = resolver output, 'manual' = admin decision


# --------------------------------------------------------------------------- schema


def ensure_schema(db_path: str | Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS gfx_observations (
                source TEXT NOT NULL, coord TEXT NOT NULL, map_id INTEGER NOT NULL,
                cell_id INTEGER NOT NULL, gfx_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
                method TEXT NOT NULL, exact INTEGER NOT NULL, sub_area_id INTEGER NOT NULL,
                PRIMARY KEY (source, coord, cell_id, gfx_id, item_id));
            CREATE TABLE IF NOT EXISTS gfx_resource_candidates (
                gfx_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
                obs_count INTEGER NOT NULL, maps INTEGER NOT NULL, subzones INTEGER NOT NULL,
                verified_count INTEGER NOT NULL, share REAL NOT NULL,
                PRIMARY KEY (gfx_id, item_id));
            CREATE TABLE IF NOT EXISTS gfx_resource_mapping (
                gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL,
                confidence REAL NOT NULL, updated_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'auto');
            CREATE TABLE IF NOT EXISTS gfx_mapping_conflicts (
                map_id INTEGER NOT NULL, gfx_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
                reason TEXT NOT NULL, PRIMARY KEY (map_id, gfx_id, item_id, reason));
            """
        )
        # databases extracted before the manual-validation layer: add the column in place
        with contextlib.suppress(sqlite3.OperationalError):
            conn.execute(
                "ALTER TABLE gfx_resource_mapping ADD COLUMN source TEXT NOT NULL DEFAULT 'auto'"
            )


def ensure_manual_schema(db_path: str | Path) -> None:
    """The studio's manual-evidence tables: admin decisions and their full history."""
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS gfx_manual_associations (
                gfx_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
                decision TEXT NOT NULL,               -- VALIDATED / REJECTED / AMBIGUOUS
                confidence REAL NOT NULL DEFAULT 1.0,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                PRIMARY KEY (gfx_id, item_id));
            CREATE TABLE IF NOT EXISTS gfx_mapping_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gfx_id INTEGER NOT NULL, item_id INTEGER,
                event TEXT NOT NULL,                  -- validate / reject / ambiguous / remove
                old_item_id INTEGER, old_status TEXT, new_status TEXT,
                source TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL);
            """
        )


def _manual_by_gfx(db_path: str | Path) -> dict[int, list[tuple[int, str, float]]]:
    """Admin decisions per gfx: ``(item_id, decision, confidence)``; empty when no table."""
    with sqlite3.connect(db_path) as conn:
        try:
            rows = conn.execute(
                "SELECT gfx_id, item_id, decision, confidence FROM gfx_manual_associations"
            ).fetchall()
        except sqlite3.OperationalError:
            return {}
    out: dict[int, list[tuple[int, str, float]]] = defaultdict(list)
    for gfx, item, decision, confidence in rows:
        out[int(gfx)].append((int(item), str(decision), float(confidence)))
    return out


def drop_legacy_tables(db_path: str | Path) -> None:
    """Drop the superseded guess tables so only the new evidence model remains."""
    with sqlite3.connect(db_path) as conn:
        for table in ("gfx_resources", "cell_noise", "dofus_guess", "gfx_mapping", "map_resource"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")


# --------------------------------------------------------------------------- observations


def _coord(db_path: str | Path) -> dict[int, tuple[int, int, int]]:
    """map_id -> (world_map, pos_x, pos_y)."""
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT map_id, world_map, pos_x, pos_y FROM maps").fetchall()
    return {int(r[0]): (int(r[1]), int(r[2]), int(r[3])) for r in rows}


def _coord_key(world: int, x: int, y: int) -> str:
    return f"{world}:{x}:{y}"


def _theirs_by_coord(dofus_maps_path: str | Path) -> dict[str, Counter[int]]:
    """Dofus Maps counts keyed the same way as ours: ``"world:x:y"`` -> {itemId: count}."""
    return {
        _coord_key(world, x, y): counts
        for (world, x, y), counts in load_dofus_maps(dofus_maps_path).items()
    }


def _runtime_observations(db_path: str | Path) -> list[tuple]:
    """Exact observations from what the bot confirmed in game (cell_overrides)."""
    coords = _coord(db_path)
    with sqlite3.connect(db_path) as conn:
        try:
            rows = conn.execute(
                "SELECT map_id, cell_id, gfx_id, item_id, source FROM cell_overrides"
            ).fetchall()
            subs = {
                int(r[0]): int(r[1]) for r in conn.execute("SELECT map_id, sub_area_id FROM maps")
            }
        except sqlite3.OperationalError:
            return []
    out = []
    for map_id, cell_id, gfx_id, item_id, source in rows:
        if gfx_id is None or cell_id is None:
            continue  # cannot attribute an override to a graphic
        coord = coords.get(int(map_id))
        key = _coord_key(*coord) if coord else f"map:{map_id}"
        method = "runtime_ocr" if source == "runtime" else str(source)
        out.append(
            (
                "runtime",
                key,
                int(map_id),
                int(cell_id),
                int(gfx_id),
                int(item_id),
                method,
                1,
                subs.get(int(map_id), -1),
            )
        )
    return out


def _hand_observations(db_path: str | Path) -> list[tuple]:
    """Exact observations from hand labels (gfx_overrides)."""
    with sqlite3.connect(db_path) as conn:
        try:
            rows = conn.execute("SELECT gfx_id, item_id FROM gfx_overrides").fetchall()
        except sqlite3.OperationalError:
            return []
    return [("hand", "*", -1, -1, int(gfx), int(item), "hand_label", 1, -1) for gfx, item in rows]


def _deduped_gfx_by_coord(db_path: str | Path) -> dict[str, Counter[int]]:
    """coord -> gfx counts over distinct (cell, gfx) pairs — the key dofus-maps uses.

    Dungeon rooms share the entrance coordinate, so observations merge across the
    ``map_id``s of a coordinate; duplicate interaction rows are deduplicated.
    """
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT m.world_map, m.pos_x, m.pos_y, i.gfx_id, i.cell_id "
            "FROM interactions i JOIN maps m ON m.map_id = i.map_id "
            "WHERE i.gfx_id IS NOT NULL AND i.cell_id IS NOT NULL"
        ).fetchall()
    pairs: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for world, x, y, gfx, cell in rows:
        pairs[_coord_key(int(world), int(x), int(y))].add((int(gfx), int(cell)))
    out: dict[str, Counter[int]] = {}
    for key, pairset in pairs.items():
        counter: Counter[int] = Counter()
        for gfx, _cell in pairset:
            counter[gfx] += 1
        out[key] = counter
    return out


def _dofus_observations(
    db_path: str | Path,
    dofus_maps_path: str | Path,
    valid_items: set[int] | None,
) -> list[tuple]:
    """Inferred per-map pairs: Hungarian matching of graphic counts vs Dofus Maps counts.

    Only pairs whose counts match exactly become observations; the rest of the
    coordinate is reported as a ``count_mismatch`` conflict by the resolver.
    """
    theirs = _theirs_by_coord(dofus_maps_path)
    if valid_items is not None:
        theirs = {
            k: Counter({i: c for i, c in v.items() if i in valid_items}) for k, v in theirs.items()
        }
    ours = _deduped_gfx_by_coord(db_path)
    out: list[tuple] = []
    for key, gfx_counts in ours.items():
        item_counts = theirs.get(key)
        if not item_counts:
            continue
        gfx_list = sorted(gfx_counts)
        item_list = sorted(item_counts)
        cost = np.array(
            [[abs(gfx_counts[g] - item_counts[i]) for i in item_list] for g in gfx_list]
        )
        rows, cols = linear_sum_assignment(cost)
        for r, c in zip(rows, cols, strict=True):
            if cost[r, c] == 0:  # exact count match -> inferred association
                out.append(
                    (
                        "dofus_maps",
                        key,
                        -1,
                        -1,
                        gfx_list[r],
                        item_list[c],
                        "hungarian_counts",
                        0,
                        -1,
                    )
                )
    return out


def _subarea_observations(db_path: str | Path, valid_items: set[int] | None) -> list[tuple]:
    """Aggregate distribution evidence: the best-correlated resource per graphic."""
    observed = _observed(db_path)
    expected = _expected(db_path)
    if valid_items is not None:
        expected = {i: d for i, d in expected.items() if i in valid_items}
    if not observed:
        return []
    subareas = sorted(set().union(*(d.keys() for d in observed.values())))
    ranked = correlate(observed, expected, subareas)
    out = []
    for gfx, candidates in ranked.items():
        if not candidates:
            continue  # no expected distribution to correlate against
        item, jaccard = candidates[0][0], candidates[0][1]
        if jaccard > 0:
            out.append(("client_subarea", "*", -1, -1, gfx, item, "distribution", 0, -1))
    return out


def build_observations(
    db_path: str | Path,
    dofus_maps_path: str | Path | None = None,
    valid_items: set[int] | None = None,
) -> int:
    """Rebuild every observation (deterministic snapshot). Returns the total stored.

    The raw tables are never touched; runtime/hand evidence is re-derived from the
    override tables on every run, so reprocessing the same dataset never duplicates.
    """
    ensure_schema(db_path)
    rows: list[tuple] = []
    rows.extend(_runtime_observations(db_path))
    rows.extend(_hand_observations(db_path))
    if dofus_maps_path is not None:
        rows.extend(_dofus_observations(db_path, dofus_maps_path, valid_items))
    rows.extend(_subarea_observations(db_path, valid_items))
    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM gfx_observations")
        conn.executemany(
            "INSERT INTO gfx_observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", sorted(set(rows))
        )
    return len(rows)


# --------------------------------------------------------------------------- aggregation


def aggregate_candidates(db_path: str | Path) -> int:
    """Aggregate observations globally per (gfx, item). Returns the number of candidates."""
    ensure_schema(db_path)
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT gfx_id, item_id,
                   COUNT(*),
                   COUNT(DISTINCT CASE WHEN coord != '*' THEN coord END),
                   COUNT(DISTINCT CASE WHEN sub_area_id >= 0 THEN sub_area_id END),
                   SUM(CASE WHEN source IN ('runtime', 'hand') THEN 1 ELSE 0 END)
            FROM gfx_observations GROUP BY gfx_id, item_id
            """
        ).fetchall()
        totals = dict(
            conn.execute("SELECT gfx_id, COUNT(*) FROM gfx_observations GROUP BY gfx_id").fetchall()
        )
        conn.execute("DELETE FROM gfx_resource_candidates")
        conn.executemany(
            "INSERT INTO gfx_resource_candidates VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (gfx, item, obs, maps, subs, verified, obs / totals[gfx])
                for gfx, item, obs, maps, subs, verified in rows
            ],
        )
    return len(rows)


# --------------------------------------------------------------------------- resolution


def _candidates_by_gfx(db_path: str | Path) -> dict[int, list[Candidate]]:
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT gfx_id, item_id, obs_count, maps, subzones, verified_count, share "
            "FROM gfx_resource_candidates"
        ).fetchall()
    out: dict[int, list[Candidate]] = defaultdict(list)
    for gfx, item, obs, maps, subs, verified, share in rows:
        out[int(gfx)].append(
            Candidate(
                int(gfx), int(item), int(obs), int(maps), int(subs), int(verified), float(share)
            )
        )
    return out


def _resolve_gfx(gfx: int, ranked: list[Candidate]) -> tuple[Resolved, list[tuple]]:
    """Status rules over one gfx's ranked candidates; returns the mapping and conflicts."""
    best = ranked[0]
    second = ranked[1] if len(ranked) > 1 else None
    verified = [c for c in ranked if c.verified_count > 0]
    conflicts: list[tuple] = []

    if len(verified) > 1:
        status = AMBIGUOUS
        for c in verified[1:]:
            conflicts.append((-1, gfx, c.item_id, "runtime_disagreement"))
    elif best.verified_count > 0:
        # exact evidence wins, unless Dofus Maps strongly contradicts it elsewhere
        if second is not None and second.maps >= MIN_MAPS and best.maps < second.maps:
            status = AMBIGUOUS
            conflicts.append((-1, gfx, second.item_id, "dofus_runtime_mismatch"))
        else:
            status = CONFIRMED
    else:
        strong = [c for c in ranked if c.maps >= MIN_MAPS]
        if len(strong) >= 2:
            status = EXCEPTION  # two resources genuinely share this graphic
        elif best.maps >= MIN_MAPS and (second is None or best.score > MARGIN * second.score):
            status = PROBABLE
        elif second is not None and second.maps >= 1:
            status = AMBIGUOUS  # close call between two candidates
        else:
            status = CANDIDATE

    confidence = 1.0 if status == CONFIRMED else best.share
    return Resolved(gfx, best.item_id, status, confidence), conflicts


def resolve(
    db_path: str | Path,
    dofus_maps_path: str | Path | None = None,
) -> dict[int, Resolved]:
    """Resolve every gfx into a statused mapping and rebuild the conflict table.

    ``dofus_maps_path`` enables the per-coordinate ``count_mismatch`` conflicts;
    without it those are skipped (the other conflict kinds still apply).
    """
    ensure_schema(db_path)
    by_gfx = _candidates_by_gfx(db_path)
    manual = _manual_by_gfx(db_path)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    mapping: dict[int, Resolved] = {}
    conflicts: list[tuple] = []

    for gfx, candidates in by_gfx.items():
        decisions = manual.get(gfx, [])
        rejected = {item for item, dec, _ in decisions if dec == REJECTED}
        validated = [(item, conf) for item, dec, conf in decisions if dec == VALIDATED]
        ambiguous = any(dec == AMBIGUOUS_DECISION for _, dec, _ in decisions)

        ranked = sorted(
            (c for c in candidates if c.item_id not in rejected),
            key=lambda c: (-c.score, -c.obs_count, c.item_id),
        )
        if ranked:
            resolved, gfx_conflicts = _resolve_gfx(gfx, ranked)
        else:
            resolved, gfx_conflicts = Resolved(gfx, None, UNKNOWN, 0.0), []
        conflicts.extend(gfx_conflicts)
        # Runner-up candidates that disagree with the accepted mapping for this gfx
        for c in ranked[1:]:
            conflicts.append((-1, gfx, c.item_id, "disagrees_mapping"))

        # Manual decisions outrank the automatic resolution; a contradiction with the
        # automatic mapping is recorded, never silently dropped.
        if validated:
            if resolved.item_id is not None and resolved.item_id not in {i for i, _ in validated}:
                conflicts.append((-1, gfx, resolved.item_id, "manual_superseded"))
            item, confidence = max(validated, key=lambda e: (e[1], -e[0]))
            status = AMBIGUOUS if ambiguous else CONFIRMED
            resolved = Resolved(gfx, item, status, confidence, source="manual")
        elif ambiguous:
            if resolved.item_id is not None:
                conflicts.append((-1, gfx, resolved.item_id, "manual_ambiguous"))
            resolved = Resolved(
                gfx, resolved.item_id, AMBIGUOUS, resolved.confidence, source="manual"
            )
        mapping[gfx] = resolved

    # graphics present in the client data but without any evidence stay UNKNOWN
    with sqlite3.connect(db_path) as conn:
        for (gfx,) in conn.execute(
            "SELECT DISTINCT gfx_id FROM interactions WHERE gfx_id IS NOT NULL"
        ):
            mapping.setdefault(int(gfx), Resolved(int(gfx), None, UNKNOWN, 0.0))

    # runtime overrides that contradict the resolved mapping
    with sqlite3.connect(db_path) as conn:
        try:
            overrides = conn.execute(
                "SELECT map_id, gfx_id, item_id FROM cell_overrides WHERE gfx_id IS NOT NULL"
            ).fetchall()
        except sqlite3.OperationalError:
            overrides = []
    for map_id, gfx, item in overrides:
        resolved = mapping.get(int(gfx))
        if resolved is not None and resolved.item_id is not None and resolved.item_id != int(item):
            conflicts.append((int(map_id), int(gfx), resolved.item_id, "runtime_disagrees"))

    # coordinates whose graphic counts do not match Dofus Maps
    ours = _deduped_gfx_by_coord(db_path)
    theirs = _theirs_by_coord(dofus_maps_path) if dofus_maps_path is not None else {}
    for key, gfx_counts in ours.items():
        item_counts = theirs.get(key)
        if item_counts is None:
            continue
        if sorted(gfx_counts.values()) != sorted(item_counts.values()):
            conflicts.append((-1, -1, -1, f"count_mismatch coord={key}"))

    with sqlite3.connect(db_path) as conn:
        conn.execute("DELETE FROM gfx_mapping_conflicts")
        conn.executemany(
            "INSERT OR IGNORE INTO gfx_mapping_conflicts VALUES (?, ?, ?, ?)",
            sorted(set(conflicts)),
        )
        conn.execute("DELETE FROM gfx_resource_mapping")
        conn.executemany(
            "INSERT INTO gfx_resource_mapping VALUES (?, ?, ?, ?, ?, ?)",
            [
                (r.gfx_id, r.item_id, r.status, r.confidence, now, r.source)
                for r in sorted(mapping.values(), key=lambda r: r.gfx_id)
            ],
        )
    return mapping


# --------------------------------------------------------------------------- reporting


def resolve_report(
    db_path: str | Path,
    out_csv: str | Path,
    dofus_maps_path: str | Path | None = None,
    conflicts_csv: str | Path | None = None,
) -> dict[str, int]:
    """Resolve, write the mapping/conflict CSVs and return the summary totals."""
    mapping = resolve(db_path, dofus_maps_path)
    by_status: Counter[str] = Counter(r.status for r in mapping.values())
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "gfx_id",
                "item_id",
                "status",
                "confidence",
                "obs_count",
                "maps",
                "subzones",
                "verified_count",
                "share",
            ]
        )
        with sqlite3.connect(db_path) as conn:
            stats = {
                (int(g), int(i)): (obs, maps, subs, verified, share)
                for g, i, obs, maps, subs, verified, share in conn.execute(
                    "SELECT gfx_id, item_id, obs_count, maps, subzones, verified_count, share "
                    "FROM gfx_resource_candidates"
                )
            }
        for r in sorted(
            mapping.values(), key=lambda r: (STATUS_ORDER[r.status], -r.confidence, r.gfx_id)
        ):
            obs, maps, subs, verified, share = stats.get((r.gfx_id, r.item_id), (0, 0, 0, 0, 0.0))
            w.writerow(
                [
                    r.gfx_id,
                    r.item_id if r.item_id is not None else "",
                    r.status,
                    f"{r.confidence:.2f}",
                    obs if r.item_id is not None else 0,
                    maps if r.item_id is not None else 0,
                    subs if r.item_id is not None else 0,
                    verified if r.item_id is not None else 0,
                    f"{share:.2f}" if r.item_id is not None else "",
                ]
            )
    if conflicts_csv is not None:
        with open(conflicts_csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["map_id", "gfx_id", "item_id", "reason"])
            with sqlite3.connect(db_path) as conn:
                for row in conn.execute(
                    "SELECT map_id, gfx_id, item_id, reason FROM gfx_mapping_conflicts ORDER BY reason, gfx_id"
                ):
                    w.writerow(row)

    ours = _deduped_gfx_by_coord(db_path)
    theirs = _theirs_by_coord(dofus_maps_path) if dofus_maps_path else {}
    shared = set(ours) & set(theirs)
    aligned = sum(1 for k in shared if sorted(ours[k].values()) == sorted(theirs[k].values()))
    with sqlite3.connect(db_path) as conn:
        interactions = conn.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT map_id, cell_id, gfx_id FROM interactions "
            "WHERE gfx_id IS NOT NULL AND cell_id IS NOT NULL)"
        ).fetchone()[0]
        observations = conn.execute("SELECT COUNT(*) FROM gfx_observations").fetchone()[0]
        conflicts = conn.execute("SELECT COUNT(*) FROM gfx_mapping_conflicts").fetchone()[0]
    return {
        "observations": observations,
        "interactions_analyzed": interactions,
        "unique_gfx": len(mapping),
        "unique_resources": len({r.item_id for r in mapping.values() if r.item_id is not None}),
        "confirmed": by_status.get(CONFIRMED, 0),
        "probable": by_status.get(PROBABLE, 0),
        "exception": by_status.get(EXCEPTION, 0),
        "ambiguous": by_status.get(AMBIGUOUS, 0),
        "candidate": by_status.get(CANDIDATE, 0),
        "unknown": by_status.get(UNKNOWN, 0),
        "conflicts": conflicts,
        "maps_compared": len(shared),
        "maps_aligned": aligned,
        "maps_our_only": len(set(ours) - set(theirs)),
        "maps_maps_only": len(set(theirs) - set(ours)),
    }
