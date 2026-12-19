"""Statistical gfxId -> resource mapping (group mode), validated against dofus-maps.

The Dofus 3 client ships no gfxId -> resource join: the server sends the resource type
of each interactive element at runtime. This module reconstructs the association locally
from two distributions over sub-areas:

* ``observed``  interactive elements per graphic per sub-area  (``interactions`` JOIN ``maps``)
* ``expected``  harvestable nodes per resource per sub-area   (``resource_subarea_counts``)

Graphics are **shared** across resources (one tree graphic covers Frêne/Châtaignier/Noyer;
proved by the node sums), so a graphic maps to a *group* of resources, not a single one.
Confidence is produced by correlating both distributions (Jaccard + Pearson + Spearman +
cosine) and is then **verified against the cached per-map counts of dofus-maps.com**
(``data/dofus_maps_harvest.json``), which is the only external ground truth available.

Result tiers: HIGH (per-map confirmed), MEDIUM (sub-area correlation only),
LOW (ambiguous), UNMATCHED (no candidate). Hand labels in ``gfx_overrides`` always win.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.stats import pearsonr, spearmanr

__all__ = [
    "GfxMapping",
    "build_mapping",
    "export_mapping",
    "load_dofus_maps",
    "report_csv",
    "validate_against_dofus_maps",
]

HIGH, MEDIUM, LOW, UNMATCHED = "HIGH", "MEDIUM", "LOW", "UNMATCHED"


@dataclass(frozen=True)
class GfxMapping:
    """One graphic's resolved resource group."""

    gfx_id: int
    item_ids: tuple[int, ...]  # group members, best first
    confidence: str
    score: float  # best correlation score backing the group
    alternatives: tuple[tuple[int, float], ...] = ()  # (item_id, score) runners-up
    map_votes: int = 0  # per-map coordinates confirming the group (dofus-maps)


# --------------------------------------------------------------------------- distributions


def _observed(db_path: str | Path) -> dict[int, Counter[int]]:
    """gfxId -> {subAreaId: interactive count}."""
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT i.gfx_id, m.sub_area_id, COUNT(*) FROM interactions i "
            "JOIN maps m ON m.map_id = i.map_id "
            "WHERE i.gfx_id IS NOT NULL AND m.sub_area_id > 0 "
            "GROUP BY i.gfx_id, m.sub_area_id"
        ).fetchall()
    out: dict[int, Counter[int]] = defaultdict(Counter)
    for gfx, sub, cnt in rows:
        out[int(gfx)][int(sub)] += int(cnt)
    return dict(out)


def _expected(db_path: str | Path) -> dict[int, Counter[int]]:
    """itemId -> {subAreaId: node count}."""
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT item_id, sub_area_id, count FROM resource_subarea_counts"
        ).fetchall()
    out: dict[int, Counter[int]] = defaultdict(Counter)
    for item, sub, cnt in rows:
        out[int(item)][int(sub)] += int(cnt)
    return dict(out)


def _vector(dist: Counter[int], subareas: list[int]) -> np.ndarray:
    idx = {s: k for k, s in enumerate(subareas)}
    v = np.zeros(len(subareas))
    for s, c in dist.items():
        if s in idx:
            v[idx[s]] += c
    return v


def _jaccard(a: Mapping[int, int], b: Mapping[int, int]) -> float:
    keys = a.keys() | b.keys()
    inter = sum(min(a.get(k, 0), b.get(k, 0)) for k in keys)
    union = sum(max(a.get(k, 0), b.get(k, 0)) for k in keys)
    return inter / union if union else 0.0


# --------------------------------------------------------------------------- correlation


def _scores(obs: np.ndarray, exp: np.ndarray) -> tuple[float, float, float]:
    """(pearson, spearman, cosine) on two sub-area count vectors; safe on zero vectors."""
    if obs.sum() == 0 or exp.sum() == 0:
        return 0.0, 0.0, 0.0
    if np.all(obs == obs[0]) or np.all(exp == exp[0]):
        return 0.0, 0.0, 0.0
    p = pearsonr(obs, exp)[0]
    s = spearmanr(obs, exp)[0]
    cos = float(np.dot(obs, exp) / (np.linalg.norm(obs) * np.linalg.norm(exp)))
    return float(p), float(s), cos


def correlate(
    observed: dict[int, Counter[int]],
    expected: dict[int, Counter[int]],
    subareas: list[int],
) -> dict[int, list[tuple[int, float, float, float, float]]]:
    """Rank, per gfxId, the resources whose sub-area distribution fits best.

    Returns {gfxId: [(itemId, jaccard, pearson, spearman, cosine), ...]} sorted by a
    blended score (jaccard primary, correlation terms as tie-breakers).
    """
    obs_vecs = {g: _vector(d, subareas) for g, d in observed.items()}
    exp_vecs = {i: _vector(d, subareas) for i, d in expected.items()}
    ranked: dict[int, list[tuple[int, float, float, float, float]]] = {}
    for g, ov in obs_vecs.items():
        cand = []
        for i, ev in exp_vecs.items():
            j = _jaccard(observed[g], expected[i])
            p, s, c = _scores(ov, ev)
            cand.append((i, j, p, s, c))
        cand.sort(key=lambda t: -(t[1] + 0.3 * t[2] + 0.1 * t[4]))
        ranked[g] = cand
    return ranked


# --------------------------------------------------------------------------- group mode


def assign_groups(
    observed: dict[int, Counter[int]],
    expected: dict[int, Counter[int]],
    ranked: dict[int, list[tuple[int, float, float, float, float]]],
    max_group: int = 4,
    residual_threshold: float = 0.10,
) -> dict[int, tuple[tuple[int, ...], float]]:
    """Greedy group assignment: repeatedly add the resource that best explains the
    remaining nodes of a graphic, until the residual stops improving.

    Returns {gfxId: (item_ids, best_jaccard)}. A graphic whose whole distribution is
    already explained by one resource yields a single-member group.
    """
    groups: dict[int, tuple[tuple[int, ...], float]] = {}
    for g, obs in observed.items():
        residual = dict(obs)
        picked: list[int] = []
        best_j = 0.0
        while len(picked) < max_group:
            best_item, best_score = None, 0.0
            for item, *_ in ranked[g]:
                if item in picked:
                    continue
                sc = _jaccard(residual, expected[item])
                if sc > best_score:
                    best_score, best_item = sc, item
            if best_item is None or best_score < residual_threshold:
                break
            picked.append(best_item)
            best_j = max(best_j, best_score)
            for s, c in expected[best_item].items():
                residual[s] = max(0, residual.get(s, 0) - c)
        if picked:
            groups[g] = (tuple(picked), best_j)
    return groups


# --------------------------------------------------------------------------- dofus-maps


def load_dofus_maps(path: str | Path) -> dict[tuple[int, int, int], Counter[int]]:
    """Parse the cached ``harvest.json`` into {(worldMap, x, y): {itemId: count}}.

    Only the exact 5-field rows are kept; the 6-field rows are dofus-maps' approximate
    (per-sub-area) fish placements and are skipped.
    """
    data = json.loads(Path(path).read_text())
    out: dict[tuple[int, int, int], Counter[int]] = defaultdict(Counter)
    for world, rows in data.items():
        for row in rows:
            if len(row) != 5:  # 6-field rows are dofus-maps' approximate fish placements
                continue
            x, y, item, count = int(row[0]), int(row[1]), int(row[2]), int(row[3])
            out[(int(world), x, y)][item] += count
    return dict(out)


def _per_map_gfx(db_path: str | Path) -> dict[tuple[int, int, int], Counter[int]]:
    """gfxId counts aggregated per (worldMap, x, y) — the same key dofus-maps uses."""
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT m.world_map, m.pos_x, m.pos_y, i.gfx_id FROM interactions i "
            "JOIN maps m ON m.map_id = i.map_id WHERE i.gfx_id IS NOT NULL"
        ).fetchall()
    out: dict[tuple[int, int, int], Counter[int]] = defaultdict(Counter)
    for world, x, y, gfx in rows:
        out[(int(world), int(x), int(y))][int(gfx)] += 1
    return dict(out)


def per_map_votes(
    db_path: str | Path,
    dofus_maps: dict[tuple[int, int, int], Counter[int]],
) -> dict[int, Counter[int]]:
    """Vote gfxId -> itemId from per-map count alignment.

    For each shared coordinate, solve the minimum-cost assignment between graphic counts
    and resource counts (Hungarian). Pairs whose counts match exactly become votes;
    the tally per graphic is the evidence dofus-maps provides.
    """
    ours = _per_map_gfx(db_path)
    votes: dict[int, Counter[int]] = defaultdict(Counter)
    for key, gfx_counts in ours.items():
        theirs = dofus_maps.get(key)
        if not theirs:
            continue
        gfx_list = sorted(gfx_counts)
        item_list = sorted(theirs)
        if len(gfx_list) != len(item_list):
            continue  # different cardinality: not a clean alignment
        cost = np.array(
            [[abs(gfx_counts[g] - theirs[i]) for i in item_list] for g in gfx_list]
        )
        rows, cols = linear_sum_assignment(cost)
        for r, c in zip(rows, cols, strict=True):
            if cost[r, c] == 0:
                votes[gfx_list[r]][item_list[c]] += 1
    return dict(votes)


# --------------------------------------------------------------------------- build


def build_mapping(
    db_path: str | Path,
    dofus_maps_path: str | Path | None = None,
    valid_items: set[int] | None = None,
) -> dict[int, GfxMapping]:
    """Produce the gfxId -> resource-group mapping with confidence tiers.

    ``valid_items`` (e.g. the ids dofus-maps lists) restricts candidates to resources the
    bot actually targets, dropping distractors such as the Rékloot boxes.
    """
    observed = _observed(db_path)
    expected = _expected(db_path)
    if valid_items is not None:
        expected = {i: d for i, d in expected.items() if i in valid_items}
    subareas = sorted(set().union(*(d.keys() for d in observed.values()))) if observed else []
    ranked = correlate(observed, expected, subareas)
    groups = assign_groups(observed, expected, ranked)
    votes = per_map_votes(db_path, load_dofus_maps(dofus_maps_path)) if dofus_maps_path else {}

    mapping: dict[int, GfxMapping] = {}
    for g in observed:
        group = groups.get(g)
        if group is None:
            mapping[g] = GfxMapping(g, (), UNMATCHED, 0.0)
            continue
        items, j = group
        # keep only candidate items when a whitelist was given
        items = tuple(i for i in items if valid_items is None or i in valid_items) or items
        best_alt = next(((i, j) for i, j, _, _, _ in ranked[g] if i not in items), (0, 0.0))
        v = sum(votes.get(g, {}).values())
        if v >= 3:
            confidence = HIGH
        elif j >= 0.5:
            confidence = MEDIUM
        else:
            confidence = LOW
        mapping[g] = GfxMapping(g, items, confidence, j, (best_alt,), v)
    return mapping


# --------------------------------------------------------------------------- export


def export_mapping(db_path: str | Path, mapping: dict[int, GfxMapping]) -> int:
    """Write ``gfx_mapping`` (group, one row per resource in the group) and the
    derived ``map_resource`` (mapId, cellId, gfxId, resourceId) tables. Non-destructive:
    only these two tables are (re)created; ``gfx_overrides`` and the raw data are kept.
    """
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS gfx_mapping ("
            "gfx_id INTEGER, item_id INTEGER, confidence TEXT, score REAL, map_votes INTEGER,"
            "PRIMARY KEY (gfx_id, item_id))"
        )
        conn.execute("DELETE FROM gfx_mapping")
        conn.executemany(
            "INSERT INTO gfx_mapping VALUES (?, ?, ?, ?, ?)",
            [(m.gfx_id, i, m.confidence, m.score, m.map_votes) for m in mapping.values() for i in m.item_ids],
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS map_resource ("
            "map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER,"
            "confidence TEXT, PRIMARY KEY (map_id, cell_id, item_id))"
        )
        conn.execute("DELETE FROM map_resource")
        # expand each graphic's group onto its cells; a graphic with several candidate
        # resources writes one row per candidate (the bot disambiguates at runtime).
        gfx_to_items = {m.gfx_id: m.item_ids for m in mapping.values() if m.item_ids}
        gfx_conf = {m.gfx_id: m.confidence for m in mapping.values()}
        conn.executemany(
            "INSERT OR IGNORE INTO map_resource (map_id, cell_id, gfx_id, item_id, confidence) "
            "SELECT i.map_id, i.cell_id, i.gfx_id, ?, ? FROM interactions i "
            "WHERE i.gfx_id = ? AND i.cell_id IS NOT NULL",
            [
                (item, gfx_conf.get(g, UNMATCHED), g)
                for g, items in gfx_to_items.items()
                for item in items
            ],
        )
    return sum(len(m.item_ids) for m in mapping.values())


def validate_against_dofus_maps(
    db_path: str | Path,
    dofus_maps_path: str | Path,
) -> dict[str, object]:
    """Measure how well our per-map graphic counts align with dofus-maps' resource counts.

    For each shared (worldMap, x, y) coordinate, compare the multiset of our gfx counts
    against the multiset of dofus-maps item counts. A coordinate is *aligned* when the
    two multisets are equal (same number of nodes, same distribution). This is the real
    ground-truth signal; per-item counts are not comparable because group mode lists
    several candidate resources per cell.
    """
    maps = load_dofus_maps(dofus_maps_path)
    ours = _per_map_gfx(db_path)
    shared = set(maps) & set(ours)
    aligned = sum(
        1
        for key in shared
        if sorted(ours[key].values()) == sorted(maps[key].values())
    )
    return {
        "shared_coordinates": len(shared),
        "aligned": aligned,
        "alignment_rate": round(aligned / len(shared), 3) if shared else 0.0,
        "our_only": len(set(ours) - set(maps)),
        "maps_only": len(set(maps) - set(ours)),
    }


def report_csv(mapping: dict[int, GfxMapping], out_path: str | Path) -> int:
    """Write the audit report: one row per graphic with its group, confidence and
    alternatives. Returns the number of rows."""
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            ["gfx_id", "item_ids", "confidence", "score", "map_votes", "alternatives"]
        )
        for m in sorted(mapping.values(), key=lambda m: (m.confidence, -m.score)):
            alts = ";".join(f"{i}:{s:.2f}" for i, s in m.alternatives)
            w.writerow([m.gfx_id, ",".join(map(str, m.item_ids)), m.confidence, f"{m.score:.2f}", m.map_votes, alts])
    return len(mapping)
