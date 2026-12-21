"""Tests for the grid-based harvest run and resource sweeps."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from PIL import Image

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.domain.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.domain.tooltip import classify_tooltip, normalize_name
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


def test_classify_tooltip_fuzzy_harvest_token() -> None:
    # Live calibration #3 (Incarnam 154010372, cell 43) OCR-read "Faucher" as
    # "Foucher": a long word one edit from the token is still the harvest button.
    names = {"ble", "orge"}
    assert classify_tooltip("foucher", names) == "available"
    assert classify_tooltip("fucher", names) == "available"  # 6 letters, one insertion
    assert classify_tooltip("5 a 'ii i ; ne 88 foucher mr", names) == "available"
    # normalize_name keeps punctuation, so the fallback extracts alphabetic runs
    assert classify_tooltip("| foucher |", names) == "available"


def test_classify_tooltip_strict_matching_unchanged() -> None:
    # Names stay strict whole-word matches; the strict token path is untouched.
    names = {"ble", "ortie"}
    assert classify_tooltip("faucher", names) == "available"
    assert classify_tooltip(normalize_name("Blé"), names) == "available"
    assert classify_tooltip(normalize_name("Ortie"), names) == "available"


def test_classify_tooltip_no_false_positives() -> None:
    # The fallback only fires on long words near the token.
    names = {"ble", "orge"}
    assert classify_tooltip("aus 3 lr", names) == "other"
    assert classify_tooltip("garbled", names) == "other"  # 7 letters, far from token
    # Long words exactly 2 edits from the token are never fuzzed (pinned against
    # a Levenshtein DP reference; "garbled" alone is too far to catch a distance-2 slip).
    for word in ("focher", "xoucher", "foucherx", "fuchrer"):
        assert classify_tooltip(word, names) == "other"
    assert classify_tooltip("epuise", names) == "depleted"  # depleted branch, not fallback
    assert classify_tooltip("", names) == "other"


def test_classify_tooltip_depleted_wins_over_fuzzy() -> None:
    # Depleted precedence survives the fuzzy fallback.
    assert classify_tooltip("epuise foucher", {"ble"}) == "depleted"


def test_classify_tooltip_short_words_never_fuzzed() -> None:
    # The length gate keeps short OCR fragments out of the fallback.
    assert classify_tooltip("fuche", {"ble"}) == "other"


def test_classify_tooltip_live_read_normalized() -> None:
    # Case/accents normalise before matching (the exact live read).
    names = {"ble"}
    raw = "5 A 'ii i ; Ne 88 Foucher MR"
    assert normalize_name(raw) == "5 a 'ii i ; ne 88 foucher mr"
    assert classify_tooltip(normalize_name(raw), names) == "available"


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
    # run() scans the map's interactive cells (sorted) and harvests the
    # available ones: no Y press, no halo detection; clicks land on grid cell
    # pixels.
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
    # The rebuilt run() is grid-based: every interactive cell is scanned and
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
    # max_rounds caps the number of cells scanned.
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
    assert runner._memory == {10: "collected"}  # only the first cell (10) scanned


def test_run_with_item_ids_harvests_only_selected(tmp_path) -> None:
    # config.item_ids gates the harvest, not the scan: every interactive cell
    # is visited and its discovery recorded, but only 400 (cell 20) is
    # selected -> only it is clicked; cell 10 is discovered and skipped.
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
    assert result == {"available": 1, "harvested": 1, "rounds": 2}
    assert client.clicked == [p20]
    assert runner._memory == {10: "skipped", 20: "collected"}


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


def test_run_item_ids_duplicates_harvest_once(tmp_path) -> None:
    # Duplicate selections add nothing: each interactive cell is scanned once
    # and only the selected resource's cell is harvested once.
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
    assert result == {"available": 1, "harvested": 1, "rounds": 2}
    assert runner._memory == {10: "skipped", 20: "collected"}


def test_run_item_ids_with_no_map_overlap_harvests_nothing(tmp_path) -> None:
    # A selection whose ids are all absent from the map: every interactive
    # cell is still scanned and its discovery recorded (the discovery pass is
    # never gated off — the DB may not know what the cells hold), but nothing
    # matches the selection -> zero clicks.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    p20 = (int(grid.cell_to_pixel(20)[0]), int(grid.cell_to_pixel(20)[1]))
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
    assert result == {"available": 0, "harvested": 0, "rounds": 2}
    assert client.hovered == [p10, p20]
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
    # Combat pause lives in the per-cell loop: paused once on the first
    # capture, then the run continues to completion.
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
    # first harvest and the run never reaches the map's second cell.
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
    assert client.hovered == [p10]  # the stop checkpoint keeps cell 20 unhovered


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


# ------------------------------------------------- 019: the discovery pass


def _three_cell_db(tmp_path):
    """Three interactive cells (10, 20, 30) on map (6,-29), all unmapped gfxs."""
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
        conn.execute("INSERT INTO interactions VALUES (10, 1, 10, 1, 100)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 20, 1, 101)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 30, 1, 102)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
    return path


def test_run_scans_every_interactive_cell_once(tmp_path) -> None:
    # AC-1: the discovery pass hovers every interactive cell of the map (here
    # 3 — not the 560-cell grid), exactly once, in sorted cell order.
    db = ResourceDatabase(_three_cell_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    pixels = [
        (int(grid.cell_to_pixel(c)[0]), int(grid.cell_to_pixel(c)[1])) for c in (10, 20, 30)
    ]
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble epuise",  # nothing available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert result == {"available": 0, "harvested": 0, "rounds": 3}
    assert client.hovered == pixels
    assert runner._memory == {10: "skipped", 20: "skipped", 30: "skipped"}


def _exception_cell_db(tmp_path):
    """One interactive cell (42, gfx 650) on map (6,-29), mapped EXCEPTION to
    Blé 289 — the Incarnam shape: the mapping is low-confidence and wrong."""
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
        conn.execute("INSERT INTO interactions VALUES (10, 1, 42, 1, 650)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO resources VALUES (1782, 'Fish', 'Goujon')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (650, 289, 'EXCEPTION', 0.2, 'now')")
    return path


def test_run_records_discovery_overrides(tmp_path) -> None:
    # AC-2 (the Incarnam correction): the cell is mapped EXCEPTION to Blé but
    # the tooltip reads Goujon — the OCR reading replaces the weak mapping as
    # a runtime override, and the harvest follows the discovered resource.
    db = ResourceDatabase(_exception_cell_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p42 = (int(grid.cell_to_pixel(42)[0]), int(grid.cell_to_pixel(42)[1]))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "goujon faucher",
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert db.cell_resource(10, 42) == 1782  # EXCEPTION mapping corrected by the OCR
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert client.clicked == [p42]


def test_run_records_depleted_cell_without_clicking(tmp_path) -> None:
    # EC-2: a depleted node still teaches the database what the cell holds,
    # but it is never clicked.
    db = ResourceDatabase(_exception_cell_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble epuise",  # depleted
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert db.cell_resource(10, 42) == 289  # recorded despite the depletion
    assert client.clicked == []
    assert result == {"available": 0, "harvested": 0, "rounds": 1}
    assert runner._memory == {42: "skipped"}


def _unmapped_cell_db(tmp_path):
    """One interactive cell (43, gfx 651) on map (6,-29) whose gfx has NO
    mapping at all; Goujon 1782 exists in resources but no gfx maps to it —
    the live Incarnam shape: the DB never knew the cell held anything."""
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
        conn.execute("INSERT INTO interactions VALUES (10, 1, 43, 1, 651)")
        conn.execute("INSERT INTO resources VALUES (1782, 'Fish', 'Goujon')")
    return path


def test_run_discovers_and_harvests_unmapped_resource(tmp_path) -> None:
    # AC-2/AC-3 root-cause regression (live Incarnam, 2026-12-21): the cell's
    # gfx has no mapping and Goujon is absent from every summary, so the old
    # strict sweep targeted NOTHING here. The discovery pass scans the cell,
    # learns Goujon from the tooltip, records it and harvests it (no selection).
    db = ResourceDatabase(_unmapped_cell_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p43 = (int(grid.cell_to_pixel(43)[0]), int(grid.cell_to_pixel(43)[1]))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "goujon faucher",
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert db.cell_resource(10, 43) == 1782  # the DB learned Goujon at runtime
    assert result == {"available": 1, "harvested": 1, "rounds": 1}
    assert client.clicked == [p43]


def _two_exception_cells_db(tmp_path):
    """Two interactive cells on map (6,-29): 42 (gfx 650, EXCEPTION->Blé 289)
    and 43 (gfx 651, EXCEPTION->Orge 400); resources Blé 289, Orge 400,
    Goujon 1782."""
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
        conn.execute("INSERT INTO interactions VALUES (10, 1, 42, 1, 650)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 43, 1, 651)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO resources VALUES (400, 'Barley', 'Orge')")
        conn.execute("INSERT INTO resources VALUES (1782, 'Fish', 'Goujon')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (650, 289, 'EXCEPTION', 0.2, 'now')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (651, 400, 'EXCEPTION', 0.2, 'now')")
    return path


def test_run_harvests_selection_matches_only(tmp_path) -> None:
    # AC-3: the selection gates the harvest, not the scan or the recording —
    # both cells are discovered and recorded; only the cell whose discovered
    # resource is selected (289) is clicked.
    db = ResourceDatabase(_two_exception_cells_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p42 = (int(grid.cell_to_pixel(42)[0]), int(grid.cell_to_pixel(42)[1]))
    p43 = (int(grid.cell_to_pixel(43)[0]), int(grid.cell_to_pixel(43)[1]))

    def ocr(image, lang, near=None):
        return "goujon faucher" if near == p42 else "ble faucher"

    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(item_ids=[289]),
        ocr=ocr,
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    # cell 42: EXCEPTION->Blé corrected by the OCR to Goujon 1782 (not selected)
    assert db.cell_resource(10, 42) == 1782
    # cell 43: EXCEPTION->Orge corrected by the OCR to Blé 289 (selected)
    assert db.cell_resource(10, 43) == 289
    assert client.clicked == [p43]
    assert result == {"available": 1, "harvested": 1, "rounds": 2}


def _two_worlds_db(tmp_path, name: str = "db"):
    """The shared-coordinate collision: (6,-29) exists in worlds 1 and 2 —
    world 1's map 10 holds cell 10 (gfx 100 -> Blé 289), world 2's map 11
    holds cell 20 (gfx 101 -> Orge 400)."""
    path = tmp_path / f"{name}.sqlite"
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
        conn.execute("INSERT INTO maps VALUES (11, 2, 6, -29, 1)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 10, 1, 100)")
        conn.execute("INSERT INTO interactions VALUES (11, 2, 20, 1, 101)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO resources VALUES (400, 'Barley', 'Orge')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (100, 289, 'PROBABLE', 0.9, 'now')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (101, 400, 'PROBABLE', 0.9, 'now')")
    return path


def test_run_world_map_filters_cells_and_overrides(tmp_path) -> None:
    # AC-5/EC-7: with the step's world, the discovery pass scans and records
    # only that world's map — the other world's cells are untouched.
    db = ResourceDatabase(_two_worlds_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    p10 = (int(grid.cell_to_pixel(10)[0]), int(grid.cell_to_pixel(10)[1]))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(world_map=1),
        ocr=lambda image, lang, near=None: "ble faucher",
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result = runner.run()
    assert client.hovered == [p10]  # only world 1's cell
    assert db.cell_resource(10, 10) == 289
    assert db.cell_resource(11, 20) is None  # world 2 untouched
    assert result == {"available": 1, "harvested": 1, "rounds": 1}

    # EC-8 (documented limitation): single-map mode carries no world, so the
    # unfiltered lookup scans the union of the worlds' cells at the coordinate.
    db2 = ResourceDatabase(_two_worlds_db(tmp_path, "union"))
    client2 = FakeClient()
    runner2 = HarvestRunner(
        client=client2,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db2,
        config=_config(),  # no world_map: the union (single-map limitation)
        ocr=lambda image, lang, near=None: "ble faucher",
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    result2 = runner2.run()
    assert client2.hovered == [p10, (int(grid.cell_to_pixel(20)[0]), int(grid.cell_to_pixel(20)[1]))]
    assert result2 == {"available": 2, "harvested": 2, "rounds": 2}


def test_run_session_memory_no_revisit(tmp_path) -> None:
    # AC-1/AC-4: a cell visited in one run() is never revisited by a second
    # run() on the same runner — session memory, nothing persisted.
    db = ResourceDatabase(_two_resource_db(tmp_path))
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = FakeClient()
    runner = HarvestRunner(
        client=client,
        capture=lambda: Image.new("RGB", (10, 10), GREEN),
        db=db,
        config=_config(),
        ocr=lambda image, lang, near=None: "ble epuise",  # nothing available
        sleep=lambda _s: None,
        grid=grid,
        combat_detect=lambda image: False,
    )
    first = runner.run()
    second = runner.run()
    assert first == {"available": 0, "harvested": 0, "rounds": 2}
    assert second == {"available": 0, "harvested": 0, "rounds": 0}
    assert len(client.hovered) == 2  # the second run re-hovered nothing
