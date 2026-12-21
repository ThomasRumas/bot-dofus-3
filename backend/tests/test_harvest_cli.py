"""Tests for the harvest CLI's map inspection view."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from bot_dofus_3.bootstrap import print_map_state
from bot_dofus_3.infrastructure.map_resources import ResourceDatabase


def _db(tmp_path: Path) -> tuple[Path, Path]:
    """Map (6,-29) with a Sauge-mapped cell (5) and an Orge-mapped cell (6)."""
    path = tmp_path / "m.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE gfx_resource_mapping (gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL);
            """
        )
        conn.execute("INSERT INTO maps VALUES (10, 1, 6, -29, 1)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 5, 1, 660)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 6, 1, 664)")
        conn.execute("INSERT INTO resources VALUES (428, 'Sage', 'Sauge')")
        conn.execute("INSERT INTO resources VALUES (400, 'Barley', 'Orge')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (660, 428, 'EXCEPTION', 0.44, 'now')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (664, 400, 'PROBABLE', 0.9, 'now')")
    dofus = tmp_path / "harvest.json"
    # Dofus Maps lists only Orge on this map — no Sauge.
    dofus.write_text(json.dumps({"1": [[6, -29, 400, 1, 0]]}), encoding="utf-8")
    return path, dofus


def test_show_map_hides_resources_absent_from_dofus_maps(tmp_path: Path, capsys) -> None:
    path, dofus = _db(tmp_path)
    print_map_state(6, -29, str(path), str(dofus))
    out = capsys.readouterr().out
    assert "Orge" in out
    assert "Sauge" not in out  # not on this map per the reference


def test_show_map_keeps_runtime_confirmed_absent_resource(tmp_path: Path, capsys) -> None:
    # A cell the bot confirmed in game is shown even if the reference doesn't list it.
    path, dofus = _db(tmp_path)
    ResourceDatabase(path).record_cell_resource(10, 5, 660, 428)
    print_map_state(6, -29, str(path), str(dofus))
    out = capsys.readouterr().out
    assert "Sauge" in out
    assert "RUNTIME" in out


def test_show_map_without_dofus_cache_shows_everything(tmp_path: Path, capsys) -> None:
    path, _dofus = _db(tmp_path)
    print_map_state(6, -29, str(path), str(tmp_path / "missing.json"))
    out = capsys.readouterr().out
    assert "Sauge" in out
    assert "Orge" in out
