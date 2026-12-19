"""Tests for the map resource lookup service, gfxId -> resource matching and labels."""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import pytest

from bot_dofus_3.services.map_resources import (
    ResourceDatabase,
    apply_gfx_overrides,
    build_gfx_worklist,
)


def make_db(path: Path) -> None:
    """Build a tiny fixture sqlite mirroring the extractor's schema."""
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE farm_cells (map_id INTEGER, cell_id INTEGER);
            """
        )
        conn.executemany(
            "INSERT INTO maps VALUES (?, ?, ?, ?, ?)",
            [
                (10, 1, 9, 6, 3),  # world 1, (9,6)
                (11, 1, 9, 6, 4),  # same coords, different sub-area -> ambiguity
                (12, 2, 9, 6, 5),  # same coords, different world_map
                (13, 1, 0, 0, 6),  # instance-style (0,0)
            ],
        )
        conn.executemany(
            "INSERT INTO interactions VALUES (?, ?, ?, ?, ?)",
            [
                (10, 1, 0, 100, 650),
                (10, 1, 42, 101, 662),
                (10, 1, None, 102, 700),  # no cell -> skipped
                (11, 1, 7, 103, 660),
                (12, 2, 3, 104, 661),
                (13, 1, 5, 105, 650),
            ],
        )


@pytest.fixture
def db(tmp_path: Path) -> ResourceDatabase:
    path = tmp_path / "map_resources.sqlite"
    make_db(path)
    return ResourceDatabase(path)


def test_returns_cells_for_coordinate(db: ResourceDatabase) -> None:
    cells = db.get_map_resources(9, 6, world_map=1)
    # map 10 contributes cells 0 and 42; map 11 (same coords, world 1) contributes 7
    assert sorted((c.map_id, c.cell_id) for c in cells) == [(10, 0), (10, 42), (11, 7)]


def test_skips_null_cell(db: ResourceDatabase) -> None:
    cells = db.get_map_resources(9, 6, world_map=1)
    assert all(c.cell_id is not None for c in cells)


def test_cells_carry_gfx_id(db: ResourceDatabase) -> None:
    cells = db.get_map_resources(9, 6, world_map=1)
    # map 10 cell 0 -> gfx 650, cell 42 -> gfx 662, map 11 cell 7 -> gfx 660
    by_cell = {(c.map_id, c.cell_id): c.gfx_id for c in cells}
    assert by_cell[(10, 0)] == 650
    assert by_cell[(10, 42)] == 662
    assert by_cell[(11, 7)] == 660


def test_world_map_filters(db: ResourceDatabase) -> None:
    cells = db.get_map_resources(9, 6, world_map=2)
    assert [(c.map_id, c.cell_id) for c in cells] == [(12, 3)]


def test_no_world_map_returns_all_matching(db: ResourceDatabase) -> None:
    cells = db.get_map_resources(9, 6)
    assert {c.map_id for c in cells} == {10, 11, 12}


def test_unknown_coordinate_is_empty(db: ResourceDatabase) -> None:
    assert db.get_map_resources(999, 999) == []


def test_count_at(db: ResourceDatabase) -> None:
    assert db.count_at(9, 6, world_map=1) == 3  # cells 0, 42 (map 10) + 7 (map 11)
    assert db.count_at(999, 999) == 0


# --- ResourceDatabase.get_resource ---


def make_resource_db(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE gfx_resource_mapping (gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL);
            """
        )
        conn.execute("INSERT INTO resources VALUES (303, 'Ash Wood', 'Bois de Frêne')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (650, 303, 'PROBABLE', 0.97, 'now')")


def test_get_resource_returns_names(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_resource_db(path)
    db = ResourceDatabase(path)
    info = db.get_resource(650)
    assert info is not None
    assert info.item_id == 303
    assert info.name_en == "Ash Wood"
    assert info.name_fr == "Bois de Frêne"
    assert info.match_score == pytest.approx(0.97)


def test_get_resource_unknown_gfx_is_none(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_resource_db(path)
    assert ResourceDatabase(path).get_resource(999) is None


def test_get_resource_without_built_table_is_none(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript("CREATE TABLE maps (map_id INTEGER PRIMARY KEY);")
    assert ResourceDatabase(path).get_resource(650) is None


# --- hand labels (gfx_overrides) + the worklist CSV they come from ---


def make_label_db(path: Path) -> None:
    """maps 10/11 hold gfx 1 (two nodes) and gfx 2 (one node); both are guessed by the matcher."""
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resource_subarea_counts (item_id INTEGER, sub_area_id INTEGER, count INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE gfx_resource_mapping (gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL);
            """
        )
        conn.executemany(
            "INSERT INTO gfx_resource_mapping VALUES (?, ?, ?, ?, ?)",
            [(1, 100, 'PROBABLE', 0.9, 'now'), (2, 200, 'PROBABLE', 0.5, 'now')],
        )
        conn.executemany(
            "INSERT INTO maps VALUES (?, ?, ?, ?, ?)", [(10, 1, 9, 6, 1), (11, 1, 9, 6, 2)]
        )
        conn.executemany(
            "INSERT INTO interactions VALUES (?, ?, ?, ?, ?)",
            [(10, 1, 0, 1, 1), (10, 1, 4, 2, 1), (11, 1, 7, 3, 2)],
        )
        conn.executemany(
            "INSERT INTO resource_subarea_counts VALUES (?, ?, ?)", [(100, 1, 2), (200, 2, 1)]
        )
        conn.executemany(
            "INSERT INTO resources VALUES (?, ?, ?)",
            [(100, "Wheat", "Blé"), (200, "Ash Wood", "Bois de Frêne")],
        )


def test_worklist_lists_every_gfx_with_a_guess(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_label_db(path)
    csv_path = tmp_path / "labels.csv"
    assert build_gfx_worklist(path, csv_path) == 2
    with open(csv_path, newline="") as f:
        rows = list(csv.DictReader(f))
    assert sorted(int(r["gfx_id"]) for r in rows) == [1, 2]
    guess = {int(r["gfx_id"]): r for r in rows}
    assert guess[1]["guess_item_id"] == "100"
    assert guess[1]["guess_name"] == "Blé"
    assert guess[1]["nodes"] == "2" and guess[1]["label_item_id"] == ""


def test_overrides_win_over_the_match_and_add_nothing_for_unlabelled(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_label_db(path)
    csv_path = tmp_path / "labels.csv"
    build_gfx_worklist(path, csv_path)
    with open(csv_path, "w", newline="") as f:
        f.write("gfx_id,nodes,sub_areas,guess_item_id,guess_name,guess_score,label_item_id\n")
        f.write("1,2,1,100,Blé,1.00,\n")  # left to the matcher
        f.write("2,1,1,200,Bois de Frêne,0.33,100\n")  # hand-corrected

    db = ResourceDatabase(path)
    assert apply_gfx_overrides(path, csv_path) == 1

    guessed = db.get_resource(1)
    assert guessed is not None and guessed.item_id == 100 and not guessed.verified
    labelled = db.get_resource(2)
    assert labelled is not None and labelled.item_id == 100 and labelled.verified
    assert labelled.name_fr == "Blé"
    assert db.get_resource(None) is None


def test_summary_groups_resource_per_cell(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_label_db(path)
    summary = ResourceDatabase(path).get_resource_summary(9, 6, world_map=1)
    assert [(s.item_id, s.cells) for s in summary] == [(100, (0, 4)), (200, (7,))]
    assert summary[0].name_fr == "Blé"


def test_page_download_csv_is_accepted(tmp_path: Path) -> None:
    """The labels page writes gfx_id,item_id (no label_item_id column)."""
    path = tmp_path / "m.sqlite"
    make_label_db(path)
    labels = tmp_path / "gfx_labels.csv"
    labels.write_text("gfx_id,item_id\n1,200\n")
    assert apply_gfx_overrides(path, labels) == 1
    info = ResourceDatabase(path).get_resource(1)
    assert info is not None and info.item_id == 200 and info.verified


# --- resolved candidate mapping + runtime cell overrides ---


def make_mapping_db(path: Path) -> None:
    """maps 10/11 at (9,6); gfx 650 has two candidates {303, 473}, gfx 660 a single resource."""
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE gfx_resource_candidates (gfx_id INTEGER NOT NULL, item_id INTEGER NOT NULL, obs_count INTEGER NOT NULL, maps INTEGER NOT NULL, subzones INTEGER NOT NULL, verified_count INTEGER NOT NULL, share REAL NOT NULL, PRIMARY KEY (gfx_id, item_id));
            CREATE TABLE gfx_resource_mapping (gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL);
            """
        )
        conn.executemany("INSERT INTO maps VALUES (?, ?, ?, ?, ?)", [(10, 1, 9, 6, 1)])
        conn.executemany(
            "INSERT INTO interactions VALUES (?, ?, ?, ?, ?)",
            [(10, 1, 0, 1, 650), (10, 1, 42, 2, 660)],
        )
        conn.executemany(
            "INSERT INTO resources VALUES (?, ?, ?)",
            [(303, "Ash Wood", "Bois de Frêne"), (473, "Chestnut Wood", "Bois de Châtaignier"),
             (400, "Barley", "Orge")],
        )
        conn.executemany(
            "INSERT INTO gfx_resource_candidates VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(650, 303, 10, 5, 0, 0, 0.6), (650, 473, 4, 2, 0, 0, 0.4), (660, 400, 8, 4, 0, 0, 1.0)],
        )
        conn.executemany(
            "INSERT INTO gfx_resource_mapping VALUES (?, ?, ?, ?, ?)",
            [(650, 303, 'PROBABLE', 0.6, 'now'), (660, 400, 'EXCEPTION', 0.5, 'now')],
        )


def test_get_candidates_returns_the_whole_group(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    db = ResourceDatabase(path)
    group = db.get_candidates(650)
    assert [c.item_id for c in group] == [303, 473]
    assert all(not c.verified for c in group)
    assert db.get_candidates(660) and db.get_candidates(660)[0].item_id == 400


def test_get_resource_prefers_gfx_mapping_over_nothing(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    info = ResourceDatabase(path).get_resource(650)
    assert info is not None and info.item_id == 303  # first candidate of the group


def test_gfx_override_beats_the_group(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE gfx_overrides (gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL)")
        conn.execute("INSERT INTO gfx_overrides VALUES (650, 473)")
    info = ResourceDatabase(path).get_resource(650)
    assert info is not None and info.item_id == 473 and info.verified


def test_record_cell_resource_wins_in_summary(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    db = ResourceDatabase(path)
    # cell 0 (gfx 650, group {303,473}) is confirmed in game to be chestnut
    db.record_cell_resource(10, 0, 650, 473, source="runtime")
    summary = db.get_resource_summary(9, 6, world_map=1)
    by_item = {s.item_id: s.cells for s in summary}
    assert by_item[473] == (0,)  # the confirmed cell
    assert by_item[400] == (42,)  # the single-resource cell
    assert next(s for s in summary if s.item_id == 473).verified


def test_cell_override_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    db = ResourceDatabase(path)
    db.record_cell_resource(10, 0, 650, 473)
    db.record_cell_resource(10, 0, 650, 303)  # re-record replaces
    summary = db.get_resource_summary(9, 6, world_map=1)
    assert next(s for s in summary if s.cells == (0,)).item_id == 303


def test_resolve_item_id_matches_whole_words(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO resources VALUES (313, 'Gold', 'Or')")
        conn.execute("INSERT INTO resources VALUES (400, 'Barley', 'Orge')")
    db = ResourceDatabase(path)
    # OCR tooltip carries noise; the normalised name must match as a whole word.
    assert db.resolve_item_id("ble faucher +0% xp") == 289
    assert db.resolve_item_id("wheat") == 289
    # "Or" must NOT match inside "Orge" (word-boundary, not substring).
    assert db.resolve_item_id("orge faucher") == 400
    assert db.resolve_item_id("or faucher") == 313
    assert db.resolve_item_id("xyz") is None
    assert db.resolve_item_id("") is None


def test_mapping_of_returns_status_and_confidence(tmp_path: Path) -> None:
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    db = ResourceDatabase(path)
    assert db.mapping_of(650) == (303, "PROBABLE", 0.6)
    assert db.mapping_of(999) is None
    assert db.mapping_of(None) is None


def test_resolved_resource_requires_strong_status(tmp_path: Path) -> None:
    # PROBABLE mappings are targetable; EXCEPTION is not; a runtime override always is.
    path = tmp_path / "m.sqlite"
    make_mapping_db(path)
    db = ResourceDatabase(path)
    assert db.resolved_resource(10, 0, 650) == 303  # PROBABLE -> harvestable
    assert db.resolved_resource(10, 42, 660) is None  # EXCEPTION -> not auto-targeted
    db.record_cell_resource(10, 42, 660, 400)
    assert db.resolved_resource(10, 42, 660) == 400  # runtime-confirmed -> harvestable
