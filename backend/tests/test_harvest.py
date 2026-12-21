"""Tests for the grid-based harvest run and resource sweeps."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from PIL import Image

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.domain.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.domain.tooltip import classify_tooltip
from bot_dofus_3.infrastructure.map_resources import ResourceDatabase

GREEN = (40, 90, 40)


class FakeClient:
    """Records the client actions the harvest loop performs."""

    def __init__(self) -> None:
        self.key_downs: list[str] = []
        self.key_ups: list[str] = []
        self.hovered: list[tuple[int, int]] = []
        self.clicked: list[tuple[int, int]] = []

    def key_down(self, key: str) -> None:
        self.key_downs.append(key)

    def key_up(self, key: str) -> None:
        self.key_ups.append(key)

    def hover(self, x: int, y: int) -> tuple[int, int]:
        self.hovered.append((x, y))
        return (x, y)

    def click(self, x: int, y: int) -> tuple[int, int]:
        self.clicked.append((x, y))
        return (x, y)


def _config(**overrides: object) -> HarvestConfig:
    base: dict[str, Any] = {
        "map_x": 6,
        "map_y": -29,
        "db_path": "fake",
        "timeout": (0, 0),
        "hover_wait": 0.0,
    }
    base.update(overrides)
    return HarvestConfig(**base)


def test_classify_tooltip() -> None:
    names = {"ble", "orge"}
    assert classify_tooltip("ble faucher", names) == "available"
    assert classify_tooltip("ble epuise", names) == "depleted"  # depleted wins
    assert classify_tooltip("orge epuise", names) == "depleted"
    assert classify_tooltip("npc porte", names) == "other"
    # OCR dropped the resource name but still read the harvest button -> harvestable
    assert classify_tooltip("faucher", names) == "available"


def _empty_db(tmp_path):
    """A map with no listed resources (empty tables)."""
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            CREATE TABLE gfx_resource_mapping (gfx_id INTEGER PRIMARY KEY, item_id INTEGER, status TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL);
            """
        )
    return path


def test_run_sweeps_every_map_resource(tmp_path) -> None:
    # run() iterates the DB's resource ids (sorted) and grid-sweeps each one:
    # no Y press, no halo detection; clicks land on grid cell pixels.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble faucher" if near == p10 else "ble epuise",
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 1, "harvested": 1, "rounds": 2}
    assert client.clicked == [p10]
    assert runner._memory == {10: "collected", 20: "skipped"}


def test_run_never_presses_y(tmp_path) -> None:
    # The rebuilt run() is grid-based: every listed resource is swept and
    # harvested without ever pressing Y.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble faucher",  # always available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 2, "harvested": 2, "rounds": 2}
    assert len(client.clicked) == 2
    assert client.key_downs == []
    assert client.key_ups == []


def test_run_respects_max_rounds(tmp_path) -> None:
    # max_rounds caps the number of resource sweeps.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(max_rounds=1),
        ocr=lambda image, lang, near=None: "ble faucher",  # always available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert runner._memory == {10: "collected"}  # only the first resource (289) swept


def test_run_with_item_ids_sweeps_only_selected(tmp_path) -> None:
    # config.item_ids restricts the sweep to the selection: only 400 (cell 20)
    # is visited; 289 (cell 10) is never touched.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p20 = (int(grid.cell_to_pixel(20)[0]), int(grid.cell_to_pixel(20)[1]))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(item_ids=[400]),
        ocr=lambda image, lang, near=None: "ble faucher",  # always available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert client.clicked == [p20]
    assert runner._memory == {20: "collected"}  # cell 10 never visited


def test_run_item_ids_outside_map_are_skipped(tmp_path) -> None:
    # Intersection semantics: unknown/negative ids are skipped; the map's
    # resources are swept in sorted order (289 then 400), whatever the request
    # order was.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    p20 = (int(grid.cell_to_pixel(20)[0]), int(grid.cell_to_pixel(20)[1]))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(item_ids=[289, 400, 999, -7]),
        ocr=lambda image, lang, near=None: "ble faucher",  # always available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 2, "harvested": 2, "rounds": 2}
    assert client.clicked == [p10, p20]


def test_run_item_ids_duplicates_sweep_once(tmp_path) -> None:
    # Duplicate selections add nothing: each map resource is swept exactly once.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(item_ids=[400, 400]),
        ocr=lambda image, lang, near=None: "ble faucher",  # always available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert runner._memory == {20: "collected"}


def test_run_item_ids_with_no_map_overlap_is_noop(tmp_path) -> None:
    # A non-empty selection whose ids are all absent from the map: the run
    # completes normally with a zero result (same shape as a resource-less map).
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(item_ids=[999]),
        ocr=lambda image, lang, near=None: "ble faucher",
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 0, "rounds": 0}
    assert client.hovered == []
    assert client.clicked == []


def test_run_with_no_resources_does_nothing(tmp_path) -> None:
    # A map the DB lists no resources for: run() is a no-op, zero result.
    db = ResourceDatabase(_empty_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        sleep=lambda _s: None,
        grid=grid,
        ocr=lambda image, lang, near=None: "",
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 0, "rounds": 0}
    assert client.hovered == []
    assert client.clicked == []


def test_run_pauses_on_combat_then_resumes(tmp_path) -> None:
    # Combat pause lives in sweep_resource's per-cell loop: paused once on the
    # first capture, then the sweep continues to completion.
    db = ResourceDatabase(_sweep_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    waits: list[int] = []
    combat = iter([True, False, False])  # combat on the first capture only
    runner = HarvestRunner(
        client=FakeClient(),
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble epuise",  # nothing available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: next(combat),
        combat_wait=lambda: waits.append(1),
    )
    runner.run()
    assert waits == [1]  # paused once on combat, then continued


def test_runner_without_combat_detector_never_pauses(tmp_path) -> None:
    # Detection is disabled by default (buggy detector, user 2026-12-21): a runner built
    # without combat_detect never pauses — the per-cell loop breaks on the first capture
    # even on a frame a buggy always-true detector would have matched, so the run reaches
    # its stop checkpoints and completes instead of wedging in "stopping".
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble faucher",  # always available
        sleep=lambda _s: None,
        grid=grid,
        # No combat_detect: detection disabled (bootstrap unwired it).
    )
    result = runner.run()
    assert result == {"available": 2, "harvested": 2, "rounds": 2}
    assert len(client.clicked) == 2


def test_run_stops_at_checkpoint_after_partial_sweep(tmp_path) -> None:
    # should_stop is observed at every checkpoint: the cell loop breaks after the
    # first harvest and the run never reaches the map's second resource.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    client = FakeClient()
    stop = threading.Event()

    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble faucher",  # every visited cell is available
        sleep=lambda _s: stop.set(),  # the first wait after a harvest requests the stop
        grid=grid,
        combat_detect=lambda image: False,
        should_stop=stop.is_set,
    )
    result = runner.run()
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert client.clicked == [p10]  # cell 20 and resource 400 were never touched


def _discovery_db(tmp_path, *, known_gfx: bool = False):
    """A real DB with one interactive cell (42, gfx 650) on map (6,-29)."""
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE maps (map_id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
            CREATE TABLE interactions (map_id INTEGER, world_id INTEGER, cell_id INTEGER, interactive_id INTEGER, gfx_id INTEGER);
            CREATE TABLE resources (item_id INTEGER PRIMARY KEY, name_en TEXT, name_fr TEXT);
            """
        )
        conn.execute("INSERT INTO maps VALUES (10, 1, 6, -29, 1)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 42, 1, 650)")
        conn.execute("INSERT INTO resources VALUES (303, 'Wheat', 'Blé')")
        if known_gfx:
            conn.execute(
                "CREATE TABLE gfx_resource_mapping (gfx_id INTEGER PRIMARY KEY, item_id INTEGER, "
                "status TEXT NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL)"
            )
            conn.execute("INSERT INTO gfx_resource_mapping VALUES (650, 289, 'PROBABLE', 0.9, 'now')")
    return path


def test_discovery_records_unknown_cell_resource(tmp_path) -> None:
    db = ResourceDatabase(_discovery_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    cx, cy = grid.cell_to_pixel(42)
    runner = HarvestRunner(
        client=FakeClient(),
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        grid=grid,
        ocr=lambda image, lang, near=None: "",
        combat_detect=lambda image: False,
    )
    runner._record_discovery(int(cx), int(cy), "ble faucher")
    assert db._cell_override(10, 42) == (303, True)


def test_discovery_trusts_known_gfx_mapping(tmp_path) -> None:
    # gfx 650 is mapped to 289; a noisy OCR reading ("or") must NOT override it.
    db = ResourceDatabase(_discovery_db(tmp_path, known_gfx=True))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    cx, cy = grid.cell_to_pixel(42)
    runner = HarvestRunner(
        client=FakeClient(),
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        grid=grid,
        ocr=lambda image, lang, near=None: "",
        combat_detect=lambda image: False,
    )
    runner._record_discovery(int(cx), int(cy), "or fquenetie")
    assert db.cell_resource(10, 42) == 289  # gfx mapping wins over the noisy OCR


def _sweep_db(tmp_path):
    """Two interactive cells (10, 20) on map (6,-29), both gfx-mapped to Blé (289)."""
    path = tmp_path / "db.sqlite"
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
        conn.execute("INSERT INTO interactions VALUES (10, 1, 10, 1, 100)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 20, 1, 101)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (100, 289, 'PROBABLE', 0.9, 'now')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (101, 289, 'PROBABLE', 0.9, 'now')")
    return path


def test_target_cells_include_weak_when_requested(tmp_path) -> None:
    # An explicit include_weak sweep visits weakly mapped cells too, in listed
    # order (first cell first); auto sweeps still exclude them.
    path = _sweep_db(tmp_path)
    db = ResourceDatabase(path)
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE gfx_resource_mapping SET status = 'EXCEPTION' WHERE gfx_id = 100")
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    runner = HarvestRunner(
        client=FakeClient(),
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        grid=grid,
        ocr=lambda image, lang, near=None: "",
        combat_detect=lambda image: False,
    )
    assert runner._target_cells(289) == [20]  # strict: EXCEPTION cell excluded
    assert runner._target_cells(289, include_weak=True) == [10, 20]  # listed, first first


def test_sweep_skips_garbled_tooltip(tmp_path) -> None:
    # A garbled tooltip (no resource name, no Faucher, no Epuisé) is not a
    # harvest signal: the cell is skipped, never clicked.
    db = ResourceDatabase(_sweep_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    client = FakeClient()
    seen: set[tuple[int, int]] = set()

    def ocr(image, lang, near=None):
        # Garbled on first visit; depleted afterwards.
        if near == p10 and near not in seen:
            seen.add(near)
            return "snr é01 garbled"
        return "ble epuise"

    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        ocr=ocr,
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.sweep_resource(289)
    assert result == {"available": 0, "harvested": 0}  # garbled + depleted -> both skipped
    assert client.clicked == []
    assert runner._memory == {10: "skipped", 20: "skipped"}


def test_sweep_harvests_available_target_cells(tmp_path) -> None:
    db = ResourceDatabase(_sweep_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    client = FakeClient()
    harvested_once: set[tuple[int, int]] = set()

    def ocr(image, lang, near=None):
        # Available only on the first visit; depleted afterwards (node collected).
        if near == p10 and near not in harvested_once:
            harvested_once.add(near)
            return "ble faucher"
        return "ble epuise"

    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        ocr=ocr,
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.sweep_resource(289)
    assert result == {"available": 1, "harvested": 1}
    assert client.clicked == [p10]  # only the available cell is clicked


def test_discovery_skips_verified_cell(tmp_path) -> None:
    # A cell that is already runtime-verified is left untouched.
    db = ResourceDatabase(_discovery_db(tmp_path))
    db.record_cell_resource(10, 42, 650, 289)
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    cx, cy = grid.cell_to_pixel(42)
    runner = HarvestRunner(
        client=FakeClient(),
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        grid=grid,
        ocr=lambda image, lang, near=None: "",
        combat_detect=lambda image: False,
    )
    runner._record_discovery(int(cx), int(cy), "ble faucher")
    assert db.cell_resource(10, 42) == 289  # unchanged, skipped


def test_sweep_does_not_revisit_visited_cells(tmp_path) -> None:
    # Session memory: a cell visited once is never revisited, no matter how many
    # sweeps run. Nothing is persisted (no file, no database).
    db = ResourceDatabase(_sweep_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10)),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble epuise",  # nothing available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    first = runner.sweep_resource(289)
    second = runner.sweep_resource(289)
    assert first == {"available": 0, "harvested": 0}
    assert second == {"available": 0, "harvested": 0}
    assert runner._memory == {10: "skipped", 20: "skipped"}
    assert len(client.hovered) == 2  # second sweep re-hovered nothing


def _two_resource_db(tmp_path):
    """Cells 10 (Blé 289) and 20 (Orge 400), both PROBABLE mappings."""
    path = tmp_path / "db.sqlite"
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
        conn.execute("INSERT INTO interactions VALUES (10, 1, 10, 1, 100)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 20, 1, 101)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO resources VALUES (400, 'Barley', 'Orge')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (100, 289, 'PROBABLE', 0.9, 'now')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (101, 400, 'PROBABLE', 0.9, 'now')")
    return path
