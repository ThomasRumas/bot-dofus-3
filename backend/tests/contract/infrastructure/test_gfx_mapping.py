"""Tests for the distribution primitives used by the gfx resolution engine."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path

from bot_dofus_3.infrastructure.gfx_mapping import _jaccard, correlate, load_dofus_maps


def make_db(path: Path) -> None:
    """Tiny fixture mirroring the extractor's schema, plus resource_subarea_counts."""
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resource_subarea_counts (item_id INTEGER, sub_area_id INTEGER, count INTEGER);
            """
        )
        # two maps at the same coordinate, one sub-area each
        conn.executemany(
            "INSERT INTO maps VALUES (?, ?, ?, ?, ?)",
            [(1, 1, 5, 5, 10), (2, 1, 5, 5, 20)],
        )
        # gfx 100: 5 nodes in sub-area 10 ; gfx 101: 3 nodes in sub-area 20
        conn.executemany(
            "INSERT INTO interactions VALUES (?, ?, ?, ?, ?)",
            [(1, 1, 1, 1, 100)] * 5 + [(2, 1, 2, 2, 101)] * 3,
        )
        # expected: item 500 has 5 nodes in sub-area 10 ; item 501 has 3 in sub-area 20
        conn.executemany(
            "INSERT INTO resource_subarea_counts VALUES (?, ?, ?)",
            [(500, 10, 5), (501, 20, 3)],
        )


def test_jaccard_identical_and_disjoint() -> None:
    a: Counter[int] = Counter({1: 5, 2: 3})
    assert _jaccard(a, Counter({1: 5, 2: 3})) == 1.0
    assert _jaccard(a, Counter({9: 4})) == 0.0
    assert _jaccard(Counter(), Counter()) == 0.0


def test_load_dofus_maps_parses_exact_rows(tmp_path: Path) -> None:
    payload = {"1": [[5, 5, 500, 5, 0], [5, 5, 501, 3, 0], [5, 5, 999, 1, 0, 10]]}
    path = tmp_path / "harvest.json"
    path.write_text(json.dumps(payload))
    maps = load_dofus_maps(path)
    # the 6-field (approximate) row is skipped
    assert maps[(1, 5, 5)] == Counter({500: 5, 501: 3})


def test_correlate_ranks_best_resource(tmp_path: Path) -> None:
    make_db(tmp_path / "db.sqlite")
    from bot_dofus_3.infrastructure.gfx_mapping import _expected, _observed

    observed = _observed(tmp_path / "db.sqlite")
    expected = _expected(tmp_path / "db.sqlite")
    subareas = sorted(set().union(*(d.keys() for d in observed.values())))
    ranked = correlate(observed, expected, subareas)
    # gfx 100's best match is item 500 (same sub-area, same count)
    assert ranked[100][0][0] == 500
