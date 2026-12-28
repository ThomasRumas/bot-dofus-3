"""Tests for the trimmed studio: confidence scoring, manual validation, review API, dashboard."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from pytest import LogCaptureFixture

from bot_dofus_3.bootstrap import StudioConfig, build_studio_app
from bot_dofus_3.infrastructure import confidence
from bot_dofus_3.infrastructure.studio_store import SqliteStudioStore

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


def make_config(
    tmp_path: Path, db: Path, dofus: Path, studio_dist: Path | None = None
) -> StudioConfig:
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
        studio_dist=studio_dist if studio_dist is not None else tmp_path / "missing-dist",
    )


def _mapping(db: Path, gfx: int) -> dict:
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT item_id, status, confidence FROM gfx_resource_mapping WHERE gfx_id = ?", (gfx,)
        ).fetchone()
    return dict(zip(("item_id", "status", "confidence"), row, strict=True)) if row else {}


def _store(cfg: StudioConfig) -> SqliteStudioStore:
    return SqliteStudioStore(
        db_path=cfg.db_path, maps_path=cfg.maps_path, resources_path=cfg.dofus_resources
    )


# ----------------------------------------------------------------- confidence tiers


def test_confirmed_from_runtime_cells_beats_hungarian(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    _store(cfg).validate_association(100, 500)  # human + runtime evidence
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
    _store(cfg).reject_association(100, 501)
    assert _mapping(db, 100)["item_id"] == 500


# ----------------------------------------------------------------- API


def test_dashboard_and_review_api(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    client = TestClient(build_studio_app(cfg))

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


def test_review_cells_endpoint_works_without_cell_overrides_table(tmp_path: Path) -> None:
    # 012: the real DB ships without cell_overrides until the first write, and the
    # cells read used to 500 on it. The endpoint must answer 200 with the grid
    # anyway (no overrides = nothing verified), and a GET must not create the table:
    # the write path stays its only creator.
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TABLE cell_overrides")
    cfg = make_config(tmp_path, db, dofus)
    client = TestClient(build_studio_app(cfg))

    r = client.get("/api/review/maps/10/cells")
    assert r.status_code == 200
    payload = r.json()
    assert [c["cell_id"] for c in payload["cells"]] == [1, 9]  # interaction + farm
    assert payload["farm_cells"] == [9]
    assert all(c["verified"] is False and c["item_id"] is None for c in payload["cells"])
    with sqlite3.connect(db) as conn:
        still_missing = conn.execute(
            "SELECT name FROM sqlite_master WHERE name = 'cell_overrides'"
        ).fetchall()
    assert still_missing == []


# ----------------------------------------------------------------- viewer


def test_viewer_worlds_and_harvest(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    client = TestClient(build_studio_app(cfg))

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


# ----------------------------------------------------------------- error paths + frontend serving


def test_viewer_worlds_keeps_float_cell_geometry(tmp_path: Path) -> None:
    # Real dofus-maps worldmaps carry float32 geometry (cellW 69.5, cellH 49.70000076293945);
    # the boundary model must pass them through unchanged instead of failing validation.
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    worldmaps = cfg.dofus_worldmaps
    worldmaps.write_text(json.dumps([
        {"id": 1, "name": "Test World", "width": 1000, "height": 1000,
         "originX": 0, "originY": 0, "cellW": 69.5, "cellH": 49.70000076293945,
         "visible": True},
    ]))
    client = TestClient(build_studio_app(cfg))
    worlds = client.get("/api/viewer/worlds")
    assert worlds.status_code == 200
    assert worlds.json()[0]["cellW"] == 69.5
    assert worlds.json()[0]["cellH"] == 49.70000076293945


def test_associate_without_interactive_gfx_is_400(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    client = TestClient(build_studio_app(cfg))
    # cell 9 of map 10 is a farm cell: no interactive gfx to confirm.
    r = client.post("/api/review/maps/10/cells/9/associate", json={"item_id": 500})
    assert r.status_code == 400
    assert r.json() == {"detail": "no interactive gfx on cell 9 of map 10"}


DIST_SHELL = "<html><head><title>studio</title></head><body>built vue shell</body></html>"


def _make_dist(tmp_path: Path) -> Path:
    """A fake built frontend: dist/index.html plus one hashed asset."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(DIST_SHELL)
    (dist / "assets" / "app.js").write_text("console.log('built')")
    return dist


def test_built_frontend_is_served_from_dist(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus, studio_dist=_make_dist(tmp_path))
    client = TestClient(build_studio_app(cfg))
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "built vue shell" in r.text
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "built" in asset.text


def test_spa_fallback_serves_index_for_deep_routes(tmp_path: Path) -> None:
    # The Vue app uses web-history routing: direct access or reload on /viewer or
    # /review (or any unknown non-API path) must serve the app shell, not a 404.
    # Routing is case-sensitive like the API routes, so /VIEWER is just another
    # unknown path; /apix confirms only the api/ prefix is excluded, not anything
    # that merely starts with "api".
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus, studio_dist=_make_dist(tmp_path))
    client = TestClient(build_studio_app(cfg))
    for path in ("/viewer", "/review", "/some/unknown/path", "/apix", "/VIEWER"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert "text/html" in r.headers["content-type"], path
        assert "built vue shell" in r.text, path
    head = client.head("/viewer")  # HEAD rides the same fallback, empty body
    assert head.status_code == 200
    assert head.text == ""


def test_unknown_api_path_is_json_404(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus, studio_dist=_make_dist(tmp_path))
    client = TestClient(build_studio_app(cfg))
    # The bare prefix normalizes ("/api/" -> "api") and must stay out of the
    # SPA fallback too, so no API-namespace path ever answers with HTML.
    for path in ("/api/nope", "/api/", "/api"):
        r = client.get(path)
        assert r.status_code == 404, path
        assert r.headers["content-type"].startswith("application/json"), path
        assert r.json() == {"detail": "Not Found"}, path


def test_maps_icons_are_served(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)
    icons = tmp_path / "maps" / "icons" / "items"
    icons.mkdir(parents=True)
    (icons / "15026.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    client = TestClient(build_studio_app(cfg))
    r = client.get("/maps/icons/items/15026.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"


def test_missing_dist_serves_api_only(tmp_path: Path, caplog: LogCaptureFixture) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus)  # studio_dist defaults to a missing path
    with caplog.at_level(logging.WARNING):
        app = build_studio_app(cfg)
    client = TestClient(app)
    assert client.get("/api/dashboard").status_code == 200
    assert client.get("/").status_code == 404
    assert "npm run build" in caplog.text


def test_empty_dist_deep_route_is_json_404(tmp_path: Path) -> None:
    # dist exists but has no index.html: the fallback's retry fails and the
    # 404 propagates as JSON instead of looping or crashing.
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    dist = tmp_path / "dist"
    dist.mkdir()
    cfg = make_config(tmp_path, db, dofus, studio_dist=dist)
    client = TestClient(build_studio_app(cfg))
    r = client.get("/viewer")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_non_get_to_deep_route_is_405(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite"
    dofus = make_db(db)
    cfg = make_config(tmp_path, db, dofus, studio_dist=_make_dist(tmp_path))
    client = TestClient(build_studio_app(cfg))
    assert client.post("/viewer").status_code == 405
