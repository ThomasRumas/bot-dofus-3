"""Tests for the trimmed studio: confidence scoring, manual validation, review API, dashboard."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from bot_dofus_3.studio import confidence, mapping
from bot_dofus_3.studio.app import create_app
from bot_dofus_3.studio.config import StudioConfig

SCHEMA = """
CREATE TABLE map_information (id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
CREATE VIEW maps AS SELECT id AS map_id, world_map, pos_x, pos_y, sub_area_id FROM map_information;
CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
CREATE TABLE cell_overrides (map_id INTEGER, cell_id INTEGER, gfx_id INTEGER, item_id INTEGER, source TEXT, PRIMARY KEY (map_id, cell_id));
CREATE TABLE gfx_overrides (gfx_id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL);
CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
CREATE TABLE area (rowid INTEGER PRIMARY KEY, id INTEGER, name_id INTEGER);
CREATE TABLE i18n (language TEXT, id INTEGER, text TEXT);
CREATE TABLE sub_area (rowid INTEGER PRIMARY KEY, id INTEGER, name_id INTEGER);
CREATE TABLE area_subarea_ids (parent_rowid INTEGER, ordinal INTEGER, value INTEGER);
CREATE TABLE sub_area_map_ids (parent_rowid INTEGER, ordinal INTEGER, value INTEGER);
CREATE TABLE sub_area_harvestables (parent_rowid INTEGER, ordinal INTEGER, value INTEGER);
CREATE TABLE farm_cells (map_id INTEGER, cell_id INTEGER);
CREATE TABLE resource_subarea_counts (item_id INTEGER, sub_area_id INTEGER, count INTEGER);
CREATE TABLE gfx_observations (
    source TEXT NOT NULL, coord TEXT NOT NULL, map_id INTEGER NOT NULL,
    cell_id INTEGER NOT NULL, gfx_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
    method TEXT NOT NULL, exact INTEGER NOT NULL, sub_area_id INTEGER NOT NULL,
    PRIMARY KEY (source, coord, cell_id, gfx_id, item_id));
CREATE TABLE gfx_resource_mapping (
    gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL,
    confidence REAL NOT NULL, updated_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'auto');
"""


def make_db(path: Path) -> Path:
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO map_information VALUES (10, 1, 5, 5, 1)")
        conn.execute("INSERT INTO map_information VALUES (11, 1, 6, 6, 1)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 1, 1, 100)")
        conn.execute("INSERT INTO interactions VALUES (11, 1, 2, 2, 100)")
        conn.execute("INSERT INTO resources VALUES (500, 'Iron', 'Fer')")
        conn.execute("INSERT INTO resources VALUES (501, 'Gold', 'Or')")
        conn.execute("INSERT INTO area (rowid, id, name_id) VALUES (1, 0, 10)")
        conn.execute("INSERT INTO i18n VALUES ('fr', 10, 'Amakna')")
        conn.execute("INSERT INTO sub_area (rowid, id, name_id) VALUES (1, 1, 20)")
        conn.execute("INSERT INTO area_subarea_ids VALUES (1, 0, 1)")
        conn.execute("INSERT INTO sub_area_map_ids VALUES (1, 0, 10)")
        conn.execute("INSERT INTO sub_area_map_ids VALUES (1, 1, 11)")
        conn.execute("INSERT INTO sub_area_harvestables VALUES (1, 0, 500)")
        conn.execute("INSERT INTO farm_cells VALUES (10, 9)")
    dofus = path.parent / "harvest.json"
    dofus.write_text(json.dumps({"1": [[5, 5, 500, 1, 0], [6, 6, 500, 1, 0]]}))
    return dofus


def make_config(tmp_path: Path, db: Path, dofus: Path) -> StudioConfig:
    res = tmp_path / "resources.json"
    res.write_text(json.dumps([
        {"id": 500, "name": "Fer", "level": 1, "job": "Mineur", "icon": 900},
        {"id": 501, "name": "Or", "level": 1, "job": "Mineur", "icon": 901},
    ]))
    worldmaps = tmp_path / "worldmaps.json"
    worldmaps.write_text(json.dumps([
        {"id": 1, "name": "Test World", "width": 1000, "height": 1000,
         "originX": 0, "originY": 0, "cellW": 10, "cellH": 10, "visible": True},
    ]))
    tiles = tmp_path / "tiles.json"
    tiles.write_text(json.dumps({"1": {"width": 1000, "height": 1000, "maxZoom": 4, "tileSize": 256}}))
    return StudioConfig(
        db_path=db, dofus_maps=dofus, dofus_resources=res,
        dofus_worldmaps=worldmaps, dofus_tiles=tiles,
    )


def _mapping(db: Path, gfx: int) -> dict:
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT item_id, status, confidence FROM gfx_resource_mapping WHERE gfx_id = ?", (gfx,)
        ).fetchone()
    return dict(zip(("item_id", "status", "confidence"), row, strict=True)) if row else {}


# ----------------------------------------------------------------- confidence tiers


def test_confirmed_from_runtime_cells_beats_hungarian(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    mapping.validate(db, cfg, 100, 500)  # human + runtime evidence
    r = _mapping(db, 100)
    assert r["item_id"] == 500
    assert r["status"] in ("CONFIRMED",)


def test_rejected_item_excluded(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    # give gfx 100 two candidates via observations, then reject one
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO gfx_observations VALUES ('dofus_maps','1:5:5',10,1,100,501,'hungarian_counts',0,1)")
        conn.execute("INSERT INTO gfx_observations VALUES ('dofus_maps','1:6:6',11,2,100,500,'hungarian_counts',0,1)")
    confidence.score_all(db)
    mapping.reject(db, cfg, 100, 501)
    assert _mapping(db, 100)["item_id"] == 500


# ----------------------------------------------------------------- API


def test_dashboard_and_review_api(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    client = TestClient(create_app(cfg))

    dash = client.get("/api/dashboard").json()
    assert len(dash) == 2
    assert dash[0]["item_id"] == 500

    assert [r["item_id"] for r in client.get("/api/review/resources").json()] == [500, 501]
    assert client.get("/api/review/regions").json() == [{"area_id": 0, "name": "Amakna"}]

    maps = client.get("/api/review/resources/500/maps").json()
    assert [m["map_id"] for m in maps] == [10, 11]
    assert client.get("/api/review/resources/501/maps").json() == []  # not referenced

    cells = client.get("/api/review/maps/10/cells").json()
    assert any(c["cell_id"] == 9 for c in cells["cells"])  # farm cell shown

    r = client.post("/api/review/maps/10/cells/1/associate", json={"item_id": 500})
    assert r.status_code == 200
    assert _mapping(db, 100)["item_id"] == 500


# ----------------------------------------------------------------- viewer


def test_viewer_worlds_and_harvest(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    client = TestClient(create_app(cfg))

    worlds = client.get("/api/viewer/worlds").json()
    assert [w["id"] for w in worlds] == [1]
    assert worlds[0]["name"] == "Test World"
    assert worlds[0]["maxZoom"] == 4
    assert worlds[0]["cellW"] == 10

    assert client.get("/api/viewer/jobs").json() == ["Mineur"]
    assert [r["item_id"] for r in client.get("/api/viewer/resources").json()] == [500, 501]
    assert client.get("/api/viewer/resources?job=Bûcheron").json() == []

    harvest = client.get("/api/viewer/harvest/1").json()
    assert harvest == [
        {"x": 5, "y": 5, "itemId": 500, "count": 1},
        {"x": 6, "y": 6, "itemId": 500, "count": 1},
    ]
    assert client.get("/api/viewer/harvest/999").json() == []

    # marker click -> the map sitting at that coordinate
    assert client.get("/api/viewer/map-at?world=1&x=5&y=5").json()["map_id"] == 10
    assert client.get("/api/viewer/map-at?world=1&x=6&y=6").json()["map_id"] == 11
    assert client.get("/api/viewer/map-at?world=1&x=99&y=99").status_code == 404
