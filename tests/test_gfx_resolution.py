"""Tests for the global gfxId -> resource resolution engine."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from bot_dofus_3.services.gfx_resolution import (
    AMBIGUOUS,
    CANDIDATE,
    CONFIRMED,
    EXCEPTION,
    PROBABLE,
    UNKNOWN,
    aggregate_candidates,
    build_observations,
    resolve,
    resolve_report,
)


def make_db(path: Path, maps: list[tuple], interactions: list[tuple]) -> None:
    """Tiny fixture mirroring the extractor's schema."""
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE resource_subarea_counts (item_id INTEGER, sub_area_id INTEGER, count INTEGER);
            """
        )
        conn.executemany("INSERT INTO maps VALUES (?, ?, ?, ?, ?)", maps)
        conn.executemany("INSERT INTO interactions VALUES (?, ?, ?, ?, ?)", interactions)


def write_dofus(path: Path, rows: list[list[object]]) -> None:
    path.write_text(json.dumps({"1": rows}), encoding="utf-8")


def test_runtime_confirmation_is_confirmed(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 100)])
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id))"
        )
        conn.execute("INSERT INTO cell_overrides VALUES (10, 1, 100, 500, 'runtime')")

    build_observations(path)
    aggregate_candidates(path)
    mapping = resolve(path)
    r = mapping[100]
    assert (r.gfx_id, r.item_id, r.status, r.confidence) == (100, 500, CONFIRMED, 1.0)


def test_hungarian_inference_is_probable(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(
        path,
        [(10, 1, 5, 5, 1), (11, 1, 6, 6, 2), (12, 1, 7, 7, 3)],
        [(10, 1, 1, 1, 100), (11, 1, 1, 1, 100), (12, 1, 1, 1, 100)],
    )
    write_dofus(tmp_path / "harvest.json", [[5, 5, 500, 1, 0], [6, 6, 500, 1, 0], [7, 7, 500, 1, 0]])

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].item_id == 500
    assert mapping[100].status == PROBABLE
    assert mapping[100].confidence == 1.0  # only candidate -> full share


def test_shared_graphic_is_exception(tmp_path: Path) -> None:
    # One graphic strongly associated with two different resources across maps:
    # a genuine shared-graphic case, reported as EXCEPTION instead of forced.
    path = tmp_path / "db.sqlite"
    make_db(
        path,
        [(i, 1, 4 + i, 4 + i, i) for i in range(10, 16)],
        [(i, 1, 1, 1, 100) for i in range(10, 16)],
    )
    write_dofus(
        tmp_path / "harvest.json",
        [
            [14, 14, 500, 1, 0], [15, 15, 500, 1, 0], [16, 16, 500, 1, 0],
            [17, 17, 501, 1, 0], [18, 18, 501, 1, 0], [19, 19, 501, 1, 0],
        ],
    )

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].status == EXCEPTION


def test_close_candidates_are_ambiguous(tmp_path: Path) -> None:
    # gfx 100 is paired with 500 on two coordinates and with 501 on two others:
    # neither candidate wins by the margin -> AMBIGUOUS, contradiction recorded.
    path = tmp_path / "db.sqlite"
    make_db(
        path,
        [(10, 1, 5, 5, 1), (11, 1, 6, 6, 2), (12, 1, 7, 7, 3), (13, 1, 8, 8, 4)],
        [
            (10, 1, 1, 1, 100),
            (11, 1, 1, 1, 100), (11, 1, 2, 2, 100), (11, 1, 3, 3, 101),
            (12, 1, 1, 1, 100), (12, 1, 2, 2, 100), (12, 1, 3, 3, 101),
            (13, 1, 1, 1, 100),
        ],
    )
    write_dofus(
        tmp_path / "harvest.json",
        [
            [5, 5, 500, 1, 0],
            [6, 6, 500, 1, 0], [6, 6, 501, 2, 0],
            [7, 7, 500, 1, 0], [7, 7, 501, 2, 0],
            [8, 8, 500, 1, 0],
        ],
    )

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].status == AMBIGUOUS
    with sqlite3.connect(path) as conn:
        reasons = {r[0] for r in conn.execute("SELECT reason FROM gfx_mapping_conflicts")}
    assert "disagrees_mapping" in reasons


def test_runtime_disagreement_is_ambiguous(tmp_path: Path) -> None:
    # The bot saw two different resources on the same graphic in game.
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1), (11, 1, 6, 6, 2)], [(10, 1, 1, 1, 100), (11, 1, 1, 1, 100)])
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id))"
        )
        conn.execute("INSERT INTO cell_overrides VALUES (10, 1, 100, 500, 'runtime')")
        conn.execute("INSERT INTO cell_overrides VALUES (11, 1, 100, 501, 'runtime')")

    build_observations(path)
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].status == AMBIGUOUS
    with sqlite3.connect(path) as conn:
        reasons = {r[0] for r in conn.execute("SELECT reason FROM gfx_mapping_conflicts")}
    assert "runtime_disagreement" in reasons


def test_dofus_contradiction_downgrades_runtime(tmp_path: Path) -> None:
    # Runtime says 501 on one coordinate; Dofus Maps says 500 on three: the exact
    # evidence is contradicted elsewhere -> AMBIGUOUS with a recorded mismatch.
    path = tmp_path / "db.sqlite"
    make_db(
        path,
        [(10, 1, 5, 5, 1), (11, 1, 6, 6, 2), (12, 1, 7, 7, 3), (13, 1, 8, 8, 4)],
        [(10, 1, 1, 1, 100), (11, 1, 1, 1, 100), (12, 1, 1, 1, 100), (13, 1, 1, 1, 100)],
    )
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id))"
        )
        conn.execute("INSERT INTO cell_overrides VALUES (10, 1, 100, 501, 'runtime')")
    write_dofus(tmp_path / "harvest.json", [[6, 6, 500, 1, 0], [7, 7, 500, 1, 0], [8, 8, 500, 1, 0]])

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].status == AMBIGUOUS
    with sqlite3.connect(path) as conn:
        rows = conn.execute(
            "SELECT map_id, gfx_id, item_id, reason FROM gfx_mapping_conflicts"
        ).fetchall()
    assert (-1, 100, 500, "dofus_runtime_mismatch") in rows


def test_runtime_override_contradicting_mapping_is_reported(tmp_path: Path) -> None:
    # Strong Dofus evidence (5 coordinates) beats a single runtime observation,
    # so the mapping item differs from the override -> runtime_disagrees conflict.
    path = tmp_path / "db.sqlite"
    maps = [(i, 1, 4 + i, 4 + i, i) for i in range(10, 15)]
    interactions = [(i, 1, 1, 1, 100) for i in range(10, 15)]
    make_db(path, maps, interactions)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id))"
        )
        conn.execute("INSERT INTO cell_overrides VALUES (10, 1, 100, 500, 'runtime')")
    write_dofus(tmp_path / "harvest.json", [[14, 14, 501, 1, 0], [15, 15, 501, 1, 0], [16, 16, 501, 1, 0], [17, 17, 501, 1, 0], [18, 18, 501, 1, 0]])

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].item_id == 501  # strong Dofus evidence wins the mapping
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT map_id, gfx_id, item_id, reason FROM gfx_mapping_conflicts").fetchall()
    assert (10, 100, 501, "runtime_disagrees") in rows


def test_unknown_without_evidence(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 999)])
    build_observations(path)
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[999].status == UNKNOWN
    assert mapping[999].item_id is None


def test_distribution_only_is_candidate(tmp_path: Path) -> None:
    # Client-internal sub-area correlation only: no map-level or exact evidence.
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 100), (10, 1, 2, 2, 100)])
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO resource_subarea_counts VALUES (500, 1, 2)")

    build_observations(path)
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].item_id == 500
    assert mapping[100].status == CANDIDATE


def test_hand_label_is_confirmed(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 650)])
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE gfx_overrides (gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL)")
        conn.execute("INSERT INTO gfx_overrides VALUES (650, 500)")

    build_observations(path)
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[650].status == CONFIRMED
    assert mapping[650].confidence == 1.0


def test_valid_items_drop_distractors(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 100)])
    write_dofus(tmp_path / "harvest.json", [[5, 5, 500, 1, 0], [5, 5, 999, 1, 0]])

    build_observations(path, tmp_path / "harvest.json", valid_items={500})
    aggregate_candidates(path)
    mapping = resolve(path)
    assert mapping[100].item_id == 500
    with sqlite3.connect(path) as conn:
        items = {r[0] for r in conn.execute("SELECT item_id FROM gfx_resource_candidates")}
    assert 999 not in items


def test_count_mismatch_is_recorded(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 100), (10, 1, 2, 2, 100)])
    write_dofus(tmp_path / "harvest.json", [[5, 5, 500, 1, 0]])  # we see 2, they list 1

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    resolve(path, tmp_path / "harvest.json")
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT reason FROM gfx_mapping_conflicts").fetchall()
    assert any(r[0].startswith("count_mismatch coord=1:5:5") for r in rows)


def test_raw_data_is_never_touched(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(path, [(10, 1, 5, 5, 1)], [(10, 1, 1, 1, 100)])
    build_observations(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0] == 1


def test_double_build_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(
        path,
        [(10, 1, 5, 5, 1), (11, 1, 6, 6, 2), (12, 1, 7, 7, 3)],
        [(10, 1, 1, 1, 100), (11, 1, 1, 1, 100), (12, 1, 1, 1, 100)],
    )
    write_dofus(tmp_path / "harvest.json", [[5, 5, 500, 1, 0], [6, 6, 500, 1, 0], [7, 7, 500, 1, 0]])

    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    first = resolve(path, tmp_path / "harvest.json")
    build_observations(path, tmp_path / "harvest.json")
    aggregate_candidates(path)
    second = resolve(path, tmp_path / "harvest.json")

    with sqlite3.connect(path) as conn:
        obs = conn.execute("SELECT COUNT(*) FROM gfx_observations").fetchone()[0]
    assert obs == 3  # one observation per coordinate, no duplicates
    assert {g: (r.item_id, r.status) for g, r in first.items()} == {
        g: (r.item_id, r.status) for g, r in second.items()
    }


def test_resolve_report_writes_csvs_and_totals(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    make_db(
        path,
        [(10, 1, 5, 5, 1), (11, 1, 6, 6, 2), (12, 1, 7, 7, 3)],
        [(10, 1, 1, 1, 100), (11, 1, 1, 1, 100), (12, 1, 1, 1, 100)],
    )
    write_dofus(tmp_path / "harvest.json", [[5, 5, 500, 1, 0], [6, 6, 500, 1, 0], [7, 7, 500, 1, 0]])

    report = tmp_path / "report.csv"
    conflicts = tmp_path / "conflicts.csv"
    summary = resolve_report(path, report, tmp_path / "harvest.json", conflicts)

    assert summary["confirmed"] + summary["probable"] + summary["unknown"] == 1
    assert summary["maps_compared"] == 3
    assert summary["maps_aligned"] == 3
    assert report.exists() and conflicts.exists()
    assert report.read_text().splitlines()[0].startswith("gfx_id,item_id,status")
