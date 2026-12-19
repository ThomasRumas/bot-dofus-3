"""Tests for the statistical gfxId -> resource mapping (group mode)."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path

from bot_dofus_3.services.gfx_mapping import (
    _jaccard,
    assign_groups,
    build_mapping,
    correlate,
    export_mapping,
    load_dofus_maps,
    per_map_votes,
    report_csv,
    validate_against_dofus_maps,
)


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
    from bot_dofus_3.services.gfx_mapping import _expected, _observed

    observed = _observed(tmp_path / "db.sqlite")
    expected = _expected(tmp_path / "db.sqlite")
    subareas = sorted(set().union(*(d.keys() for d in observed.values())))
    ranked = correlate(observed, expected, subareas)
    # gfx 100's best match is item 500 (same sub-area, same count)
    assert ranked[100][0][0] == 500


def test_assign_groups_single_and_group() -> None:
    observed = {1: Counter({10: 5}), 2: Counter({20: 10})}
    expected = {500: Counter({10: 5}), 501: Counter({20: 6}), 502: Counter({20: 4})}
    subareas = [10, 20]
    ranked = correlate(observed, expected, subareas)
    groups = assign_groups(observed, expected, ranked)
    # gfx 1 is explained by a single resource
    assert groups[1][0] == (500,)
    # gfx 2 needs a group of two resources to cover its 10 nodes
    assert set(groups[2][0]) == {501, 502}


def test_per_map_votes_alignment(tmp_path: Path) -> None:
    make_db(tmp_path / "db.sqlite")
    dofus = {(1, 5, 5): Counter({500: 5, 501: 3})}
    votes = per_map_votes(tmp_path / "db.sqlite", dofus)
    assert votes[100][500] == 1
    assert votes[101][501] == 1


def test_build_mapping_end_to_end(tmp_path: Path) -> None:
    make_db(tmp_path / "db.sqlite")
    mapping = build_mapping(tmp_path / "db.sqlite")
    assert mapping[100].item_ids == (500,)
    assert mapping[100].confidence != "UNMATCHED"


def test_export_and_report(tmp_path: Path) -> None:
    make_db(tmp_path / "db.sqlite")
    mapping = build_mapping(tmp_path / "db.sqlite")
    rows = export_mapping(tmp_path / "db.sqlite", mapping)
    assert rows >= 2
    with sqlite3.connect(tmp_path / "db.sqlite") as conn:
        cells = conn.execute("SELECT COUNT(*) FROM map_resource").fetchone()[0]
        assert cells > 0
    report_path = tmp_path / "report.csv"
    assert report_csv(mapping, report_path) == len(mapping)
    assert report_path.exists()


def test_validate_against_dofus_maps(tmp_path: Path) -> None:
    make_db(tmp_path / "db.sqlite")
    harvest = tmp_path / "harvest.json"
    harvest.write_text(json.dumps({"1": [[5, 5, 500, 5, 0], [5, 5, 501, 3, 0]]}))
    result = validate_against_dofus_maps(tmp_path / "db.sqlite", harvest)
    assert result["shared_coordinates"] == 1
    assert result["aligned"] == 1
    assert result["alignment_rate"] == 1.0
