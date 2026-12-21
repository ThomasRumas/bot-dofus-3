"""Tests for the path-generation API (feature 015).

Two layers: unit tests drive ``generate_route`` directly over in-memory
fixtures — including hop-quality comparisons against brute-force optima — and
contract tests drive ``POST /api/path`` through the production entry point
(``build_studio_app`` + TestClient). The real-data tests pin position→map
resolution, route validity and the rejections against the local dofus-maps /
SQLite cache when present (``data/`` is gitignored — they skip elsewhere).
"""

from __future__ import annotations

import json
import sqlite3
from collections import deque
from itertools import pairwise, permutations
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, seed
from hypothesis import strategies as st

from bot_dofus_3.application.pathing import MAX_ROUTE_MAPS, generate_route
from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.bootstrap import StudioConfig, build_studio_app
from bot_dofus_3.domain.errors import NoHarvestPositions, RouteTooLong, UnreachableMaps
from bot_dofus_3.domain.movement import Direction
from bot_dofus_3.infrastructure.dofus_maps import DofusMapsLoader
from bot_dofus_3.infrastructure.studio_store import SqliteStudioStore

_DIRECTION_BY_DELTA = {(1, 0): "east", (-1, 0): "west", (0, 1): "south", (0, -1): "north"}


def _expected_direction(a: dict[str, Any], b: dict[str, Any]) -> str:
    """The direction a coordinate delta encodes (farm_example: y+1 = south)."""
    return _DIRECTION_BY_DELTA[(b["pos_x"] - a["pos_x"], b["pos_y"] - a["pos_y"])]


# --------------------------------------------------------------------- fakes


class _FakeStore:
    """The two StudioStore reads generate_route uses, over in-memory rows."""

    def __init__(self, world_maps: list[dict[str, Any]], scrolls: list[dict[str, Any]]) -> None:
        self._world_maps = world_maps
        self._scrolls = scrolls

    def world_maps(self, world: int) -> list[dict[str, Any]]:
        return self._world_maps

    def scroll_actions(self) -> list[dict[str, Any]]:
        return self._scrolls


class _FakeMaps:
    """DofusMaps.harvest over in-memory positions."""

    def __init__(self, harvest: dict[int, list[dict[str, Any]]]) -> None:
        self._harvest = harvest

    def harvest(self, world: int) -> list[dict[str, Any]]:
        return self._harvest.get(world, [])


def _rows(*specs: tuple[int, int, int]) -> list[dict[str, Any]]:
    """map_information rows of world 1: (map_id, pos_x, pos_y)."""
    return [{"map_id": i, "world_map": 1, "pos_x": x, "pos_y": y} for i, x, y in specs]


def _harvest(*specs: tuple[int, int, int]) -> dict[int, list[dict[str, Any]]]:
    """harvest positions of world 1: (x, y, itemId)."""
    return {1: [{"x": x, "y": y, "itemId": item, "count": 1} for x, y, item in specs]}


def _scroll(source: int, **edges: int) -> dict[str, Any]:
    """One map_scroll_action row: east=/south=/west=/north= target map ids."""
    row: dict[str, Any] = {
        "id": source,
        "right_exists": 0,
        "bottom_exists": 0,
        "left_exists": 0,
        "top_exists": 0,
        "right_map_id": 0,
        "bottom_map_id": 0,
        "left_map_id": 0,
        "top_map_id": 0,
    }
    column = {"east": "right", "south": "bottom", "west": "left", "north": "top"}
    for direction, target in edges.items():
        row[f"{column[direction]}_exists"] = 1
        row[f"{column[direction]}_map_id"] = target
    return row


def _generate(
    rows: list[dict[str, Any]],
    harvest: dict[int, list[dict[str, Any]]],
    item_ids: list[int],
    scrolls: list[dict[str, Any]] | None = None,
    world: int = 1,
) -> dict[str, Any]:
    # The fakes implement only the port subset generate_route touches.
    store = cast(StudioStore, _FakeStore(rows, list(scrolls or [])))
    maps = cast(DofusMaps, _FakeMaps(harvest))
    return generate_route(store, maps, world, item_ids)


# ------------------------------------------------- brute-force references


def _coord_adjacency(rows: list[dict[str, Any]]) -> dict[int, set[int]]:
    """Coordinate-only adjacency of a world fixture (the property graphs)."""
    by_coord: dict[tuple[int, int], list[int]] = {}
    for r in rows:
        by_coord.setdefault((r["pos_x"], r["pos_y"]), []).append(r["map_id"])
    adj = {r["map_id"]: set() for r in rows}
    for r in rows:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for n in by_coord.get((r["pos_x"] + dx, r["pos_y"] + dy), []):
                adj[r["map_id"]].add(n)
    return adj


def _distances(adj: dict[int, set[int]], start: int) -> dict[int, int]:
    dist = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for n in adj[node]:
            if n not in dist:
                dist[n] = dist[node] + 1
                queue.append(n)
    return dist


def _brute_force_hops(targets: list[int], adj: dict[int, set[int]]) -> int:
    """Exact optimum for small target sets: min over all orderings of the
    summed pairwise shortest-path hops (a walk always starts at a target)."""
    dists = {t: _distances(adj, t) for t in targets}
    return min(
        sum(dists[a][b] for a, b in pairwise(order)) for order in permutations(targets)
    )


def _dp_hops(targets: list[int], adj: dict[int, set[int]]) -> int:
    """Exact optimum via Held-Karp (permutations explode past ~8 targets)."""
    dists = {t: _distances(adj, t) for t in targets}
    n = len(targets)
    inf = float("inf")
    dp: list[list[float]] = [[inf] * n for _ in range(1 << n)]
    for i in range(n):
        dp[1 << i][i] = 0
    for mask in range(1 << n):
        for last in range(n):
            current = dp[mask][last]
            if current == inf or not (mask >> last) & 1:
                continue
            for nxt in range(n):
                if (mask >> nxt) & 1:
                    continue
                nm = mask | (1 << nxt)
                cand = current + dists[targets[last]][targets[nxt]]
                if cand < dp[nm][nxt]:
                    dp[nm][nxt] = cand
    return int(min(dp[(1 << n) - 1]))


# ----------------------------------------------------------------- unit tests


def test_route_shape_directions_and_last_step_null() -> None:
    # L-shaped route: (0,0) -> (1,0) transit -> (1,1); x+1 = east, y+1 = south.
    rows = _rows((10, 0, 0), (11, 1, 0), (12, 1, 1))
    route = _generate(rows, _harvest((0, 0, 500), (1, 1, 500)), [500])
    assert route["map_count"] == 3 == len(route["maps"])
    assert [(m["map_id"], m["direction"]) for m in route["maps"]] == [
        (10, "east"),
        (11, "south"),
        (12, None),
    ]


def test_direction_convention_matches_farm_example() -> None:
    # farm_example.json: (6,-29) -> south -> (6,-28): y+1 = south.
    rows = _rows((10, 6, -29), (11, 6, -28))
    route = _generate(rows, _harvest((6, -29, 500), (6, -28, 500)), [500])
    assert route["maps"][0]["direction"] == "south"


def test_coverage_item_ids_and_transit() -> None:
    rows = _rows((10, 0, 0), (11, 1, 0), (12, 2, 0))
    # Map 10 also holds an UNSELECTED item (498); map 12 holds two selected.
    harvest = _harvest((0, 0, 500), (0, 0, 498), (2, 0, 501), (2, 0, 499))
    route = _generate(rows, harvest, [499, 500, 501])
    by_id = {m["map_id"]: m for m in route["maps"]}
    assert by_id[10]["item_ids"] == [500]  # unselected 498 filtered out
    assert by_id[11]["item_ids"] == []  # transit map
    assert by_id[12]["item_ids"] == [499, 501]  # sorted, selected only
    assert [m["map_id"] for m in route["maps"]] == [10, 11, 12]


def test_all_four_directions_follow_coordinate_deltas() -> None:
    # Cross around (0,0); targets on every arm end.
    rows = _rows((1, 0, 0), (2, 1, 0), (3, -1, 0), (4, 0, 1), (5, 0, -1))
    harvest = _harvest((1, 0, 7), (2, 0, 7), (-1, 0, 7), (0, 1, 7), (0, -1, 7))
    route = _generate(rows, harvest, [7])
    for a, b in pairwise(route["maps"]):
        assert abs(a["pos_x"] - b["pos_x"]) + abs(a["pos_y"] - b["pos_y"]) == 1
        assert a["direction"] == _expected_direction(a, b)
    assert route["maps"][-1]["direction"] is None


def test_single_target_route() -> None:
    rows = _rows((10, 0, 0), (11, 1, 0))
    route = _generate(rows, _harvest((0, 0, 500)), [500])
    assert route == {
        "maps": [
            {
                "map_id": 10,
                "world_map": 1,
                "pos_x": 0,
                "pos_y": 0,
                "item_ids": [500],
                "direction": None,
            }
        ],
        "map_count": 1,
    }


def test_duplicate_coordinates_resolve_to_lowest_map_id() -> None:
    # Two maps share (5,5); rows arrive out of order — the lowest id wins.
    harvest = _harvest((5, 5, 500))
    route = _generate(_rows((21, 5, 5), (20, 5, 5), (22, 6, 5)), harvest, [500])
    assert route["maps"][0]["map_id"] == 20
    assert _generate(_rows((20, 5, 5), (21, 5, 5), (22, 6, 5)), harvest, [500]) == route


def test_offmap_positions_skipped_when_others_resolve() -> None:
    rows = _rows((10, 0, 0), (11, 1, 0))
    route = _generate(rows, _harvest((99, 99, 500), (0, 0, 500)), [500])
    assert [m["map_id"] for m in route["maps"]] == [10]


def test_scroll_cross_world_and_self_edges_are_excluded() -> None:
    rows = _rows((10, 0, 0), (11, 1, 0))
    scrolls = [_scroll(10, east=99), _scroll(10, west=10)]  # 99: not in world; 10: self
    route = _generate(rows, _harvest((0, 0, 500), (1, 0, 500)), [500], scrolls)
    assert [m["map_id"] for m in route["maps"]] == [10, 11]


def test_scroll_only_diagonal_edge_is_routable() -> None:
    # (0,0) and (1,1) are NOT coordinate-adjacent; a scroll edge connects them.
    rows = _rows((10, 0, 0), (11, 1, 1))
    route = _generate(rows, _harvest((0, 0, 500), (1, 1, 500)), [500], [_scroll(10, east=11)])
    assert [m["map_id"] for m in route["maps"]] == [10, 11]
    assert route["maps"][0]["direction"] == "east"  # the scroll flag, not a delta


def test_scroll_flag_directions() -> None:
    # Each scroll flag pins its own direction — a swap in the flag→direction
    # mapping fails here instead of silently misdirecting production steps.
    cases = (("east", "east"), ("south", "south"), ("west", "west"), ("north", "north"))
    for flag, expected in cases:
        rows = _rows((10, 0, 0), (11, 7, 7))  # (7,7) is not coordinate-adjacent to (0,0)
        route = _generate(
            rows, _harvest((0, 0, 500), (7, 7, 500)), [500], [_scroll(10, **{flag: 11})]
        )
        assert [m["map_id"] for m in route["maps"]] == [10, 11]
        assert route["maps"][0]["direction"] == expected


def test_no_harvest_positions_rejects() -> None:
    rows = _rows((10, 0, 0), (11, 1, 0))
    # Unknown item: no position carries it.
    with pytest.raises(NoHarvestPositions):
        _generate(rows, _harvest((0, 0, 500)), [999])
    # World without any harvest rows.
    with pytest.raises(NoHarvestPositions):
        _generate(rows, {}, [500], world=2)
    # Every position resolves to no map.
    with pytest.raises(NoHarvestPositions):
        _generate(rows, _harvest((50, 50, 500)), [500])


def test_unreachable_targets_reject() -> None:
    # Two components: (0,0)-(1,0) and (5,5)-(6,5); one target in each.
    rows = _rows((10, 0, 0), (11, 1, 0), (20, 5, 5), (21, 6, 5))
    with pytest.raises(UnreachableMaps) as excinfo:
        _generate(rows, _harvest((0, 0, 500), (5, 5, 500)), [500])
    assert "unreachable" in str(excinfo.value)


def test_too_long_lower_bound_when_targets_exceed_cap() -> None:
    rows = _rows(*[(100 + i, i, 0) for i in range(MAX_ROUTE_MAPS + 1)])
    harvest = _harvest(*[(i, 0, 500) for i in range(MAX_ROUTE_MAPS + 1)])
    with pytest.raises(RouteTooLong) as excinfo:
        _generate(rows, harvest, [500])
    message = str(excinfo.value)
    assert f"needs {MAX_ROUTE_MAPS + 1} maps, max {MAX_ROUTE_MAPS}" in message
    assert "narrow your resources or zone" in message


def test_too_long_computed_walk_when_transit_breaches_cap() -> None:
    # Two targets 60 hops apart: the target count is fine, the walk is not.
    rows = _rows(*[(100 + i, i, 0) for i in range(61)])
    with pytest.raises(RouteTooLong) as excinfo:
        _generate(rows, _harvest((0, 0, 500), (60, 0, 500)), [500])
    assert "needs 61 maps, max 50" in str(excinfo.value)


def test_determinism_and_item_order_irrelevance() -> None:
    rows = _rows((10, 0, 0), (11, 1, 0), (12, 2, 0), (13, 0, 1), (14, 0, 2))
    harvest = _harvest((0, 0, 500), (2, 0, 501), (0, 2, 500))
    a = _generate(rows, harvest, [500, 501])
    b = _generate(rows, harvest, [501, 500])
    c = _generate(rows, harvest, [500, 501])
    assert a == b == c


def test_star_walk_revisits_hub() -> None:
    # Hub (0,0) + three leaves: the hop-optimal walk passes the hub twice.
    rows = _rows((1, 0, 0), (2, 1, 0), (3, -1, 0), (4, 0, 1))
    route = _generate(rows, _harvest((1, 0, 500), (-1, 0, 500), (0, 1, 500)), [500])
    ids = [m["map_id"] for m in route["maps"]]
    assert ids.count(1) == 2  # the hub is revisited
    assert len(route["maps"]) == 5  # 4 hops + start: optimal for 3 leaves
    assert set(ids) == {1, 2, 3, 4}


def test_hop_quality_matches_brute_force_on_small_graphs() -> None:
    graphs = {
        "grid3x3_corners_plus_center": (
            _rows(*[(10 + r * 3 + c, c, r) for r in range(3) for c in range(3)]),
            [(0, 0), (2, 0), (0, 2), (2, 2), (1, 1)],
        ),
        "line_spaced_targets": (
            _rows(*[(10 + i, i, 0) for i in range(7)]),
            [(0, 0), (2, 0), (4, 0), (6, 0)],
        ),
        "greedy_trap": (
            # Nearest-neighbour from the median start starts [3,2,6]-wise (5
            # hops); 2-opt must find the [2,3,6] ordering (4 hops).
            _rows(*[(10 + i, i, 0) for i in range(7)]),
            [(2, 0), (3, 0), (6, 0)],
        ),
        "star_leaves": (
            _rows((1, 0, 0), (2, 1, 0), (3, -1, 0), (4, 0, 1)),
            [(1, 0), (-1, 0), (0, 1)],
        ),
    }
    for name, (rows, target_positions) in graphs.items():
        harvest = _harvest(*[(x, y, 500) for x, y in target_positions])
        route = _generate(rows, harvest, [500])
        targets = sorted(
            {r["map_id"] for r in rows if (r["pos_x"], r["pos_y"]) in target_positions}
        )
        adj = _coord_adjacency(rows)
        assert set(targets) <= {m["map_id"] for m in route["maps"]}, name
        for a, b in pairwise(route["maps"]):
            assert abs(a["pos_x"] - b["pos_x"]) + abs(a["pos_y"] - b["pos_y"]) == 1, name
        assert len(route["maps"]) - 1 == _brute_force_hops(targets, adj), name


def test_hop_quality_matches_dp_optimum_on_ten_targets() -> None:
    rows = _rows(*[(10 + r * 4 + c, c, r) for r in range(4) for c in range(4)])
    cells = [(c, r) for r in range(4) for c in range(4)][:10]
    harvest = _harvest(*[(x, y, 500) for x, y in cells])
    route = _generate(rows, harvest, [500])
    targets = sorted(
        {r["map_id"] for r in rows if (r["pos_x"], r["pos_y"]) in cells}
    )
    assert len(targets) == 10
    # NN + 2-opt reaches the exact optimum here — pin it, not just a bound.
    assert len(route["maps"]) - 1 == _dp_hops(targets, _coord_adjacency(rows))


def test_direction_enum_values_match_schema_literals() -> None:
    # PathStep's Literal mirrors Direction; drift fails here, not at runtime.
    assert {d.value for d in Direction} == {"north", "south", "east", "west"}


# ------------------------------------------------------------- hypothesis


@st.composite
def _random_world(draw):
    coords = draw(
        st.lists(st.tuples(st.integers(-3, 3), st.integers(-3, 3)), min_size=1, max_size=20)
    )
    unique = list(dict.fromkeys(coords))
    rows = _rows(*[(1000 + i, x, y) for i, (x, y) in enumerate(unique)])
    picks = draw(
        st.lists(st.tuples(st.sampled_from(unique), st.integers(1, 3)), min_size=1, max_size=8)
    )
    harvest = _harvest(*[(x, y, item) for (x, y), item in picks])
    return rows, harvest, sorted({item for _, item in picks})


@seed(20261221)
@given(_random_world())
def test_property_route_invariants_on_random_worlds(world) -> None:
    rows, harvest, items = world
    try:
        route = _generate(rows, harvest, items)
    except (NoHarvestPositions, RouteTooLong, UnreachableMaps):
        return  # documented rejections; the invariants apply to produced routes
    assert route == _generate(rows, harvest, items)  # determinism
    assert route["map_count"] == len(route["maps"]) <= MAX_ROUTE_MAPS
    id_by_coord: dict[tuple[int, int], int] = {}
    for r in sorted(rows, key=lambda r: r["map_id"]):
        id_by_coord.setdefault((r["pos_x"], r["pos_y"]), r["map_id"])
    targets = {id_by_coord[(p["x"], p["y"])] for p in harvest[1]}
    assert targets <= {m["map_id"] for m in route["maps"]}  # coverage
    for a, b in pairwise(route["maps"]):
        assert abs(a["pos_x"] - b["pos_x"]) + abs(a["pos_y"] - b["pos_y"]) == 1
        assert a["direction"] == _expected_direction(a, b)
    assert route["maps"][-1]["direction"] is None


# --------------------------------------------------------- contract tests

SCHEMA = """
CREATE TABLE map_information (id INTEGER PRIMARY KEY, world_map INTEGER, pos_x INTEGER, pos_y INTEGER, sub_area_id INTEGER);
CREATE TABLE map_scroll_action (id INTEGER, right_exists INTEGER, bottom_exists INTEGER, left_exists INTEGER, top_exists INTEGER, right_map_id INTEGER, bottom_map_id INTEGER, left_map_id INTEGER, top_map_id INTEGER);
"""


def _client(
    tmp_path: Path,
    rows: list[tuple[int, int, int]],
    scrolls: list[dict[str, Any]] | None = None,
    harvest_by_world: dict[str, Any] | None = None,
) -> TestClient:
    """The production app (build_studio_app) over a minimal two-table fixture."""
    db = tmp_path / "db.sqlite"
    with sqlite3.connect(db) as conn:
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO map_information VALUES (?, ?, ?, ?, 1)",
            [(i, 1, x, y) for i, x, y in rows],
        )
        conn.executemany(
            "INSERT INTO map_scroll_action VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    s["id"],
                    s["right_exists"],
                    s["bottom_exists"],
                    s["left_exists"],
                    s["top_exists"],
                    s["right_map_id"],
                    s["bottom_map_id"],
                    s["left_map_id"],
                    s["top_map_id"],
                )
                for s in scrolls or ()
            ],
        )
    harvest = tmp_path / "harvest.json"
    harvest.write_text(json.dumps(harvest_by_world or {}))
    cfg = StudioConfig(
        db_path=db,
        dofus_maps=harvest,
        dofus_resources=tmp_path / "missing-resources.json",
        dofus_worldmaps=tmp_path / "missing-worldmaps.json",
        dofus_tiles=tmp_path / "missing-tiles.json",
        studio_dist=tmp_path / "missing-dist",
    )
    return TestClient(build_studio_app(cfg))


def test_path_endpoint_returns_ordered_route(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        rows=[(10, 0, 0), (11, 1, 0), (12, 1, 1)],
        harvest_by_world={"1": [[0, 0, 500, 1, 0], [1, 1, 500, 1, 0]]},
    )
    response = client.post("/api/path", json={"world": 1, "item_ids": [500]})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"maps", "map_count"}
    assert body["map_count"] == 3 == len(body["maps"])
    assert body["maps"] == [
        {
            "map_id": 10,
            "world_map": 1,
            "pos_x": 0,
            "pos_y": 0,
            "item_ids": [500],
            "direction": "east",
        },
        {
            "map_id": 11,
            "world_map": 1,
            "pos_x": 1,
            "pos_y": 0,
            "item_ids": [],
            "direction": "south",
        },
        {
            "map_id": 12,
            "world_map": 1,
            "pos_x": 1,
            "pos_y": 1,
            "item_ids": [500],
            "direction": None,
        },
    ]


def test_path_endpoint_uses_scroll_edges(tmp_path: Path) -> None:
    # (0,0) and (1,1) are not coordinate-adjacent; the scroll edge connects
    # them through the real store adapter.
    client = _client(
        tmp_path,
        rows=[(10, 0, 0), (11, 1, 1)],
        scrolls=[_scroll(10, east=11)],
        harvest_by_world={"1": [[0, 0, 500, 1, 0], [1, 1, 500, 1, 0]]},
    )
    response = client.post("/api/path", json={"world": 1, "item_ids": [500]})
    assert response.status_code == 200
    body = response.json()
    assert [m["map_id"] for m in body["maps"]] == [10, 11]
    assert body["maps"][0]["direction"] == "east"


def test_path_endpoint_is_deterministic(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        rows=[(10, 0, 0), (11, 1, 0), (12, 2, 0)],
        harvest_by_world={"1": [[0, 0, 500, 1, 0], [2, 0, 501, 1, 0]]},
    )
    a = client.post("/api/path", json={"world": 1, "item_ids": [500, 501]}).json()
    b = client.post("/api/path", json={"world": 1, "item_ids": [501, 500]}).json()
    c = client.post("/api/path", json={"world": 1, "item_ids": [500, 501]}).json()
    assert a == b == c


def test_path_endpoint_rejects_invalid_bodies(tmp_path: Path) -> None:
    client = _client(
        tmp_path, rows=[(10, 0, 0)], harvest_by_world={"1": [[0, 0, 500, 1, 0]]}
    )
    assert client.post("/api/path", json={"world": 1, "item_ids": []}).status_code == 422
    assert client.post("/api/path", json={"world": 1, "item_ids": ["abc"]}).status_code == 422
    assert client.post("/api/path", json={"item_ids": [500]}).status_code == 422
    assert client.post("/api/path", json={}).status_code == 422


def test_path_endpoint_no_positions_is_422(tmp_path: Path) -> None:
    client = _client(tmp_path, rows=[(10, 0, 0), (11, 1, 0)], harvest_by_world={})
    # World without harvest rows.
    response = client.post("/api/path", json={"world": 1, "item_ids": [500]})
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "none of the selected resources has a harvest position in world 1"
    )
    # Unknown world (no rows either).
    response = client.post("/api/path", json={"world": 2, "item_ids": [500]})
    assert response.status_code == 422
    assert "world 2" in response.json()["detail"]


def test_path_endpoint_too_long_is_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        rows=[(100 + i, i, 0) for i in range(61)],
        harvest_by_world={"1": [[0, 0, 500, 1, 0], [60, 0, 500, 1, 0]]},
    )
    response = client.post("/api/path", json={"world": 1, "item_ids": [500]})
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "covering the selection needs 61 maps, max 50 — narrow your resources or zone"
    )


def test_path_endpoint_unreachable_is_422(tmp_path: Path) -> None:
    client = _client(
        tmp_path,
        rows=[(10, 0, 0), (11, 1, 0), (20, 5, 5), (21, 6, 5)],
        harvest_by_world={"1": [[0, 0, 500, 1, 0], [5, 5, 500, 1, 0]]},
    )
    response = client.post("/api/path", json={"world": 1, "item_ids": [500]})
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "some target maps are unreachable from each other in world 1"
    )


# ------------------------------------------------------------- real data

REPO_DATA = Path(__file__).resolve().parents[2] / "data"
REAL_DB = REPO_DATA / "map_resources.sqlite"
REAL_HARVEST = REPO_DATA / "dofus_maps_harvest.json"
needs_real_data = pytest.mark.skipif(
    not (REAL_DB.exists() and REAL_HARVEST.exists()),
    reason="real data cache not present (data/ is gitignored)",
)


def _real_store_and_maps() -> tuple[SqliteStudioStore, DofusMapsLoader]:
    store = SqliteStudioStore(db_path=REAL_DB)
    maps = DofusMapsLoader(
        dofus_resources=REPO_DATA / "dofus_maps_resources.json",
        dofus_maps=REAL_HARVEST,
        dofus_worldmaps=REPO_DATA / "dofus_maps_worldmaps.json",
        dofus_tiles=REPO_DATA / "dofus_maps_tiles.json",
    )
    return store, maps


@needs_real_data
def test_real_db_single_position_route() -> None:
    # World 1, item 444: one harvest position (10, -19) on map 193200131.
    store, maps = _real_store_and_maps()
    route = generate_route(store, maps, 1, [444])
    assert route["maps"] == [
        {
            "map_id": 193200131,
            "world_map": 1,
            "pos_x": 10,
            "pos_y": -19,
            "item_ids": [444],
            "direction": None,
        }
    ]
    assert route["map_count"] == 1


@needs_real_data
def test_real_db_duplicate_coordinate_resolves_to_lowest_map_id() -> None:
    # Item 7032 holds a position at (25, -22), where five maps sit (205260292,
    # 207619084, 207620108, 207621132, 209456132): the route must use the
    # lowest id and never the duplicates.
    store, maps = _real_store_and_maps()
    route = generate_route(store, maps, 1, [7032])
    ids = {m["map_id"] for m in route["maps"]}
    assert route["map_count"] == 21
    assert 205260292 in ids
    assert not ids & {207619084, 207620108, 207621132, 209456132}


@needs_real_data
def test_real_db_route_is_adjacent_deterministic_and_covers_targets() -> None:
    # Item 16454: 8 harvest positions on 8 maps; the route covers them all
    # with adjacent, correctly-directed steps.
    store, maps = _real_store_and_maps()
    route = generate_route(store, maps, 1, [16454])
    assert route["map_count"] == 14
    targets = {156683, 157192, 157193, 157194, 157703, 157704, 159235, 159236}
    assert targets <= {m["map_id"] for m in route["maps"]}
    assert all(m["item_ids"] in ([], [16454]) for m in route["maps"])
    assert route["maps"][-1]["direction"] is None
    conn = sqlite3.connect(REAL_DB)
    conn.row_factory = sqlite3.Row
    for a, b in pairwise(route["maps"]):
        dx = b["pos_x"] - a["pos_x"]
        dy = b["pos_y"] - a["pos_y"]
        if abs(dx) + abs(dy) == 1:
            assert a["direction"] == _expected_direction(a, b)
        else:
            row = conn.execute(
                "SELECT right_exists, right_map_id, bottom_exists, bottom_map_id, "
                "left_exists, left_map_id, top_exists, top_map_id "
                "FROM map_scroll_action WHERE id = ?",
                (a["map_id"],),
            ).fetchone()
            assert row is not None, f"non-adjacent step {a['map_id']} -> {b['map_id']}"
            # The step's direction must match the row's flag — first match in
            # the router's right/bottom/left/top order.
            expected = next(
                (
                    direction
                    for exists, target, direction in (
                        (row["right_exists"], row["right_map_id"], "east"),
                        (row["bottom_exists"], row["bottom_map_id"], "south"),
                        (row["left_exists"], row["left_map_id"], "west"),
                        (row["top_exists"], row["top_map_id"], "north"),
                    )
                    if exists and target == b["map_id"]
                ),
                None,
            )
            assert a["direction"] == expected, (
                f"step {a['map_id']} -> {b['map_id']}: direction {a['direction']!r} "
                f"!= scroll flag {expected!r}"
            )
    assert route == generate_route(store, maps, 1, [16454])  # determinism


@needs_real_data
def test_real_db_disconnected_selection_is_rejected() -> None:
    # Items 313/442/444 hold positions in different world-1 graph components.
    store, maps = _real_store_and_maps()
    with pytest.raises(UnreachableMaps):
        generate_route(store, maps, 1, [313, 442, 444])


@needs_real_data
def test_real_db_over_cap_selection_is_rejected() -> None:
    # Item 289 (Blé) covers far more than the cap in world 1.
    store, maps = _real_store_and_maps()
    with pytest.raises(RouteTooLong) as excinfo:
        generate_route(store, maps, 1, [289])
    assert str(excinfo.value) == (
        "covering the selection needs 73 maps, max 50 — narrow your resources or zone"
    )
