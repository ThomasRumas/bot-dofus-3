"""Tests for the one-map harvest loop (halo -> hover -> OCR -> match -> click)."""

from __future__ import annotations

import sqlite3
from typing import Any

from PIL import Image, ImageDraw

from bot_dofus_3.services.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.services.halo import Halo
from bot_dofus_3.services.harvest import HarvestConfig, HarvestRunner, classify_tooltip
from bot_dofus_3.services.map_resources import ResourceCell, ResourceDatabase, ResourceSummary

GREEN = (40, 90, 40)


class FakeClient:
    """Records the client actions the harvest loop performs."""

    def __init__(self) -> None:
        self.key_downs: list[str] = []
        self.key_ups: list[str] = []
        self.hovered: list[tuple[int, int]] = []
        self.clicked: list[tuple[int, int]] = []
        #: Ordered record of every action, to assert what happens while Y is held.
        self.events: list[str] = []

    def key_down(self, key: str) -> None:
        self.key_downs.append(key)
        self.events.append(f"down:{key}")

    def key_up(self, key: str) -> None:
        self.key_ups.append(key)
        self.events.append(f"up:{key}")

    def hover(self, x: int, y: int) -> tuple[int, int]:
        self.hovered.append((x, y))
        self.events.append(f"hover:{(x, y)}")
        return (x, y)

    def click(self, x: int, y: int) -> tuple[int, int]:
        self.clicked.append((x, y))
        self.events.append(f"click:{(x, y)}")
        return (x, y)


class FakeDb:
    """Returns one harvest resource (Blé / Wheat) for the configured map."""

    def get_resource_summary(
        self, x: int, y: int, *, world_map: int | None = None
    ) -> list[ResourceSummary]:
        return [ResourceSummary(item_id=289, name_en="Wheat", name_fr="Blé", cells=(0,))]

    def get_map_resources(
        self, x: int, y: int, *, world_map: int | None = None
    ) -> list[ResourceCell]:
        return []

    def mapping_of(self, gfx_id: int | None) -> tuple[int, str, float] | None:
        return None

    def resolved_resource(self, map_id: int, cell_id: int, gfx_id: int | None) -> int | None:
        return None

    def cell_resource(self, map_id: int, cell_id: int) -> int | None:
        return None

    def record_cell_resource(
        self, map_id: int, cell_id: int, gfx_id: int | None, item_id: int, source: str = "runtime"
    ) -> None:
        pass

    def resolve_item_id(self, normalized_text: str) -> int | None:
        return None


def _halo_image() -> Image.Image:
    img = Image.new("RGB", (400, 300), GREEN)
    ImageDraw.Draw(img).rectangle([100, 100, 140, 140], fill=(255, 255, 255))
    return img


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


def test_runner_harvests_available_then_stops() -> None:
    client = FakeClient()
    img = _halo_image()
    texts = iter(["Blé\n+0% XP\nFaucher", "Blé\nEpuisé"])
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: next(texts),
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 1, "rounds": 2}
    assert client.key_downs == ["y", "y"]
    assert client.key_ups == ["y", "y"]
    assert client.clicked == [(120, 120)]
    assert client.hovered == [(120, 120), (120, 120)]


def test_runner_stops_when_no_halos() -> None:
    client = FakeClient()
    img = Image.new("RGB", (400, 300), GREEN)  # no white halos
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: "ble faucher",
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 0, "rounds": 1}
    assert client.clicked == []


def test_runner_respects_max_rounds() -> None:
    client = FakeClient()
    img = _halo_image()
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(max_rounds=2),
        ocr=lambda image, lang, near=None: "Blé Faucher",  # always available
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 2, "rounds": 2}
    assert len(client.clicked) == 2


def test_runner_skips_unmatched_tooltip() -> None:
    client = FakeClient()
    img = _halo_image()
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: "Porte",  # matches no resource name
        sleep=lambda _s: None,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 0, "rounds": 1}
    assert client.clicked == []


def test_run_pauses_on_combat_then_resumes() -> None:
    client = FakeClient()
    waits: list[int] = []
    combat = iter([True, False])  # first round combat, second clean
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (400, 300), GREEN),  # no halos
        db=FakeDb(),
        config=_config(),
        ocr=lambda image, lang, near=None: "",
        sleep=lambda _s: None,
        combat_detect=lambda image: next(combat),
        combat_wait=lambda: waits.append(1),
    )
    runner.run()
    assert waits == [1]  # paused once on combat, then continued


def test_click_happens_while_y_is_held() -> None:
    # The harvest click must land between key_down("y") and key_up("y"):
    # halos and the harvest cursor only exist while Y is held.
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: _halo_image(),
        db=FakeDb(),
        config=_config(max_rounds=1),
        ocr=lambda image, lang, near=None: "Blé Faucher",  # always available
        sleep=lambda _s: None,
    )
    runner.run()
    assert client.events[0] == "down:y"
    assert client.events[-1] == "up:y"
    assert client.clicked == [(120, 120)]
    assert client.events.index("click:(120, 120)") < len(client.events) - 1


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
    )
    runner._record_discovery(Halo(int(cx), int(cy), 10), "ble faucher")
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
    )
    runner._record_discovery(Halo(int(cx), int(cy), 10), "or fquenetie")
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
    # An explicit --resource sweep visits weakly mapped cells too, in listed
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
    )
    runner._record_discovery(Halo(int(cx), int(cy), 10), "ble faucher")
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


def test_run_sweeps_first_resource_then_moves_on(tmp_path) -> None:
    # First available resource's area is cleaned up, then the bot moves to the
    # next resource of the map; visited cells are never revisited.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    img = Image.new("RGB", (1920, 1080), GREEN)
    ImageDraw.Draw(img).rectangle([p10[0] - 20, p10[1] - 20, p10[0] + 20, p10[1] + 20], fill=(255, 255, 255))

    p20 = (int(grid.cell_to_pixel(20)[0]), int(grid.cell_to_pixel(20)[1]))
    visits: dict[tuple[int, int], int] = {}

    def ocr(image, lang, near: tuple[int, int] | None = None) -> str:
        # run() inspects the halo at p10, then the sweep re-hovers p10 (available)
        # and p20 (depleted). The next resource's cell (20) is already in memory.
        if near is not None:
            visits[near] = visits.get(near, 0) + 1
        if near == p20:
            return "ble epuise"
        return "ble faucher"

    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: img,
        db=db,
        config=_config(),
        ocr=ocr,
        sleep=lambda _s: None,
        grid=grid,
    )
    result = runner.run()
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert client.clicked == [p10]  # only the available cell was clicked
    assert runner._memory == {10: "collected", 20: "skipped"}
    assert visits[p10] == 2  # inspect + sweep visit; never a third time
    assert visits[p20] == 1  # skipped once, not revisited for the next resource
