"""Review workflow: resource list, region-filtered maps, grid cells, cell association."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from bot_dofus_3.application.studio import get_review_resources
from bot_dofus_3.infrastructure.dofus_maps import DofusMapsLoader
from bot_dofus_3.infrastructure.studio_store import SqliteStudioStore

SCHEMA = """
CREATE TABLE resources (item_id INTEGER, name_en TEXT, name_fr TEXT);
CREATE TABLE area (rowid INTEGER PRIMARY KEY, id INTEGER, name_id INTEGER);
CREATE TABLE i18n (language TEXT, id INTEGER, text TEXT);
CREATE TABLE sub_area (rowid INTEGER PRIMARY KEY, id INTEGER, name_id INTEGER);
CREATE TABLE area_subarea_ids (parent_rowid INTEGER, ordinal INTEGER, value INTEGER);
CREATE TABLE sub_area_map_ids (parent_rowid INTEGER, ordinal INTEGER, value INTEGER);
CREATE TABLE map_information (id INTEGER, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
CREATE TABLE sub_area_harvestables (parent_rowid INTEGER, ordinal INTEGER, value INTEGER);
CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id));
CREATE TABLE farm_cells (map_id INTEGER, cell_id INTEGER);
CREATE TABLE gfx_resource_mapping (gfx_id INTEGER, item_id INTEGER, status TEXT, confidence REAL);
"""


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "review.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA)
        # resources: en names
        conn.execute("INSERT INTO resources VALUES (303, 'Ash Wood', 'Bois de Frêne')")
        # region Amakna (id 0) -> sub_area 4 -> maps 100, 101 ; region Astrub (id 18) -> sub_area 5 -> map 200
        conn.execute("INSERT INTO area (rowid, id, name_id) VALUES (1, 0, 10)")
        conn.execute("INSERT INTO area (rowid, id, name_id) VALUES (2, 18, 11)")
        conn.execute("INSERT INTO i18n VALUES ('fr', 10, 'Amakna')")
        conn.execute("INSERT INTO i18n VALUES ('fr', 11, 'Astrub')")
        conn.execute("INSERT INTO sub_area (rowid, id, name_id) VALUES (4, 4, 20)")
        conn.execute("INSERT INTO sub_area (rowid, id, name_id) VALUES (5, 5, 21)")
        conn.execute("INSERT INTO i18n VALUES ('fr', 20, 'Forêt d''Amakna')")
        conn.execute("INSERT INTO i18n VALUES ('fr', 21, 'Astrub fields')")
        conn.execute("INSERT INTO area_subarea_ids VALUES (1, 0, 4)")
        conn.execute("INSERT INTO area_subarea_ids VALUES (2, 0, 5)")
        conn.execute("INSERT INTO sub_area_map_ids VALUES (4, 0, 100)")
        conn.execute("INSERT INTO sub_area_map_ids VALUES (4, 1, 101)")
        conn.execute("INSERT INTO sub_area_map_ids VALUES (5, 0, 200)")
        conn.execute("INSERT INTO map_information VALUES (100, 1, -30, -62, 4)")
        conn.execute("INSERT INTO map_information VALUES (101, 1, -30, -48, 4)")
        conn.execute("INSERT INTO map_information VALUES (200, 1, 0, 0, 5)")
        # sub_area 4 harvests item 303
        conn.execute("INSERT INTO sub_area_harvestables VALUES (4, 0, 303)")
        # interactions on map 100: cell 78 has gfx 3213 ; cell 5 has gfx 650 ; cell 20 has gfx 999
        conn.execute("INSERT INTO interactions VALUES (100, 1, 78, 1, 3213)")
        conn.execute("INSERT INTO interactions VALUES (100, 1, 5, 2, 650)")
        conn.execute("INSERT INTO interactions VALUES (100, 1, 20, 3, 999)")
        conn.execute("INSERT INTO farm_cells VALUES (100, 9)")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (650, 303, 'CONFIRMED', 1.0)")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (999, 473, 'PROBABLE', 0.8)")
    return path


def test_harvest_resources_reads_dofus_list_and_en_names(tmp_path: Path, db: Path) -> None:
    src = tmp_path / "res.json"
    src.write_text(json.dumps([{"id": 303, "name": "Bois de Frêne", "level": 1, "job": "Bûcheron", "icon": 38017, "total": 647}]))
    store = SqliteStudioStore(db_path=db)
    maps = DofusMapsLoader(dofus_resources=src, dofus_maps=db, dofus_worldmaps=db, dofus_tiles=db)
    out = get_review_resources(store, maps)
    assert out == [{"item_id": 303, "name_fr": "Bois de Frêne", "name_en": "Ash Wood",
                    "level": 1, "job": "Bûcheron", "icon": 38017, "total": 647}]


def test_regions(db: Path) -> None:
    store = SqliteStudioStore(db_path=db)
    assert store.regions() == [{"area_id": 0, "name": "Amakna"}, {"area_id": 18, "name": "Astrub"}]


def test_resource_maps_and_region_filter(db: Path) -> None:
    store = SqliteStudioStore(db_path=db)
    maps = store.resource_maps(303)
    assert [m["map_id"] for m in maps] == [100, 101]
    assert maps[0]["region"] == "Amakna"
    assert store.resource_maps(303, region=18) == []


def test_map_cells_confirmed_and_probable(db: Path) -> None:
    store = SqliteStudioStore(db_path=db)
    data = store.map_cells(100)
    by = {c["cell_id"]: c for c in data["cells"]}
    assert by[5]["item_id"] == 303 and by[5]["verified"]        # global CONFIRMED gfx
    assert by[20]["item_id"] == 473 and not by[20]["verified"]  # PROBABLE gfx
    assert by[78]["item_id"] is None                            # gfx 3213 unmapped
    assert by[9]["farm"] and by[9]["item_id"] is None           # farm cell only


def test_cell_gfx(db: Path) -> None:
    store = SqliteStudioStore(db_path=db)
    assert store.cell_gfx(100, 78) == 3213
    assert store.cell_gfx(100, 999) is None
    assert store.cell_gfx(100, 9) is None  # farm cell, no interactive
