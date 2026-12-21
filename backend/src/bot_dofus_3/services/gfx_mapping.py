"""Distribution primitives for the gfxId -> resource resolution.

The Dofus 3 client ships no gfxId -> resource join. This module provides the two
distribution views the resolver (:mod:`gfx_resolution`) aggregates evidence from:

* ``observed``  interactive elements per graphic per sub-area  (``interactions`` JOIN ``maps``)
* ``expected``  harvestable nodes per resource per sub-area   (``resource_subarea_counts``)

Graphics are **shared** across resources (one tree graphic covers Frêne/Châtaignier/Noyer),
so a graphic correlates with a *distribution*, not necessarily a single resource — the
resolver keeps that ambiguity explicit instead of collapsing it here.

Also parses the cached dofus-maps.com per-map resource counts
(``data/dofus_maps_harvest.json``), the only external ground truth available.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path

import numpy as np
from scipy.stats import pearsonr, spearmanr

__all__ = ["correlate", "load_dofus_maps"]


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
