"""Contract tests for the bot-control API: start, monitor and stop a harvest run.

The production entry point (``create_app`` via TestClient) drives a real
``HarvestRunController`` and a real ``HarvestRunner`` over the seams the code
owns (client, capture, database, OCR, sleep, combat) — no pyautogui, no real
window, no OCR binary. The studio ports the bot routes never touch are mocks.
"""

from __future__ import annotations

import random
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from PIL import Image

from bot_dofus_3.application.harvest import HarvestConfig, HarvestRunner
from bot_dofus_3.application.path_run import PathRunConfig, PathRunner, PathRunStep
from bot_dofus_3.application.runs import HarvestRunController
from bot_dofus_3.domain.grid import DofusGridMapper, ViewportConfig
from bot_dofus_3.domain.movement import Direction
from bot_dofus_3.infrastructure.map_resources import ResourceDatabase
from bot_dofus_3.presentation.http.app import create_app

GREEN = (40, 90, 40)


def _harvest_db(tmp_path: Path) -> Path:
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


class _RecordingClient:
    """The harvest client seam: records clicks, invents no screen."""

    def hover(self, x: int, y: int) -> tuple[int, int]:
        return (x, y)

    def click(self, x: int, y: int) -> tuple[int, int]:
        return (x, y)


def _blocking_sleep(gate: threading.Event) -> Callable[[float], None]:
    """Sleep that parks the worker on ``gate`` at every pause."""

    def _sleep(_seconds: float) -> None:
        gate.wait(timeout=10)

    return _sleep


def _gated_sleep(gate: threading.Event, blocked: threading.Event) -> Callable[[float], None]:
    """Sleep that passes the first pause and parks the worker on ``gate`` after it.

    The runner's pause order per cell is hover-wait then inter-harvest wait, so
    the second pause is the one right after the first cell was harvested: once
    ``blocked`` is set, the run is mid-flight with one cell harvested.
    """
    calls = 0

    def _sleep(_seconds: float) -> None:
        nonlocal calls
        calls += 1
        if calls >= 2:
            blocked.set()
            gate.wait(timeout=10)

    return _sleep


def _make_client(
    tmp_path: Path,
    *,
    sleep: Callable[[float], None] | None = None,
    ocr_raises: bool = False,
    factory_raises: bool = False,
) -> TestClient:
    """A real controller + real runner over faked owned seams, served by create_app."""
    db_path = _harvest_db(tmp_path)
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = _RecordingClient()

    def runner_factory(config: HarvestConfig, should_stop: Callable[[], bool]) -> HarvestRunner:
        if factory_raises:
            raise RuntimeError("no Dofus window")

        def ocr(image: Image.Image, lang: str, near: tuple[int, int] | None = None) -> str:
            if ocr_raises:
                raise ValueError("ocr exploded")
            return "ble faucher"  # every visited cell is available

        return HarvestRunner(
            client=client,
            capture=lambda: Image.new("RGB", (10, 10), GREEN),
            db=ResourceDatabase(db_path),
            config=config,
            ocr=ocr,
            sleep=sleep if sleep is not None else (lambda _s: None),
            grid=grid,
            combat_detect=lambda image: False,
            should_stop=should_stop,
        )

    controller = HarvestRunController(db_path=str(db_path), runner_factory=runner_factory)
    # The studio ports the bot routes never touch; the bot surface is what we test.
    app = create_app(
        MagicMock(), MagicMock(), Path("missing-icons"), runs=controller,
        studio_dist=Path("missing-dist"),
    )
    return TestClient(app)


def _wait_for_state(client: TestClient, states: tuple[str, ...], timeout: float = 5.0) -> dict:
    """Poll the run endpoint until the run reaches one of ``states``."""
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = client.get("/api/bot/runs/current").json()
        if last["state"] in states:
            return last
        time.sleep(0.01)
    raise AssertionError(f"run never reached {states}; last snapshot: {last}")


def _wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition never met within the timeout")


# ------------------------------------------------------------- path mode (016)


class _FakeMoveClient:
    """The map-transition seam: records the sequence of move(direction) calls."""

    def __init__(self) -> None:
        self.moves: list[Direction] = []

    def move(self, direction: Direction) -> None:
        self.moves.append(direction)


def _path_harvest_db(tmp_path: Path) -> Path:
    """Three-map fixture for path runs: 10@(6,-29) holds 289, 11@(6,-28) holds
    400, 12@(5,-28) is transit (no cells). Mirrors ``_harvest_db``'s shape."""
    path = tmp_path / "path_db.sqlite"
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
        conn.execute("INSERT INTO maps VALUES (11, 1, 6, -28, 1)")
        conn.execute("INSERT INTO maps VALUES (12, 1, 5, -28, 1)")
        conn.execute("INSERT INTO interactions VALUES (10, 1, 10, 1, 100)")
        conn.execute("INSERT INTO interactions VALUES (11, 1, 10, 1, 102)")
        conn.execute("INSERT INTO resources VALUES (289, 'Wheat', 'Blé')")
        conn.execute("INSERT INTO resources VALUES (400, 'Barley', 'Orge')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (100, 289, 'PROBABLE', 0.9, 'now')")
        conn.execute("INSERT INTO gfx_resource_mapping VALUES (102, 400, 'PROBABLE', 0.9, 'now')")
    return path


#: A 015-shaped path over the fixture: 10 -(south)-> 11 -(west)-> 12 (transit).
_PATH_REQUEST = {
    "path": [
        {
            "map_id": 10,
            "world_map": 1,
            "pos_x": 6,
            "pos_y": -29,
            "item_ids": [289],
            "direction": "south",
        },
        {
            "map_id": 11,
            "world_map": 1,
            "pos_x": 6,
            "pos_y": -28,
            "item_ids": [400],
            "direction": "west",
        },
        {
            "map_id": 12,
            "world_map": 1,
            "pos_x": 5,
            "pos_y": -28,
            "item_ids": [],
            "direction": None,
        },
    ],
    "item_ids": [289, 400],
}


def _make_path_client(
    tmp_path: Path,
    *,
    sleep: Callable[[float], None] | None = None,
    path_factory_raises: bool = False,
) -> tuple[TestClient, _FakeMoveClient]:
    """A real controller + real PathRunner over faked seams, served by create_app.

    The per-map harvest is the real ``HarvestRunner`` over the same fakes as
    ``_make_client``; the map transitions are a fake ``MoveClient`` + the
    injectable sleep/rng.
    """
    db_path = _path_harvest_db(tmp_path)
    grid = DofusGridMapper(ViewportConfig(1920, 1080))
    client = _RecordingClient()
    move_client = _FakeMoveClient()

    def runner_factory(config: HarvestConfig, should_stop: Callable[[], bool]) -> HarvestRunner:
        def ocr(image: Image.Image, lang: str, near: tuple[int, int] | None = None) -> str:
            return "ble faucher"  # every visited cell is available

        return HarvestRunner(
            client=client,
            capture=lambda: Image.new("RGB", (10, 10), GREEN),
            db=ResourceDatabase(db_path),
            config=config,
            ocr=ocr,
            sleep=sleep if sleep is not None else (lambda _s: None),
            grid=grid,
            combat_detect=lambda image: False,
            should_stop=should_stop,
        )

    def path_runner_factory(
        config: PathRunConfig,
        should_stop: Callable[[], bool],
        on_progress: Callable[[int, PathRunStep], None],
    ) -> PathRunner:
        if path_factory_raises:
            raise RuntimeError("no Dofus window")
        return PathRunner(
            config=config,
            move_client=move_client,
            harvest_factory=runner_factory,
            sleep=sleep if sleep is not None else (lambda _s: None),
            rng=random.Random(1),
            should_stop=should_stop,
            on_progress=on_progress,
        )

    controller = HarvestRunController(
        db_path=str(db_path),
        runner_factory=runner_factory,
        path_runner_factory=path_runner_factory,
    )
    app = create_app(
        MagicMock(), MagicMock(), Path("missing-icons"), runs=controller,
        studio_dist=Path("missing-dist"),
    )
    return TestClient(app), move_client


def test_current_run_is_idle_initially(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    response = client.get("/api/bot/runs/current")
    assert response.status_code == 200
    assert response.json() == {
        "state": "idle",
        "map_x": None,
        "map_y": None,
        "result": None,
        "error": None,
        "map_id": None,
        "map_index": None,
        "map_count": None,
    }


def test_start_returns_running_and_completes(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "running"
    assert body["map_x"] == 6
    assert body["map_y"] == -29
    assert body["result"] is None
    assert body["error"] is None

    done = _wait_for_state(client, ("completed",))
    assert done["result"] == {"available": 2, "harvested": 2, "rounds": 2}
    assert done["error"] is None
    # EC-2: a terminal run cannot be stopped.
    assert client.post("/api/bot/runs/stop").status_code == 409


def test_start_with_item_ids_filters_the_sweep(tmp_path: Path) -> None:
    # The optional resource filter gates the harvest, not the scan: every
    # interactive cell is visited and its discovery recorded, but only the
    # selected resource (400, cell 20) is harvested; 289 is discovered and
    # skipped. The request travels schema -> controller -> config -> runner
    # through the production entry point.
    client = _make_client(tmp_path)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29, "item_ids": [400]})
    assert response.status_code == 200
    assert response.json()["state"] == "running"

    done = _wait_for_state(client, ("completed",))
    assert done["result"] == {"available": 1, "harvested": 1, "rounds": 2}
    assert done["error"] is None
    # The snapshot keeps its shape: the request filter is not echoed (the
    # progress fields are null in single-map mode).
    assert set(done) == {
        "state",
        "map_x",
        "map_y",
        "result",
        "error",
        "map_id",
        "map_index",
        "map_count",
    }


def test_start_with_null_item_ids_sweeps_everything(tmp_path: Path) -> None:
    # Backward compatibility: an explicit null behaves like an omitted field —
    # every resource the database lists on the map is swept.
    client = _make_client(tmp_path)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29, "item_ids": None})
    assert response.status_code == 200

    done = _wait_for_state(client, ("completed",))
    assert done["result"] == {"available": 2, "harvested": 2, "rounds": 2}


def test_start_with_empty_item_ids_is_unprocessable(tmp_path: Path) -> None:
    # Launching with nothing selected is a client mistake: 422, no run started.
    client = _make_client(tmp_path)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29, "item_ids": []})
    assert response.status_code == 422
    assert client.get("/api/bot/runs/current").json()["state"] == "idle"


def test_start_with_non_int_item_ids_is_unprocessable(tmp_path: Path) -> None:
    # Boundary int coercion rejects non-integer selections with a 422.
    client = _make_client(tmp_path)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29, "item_ids": ["abc"]})
    assert response.status_code == 422
    assert client.get("/api/bot/runs/current").json()["state"] == "idle"


def test_start_while_running_is_conflict(tmp_path: Path) -> None:
    gate = threading.Event()
    client = _make_client(tmp_path, sleep=_blocking_sleep(gate))
    first = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert first.status_code == 200
    _wait_for_state(client, ("running",))

    second = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert second.status_code == 409
    assert second.json()["detail"] == "a harvest run is already active"

    gate.set()
    _wait_for_state(client, ("completed",))


def test_stop_ends_run_as_stopped_with_partial_result(tmp_path: Path) -> None:
    gate = threading.Event()
    blocked = threading.Event()
    client = _make_client(tmp_path, sleep=_gated_sleep(gate, blocked))
    client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    # The worker harvested its first cell and is parked in the inter-harvest wait.
    _wait_until(blocked.is_set)

    stopping = client.post("/api/bot/runs/stop")
    assert stopping.status_code == 200
    assert stopping.json()["state"] == "stopping"

    gate.set()
    stopped = _wait_for_state(client, ("stopped", "completed"))
    assert stopped["state"] == "stopped"
    assert stopped["result"] == {"available": 1, "harvested": 1, "rounds": 1}
    assert stopped["map_x"] == 6
    assert stopped["error"] is None

    # The run ended on a terminal state: a new one is accepted and runs to completion.
    restarted = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert restarted.status_code == 200
    assert restarted.json()["state"] == "running"
    _wait_for_state(client, ("completed",))


def test_stop_when_idle_is_conflict(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    response = client.post("/api/bot/runs/stop")
    assert response.status_code == 409
    assert response.json()["detail"] == "no harvest run is active"


def test_runner_failure_surfaces_as_error(tmp_path: Path) -> None:
    client = _make_client(tmp_path, ocr_raises=True)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert response.status_code == 200

    failed = _wait_for_state(client, ("error",))
    assert failed["error"] == "ocr exploded"
    assert failed["result"] is None
    assert failed["map_x"] == 6
    # A failed run is terminal: starting again is accepted.
    assert client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29}).status_code == 200


def test_factory_failure_surfaces_as_error(tmp_path: Path) -> None:
    # The factory runs inside the worker: its failure is a run failure, not a 500.
    client = _make_client(tmp_path, factory_raises=True)
    response = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert response.status_code == 200

    failed = _wait_for_state(client, ("error",))
    assert failed["error"] == "no Dofus window"
    assert failed["result"] is None


def test_start_requires_coordinates(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    assert client.post("/api/bot/runs", json={}).status_code == 422
    assert client.post("/api/bot/runs", json={"map_x": "six", "map_y": -29}).status_code == 422
    # A rejected start never touched the run state.
    assert client.get("/api/bot/runs/current").json()["state"] == "idle"


def test_path_start_runs_the_whole_path(tmp_path: Path) -> None:
    # AC-1/AC-3/AC-5/AC-6: a path start returns the running snapshot with the
    # first map's progress; the pass harvests every map, moves exactly the
    # carried directions (south, west — none after the last map) and finishes
    # with the aggregated result and the progress at the last map.
    client, move_client = _make_path_client(tmp_path)
    response = client.post("/api/bot/runs", json=_PATH_REQUEST)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "running"
    assert body["map_index"] == 1
    assert body["map_count"] == 3
    assert body["map_id"] == 10
    assert body["map_x"] == 6
    assert body["map_y"] == -29
    assert body["result"] is None
    assert body["error"] is None

    done = _wait_for_state(client, ("completed",))
    assert done["result"] == {"available": 2, "harvested": 2, "rounds": 2}
    assert done["map_index"] == 3
    assert done["map_id"] == 12
    assert done["map_x"] == 5
    assert done["map_y"] == -28
    assert done["error"] is None
    assert move_client.moves == [Direction.SOUTH, Direction.WEST]
    # A terminal run cannot be stopped (409 semantics unchanged across modes).
    assert client.post("/api/bot/runs/stop").status_code == 409


def test_start_while_path_running_is_conflict(tmp_path: Path) -> None:
    # AC-8: the 409 machinery is mode-agnostic — a single-map start AND a
    # second path start are both rejected while a path run is active.
    gate = threading.Event()
    client, _ = _make_path_client(tmp_path, sleep=_blocking_sleep(gate))
    first = client.post("/api/bot/runs", json=_PATH_REQUEST)
    assert first.status_code == 200
    _wait_for_state(client, ("running",))

    second = client.post("/api/bot/runs", json={"map_x": 6, "map_y": -29})
    assert second.status_code == 409
    assert second.json()["detail"] == "a harvest run is already active"

    second_path = client.post("/api/bot/runs", json=_PATH_REQUEST)
    assert second_path.status_code == 409
    assert second_path.json()["detail"] == "a harvest run is already active"

    gate.set()
    _wait_for_state(client, ("completed",))


def test_stop_mid_path_run_is_stopped(tmp_path: Path) -> None:
    # AC-4: a stop lands while map 1 is being harvested (between cells); the
    # pass ends at its checkpoint before any move: stopping -> stopped, the
    # partial result, the progress frozen at map 1, no further moves.
    gate = threading.Event()
    blocked = threading.Event()
    client, move_client = _make_path_client(tmp_path, sleep=_gated_sleep(gate, blocked))
    client.post("/api/bot/runs", json=_PATH_REQUEST)
    # The worker harvested map 1's only cell and is parked in the wait after it.
    _wait_until(blocked.is_set)

    stopping = client.post("/api/bot/runs/stop")
    assert stopping.status_code == 200
    assert stopping.json()["state"] == "stopping"

    gate.set()
    stopped = _wait_for_state(client, ("stopped", "completed"))
    assert stopped["state"] == "stopped"
    assert stopped["result"] == {"available": 1, "harvested": 1, "rounds": 1}
    assert stopped["map_index"] == 1
    assert stopped["error"] is None
    assert move_client.moves == []


def test_path_boundary_rejections(tmp_path: Path) -> None:
    # AC-9/EC-1/EC-2/EC-3: an empty path, an over-cap path, a request carrying
    # both modes and an unknown field are all 422s that never start a run.
    client, _ = _make_path_client(tmp_path)
    assert client.post("/api/bot/runs", json={"path": [], "item_ids": [289]}).status_code == 422
    # Feature 021: the cap counts DISTINCT harvest steps, not entries — 31
    # distinct harvest maps exceed MAX_ROUTE_STEPS (revisiting one map with
    # repeated entries is transit-like and stays valid, cf. test_path_run.py).
    over_cap = {
        "path": [
            {
                "map_id": 10 + i,
                "world_map": 1,
                "pos_x": 6,
                "pos_y": -29,
                "item_ids": [289],
                "direction": "south",
            }
            for i in range(31)
        ],
        "item_ids": [289],
    }
    assert client.post("/api/bot/runs", json=over_cap).status_code == 422
    both_modes = {**_PATH_REQUEST, "map_x": 6, "map_y": -29}
    assert client.post("/api/bot/runs", json=both_modes).status_code == 422
    unknown = {"map_x": 6, "map_y": -29, "unknown": 1}
    assert client.post("/api/bot/runs", json=unknown).status_code == 422
    # A rejected start never touched the run state.
    assert client.get("/api/bot/runs/current").json()["state"] == "idle"


def test_path_start_accepts_pass_through_waypoint_flags(tmp_path: Path) -> None:
    # AC-a (feature 022): the generated subset-route shape 021 rejected — 35
    # distinct harvest maps, but only 30 are planned waypoints; the walk's 5
    # bonus pass-throughs keep their item_ids with is_waypoint=False. The run
    # boundary counts planned stops: the route launches (200, not 422).
    client, _ = _make_path_client(tmp_path)
    path = [
        {
            "map_id": 10 + i,
            "world_map": 1,
            "pos_x": 6,
            "pos_y": -29 - i,
            "item_ids": [289],
            "is_waypoint": i < 30,
            "direction": "south",
        }
        for i in range(35)
    ]
    response = client.post("/api/bot/runs", json={"path": path, "item_ids": [289]})
    assert response.status_code == 200
    assert response.json()["state"] == "running"


def test_path_factory_failure_surfaces_as_error(tmp_path: Path) -> None:
    # EC-9: the path factory runs inside the worker: its failure is the run
    # error state (not a 500), with the progress preserved at the first map.
    client, _ = _make_path_client(tmp_path, path_factory_raises=True)
    response = client.post("/api/bot/runs", json=_PATH_REQUEST)
    assert response.status_code == 200

    failed = _wait_for_state(client, ("error",))
    assert failed["error"] == "no Dofus window"
    assert failed["result"] is None
    assert failed["map_index"] == 1
    assert failed["map_id"] == 10
    # A failed run is terminal: starting again is accepted.
    assert client.post("/api/bot/runs", json=_PATH_REQUEST).status_code == 200
