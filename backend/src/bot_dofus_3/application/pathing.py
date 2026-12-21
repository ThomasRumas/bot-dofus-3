"""Path generation: one zone + selected resources → an ordered ≤50-map route.

Pure computation — no client, no game I/O. The route is a walk over the world's
map graph covering every map that holds a selected resource (dofus-maps harvest
positions), with the movement direction per step the bot replays as hotkeys.
Everything is deterministic (lowest-map-id tie-breaking, id-ordered scans) so
responses — and the tests pinning them — are stable.
"""

from __future__ import annotations

from collections import deque
from itertools import pairwise
from typing import Any

from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.domain.errors import NoHarvestPositions, RouteTooLong, UnreachableMaps
from bot_dofus_3.domain.movement import Direction

__all__ = ["MAX_ROUTE_MAPS", "generate_route"]

#: Hard cap on route entries, transit maps included (user-confirmed guardrail).
MAX_ROUTE_MAPS = 50

_OPPOSITE: dict[Direction, Direction] = {
    Direction.NORTH: Direction.SOUTH,
    Direction.SOUTH: Direction.NORTH,
    Direction.EAST: Direction.WEST,
    Direction.WEST: Direction.EAST,
}

#: Coordinate deltas → movement direction (farm_example.json: y+1 = south, x+1 = east).
_DELTAS: tuple[tuple[int, int, Direction], ...] = (
    (0, -1, Direction.NORTH),
    (0, 1, Direction.SOUTH),
    (-1, 0, Direction.WEST),
    (1, 0, Direction.EAST),
)

#: map_scroll_action columns → movement direction (right=east, bottom=south, …).
_SCROLL_FLAGS: tuple[tuple[str, str, Direction], ...] = (
    ("right_exists", "right_map_id", Direction.EAST),
    ("bottom_exists", "bottom_map_id", Direction.SOUTH),
    ("left_exists", "left_map_id", Direction.WEST),
    ("top_exists", "top_map_id", Direction.NORTH),
)


def generate_route(
    store: StudioStore, maps: DofusMaps, world: int, item_ids: list[int]
) -> dict[str, Any]:
    """The ordered harvest route for one world + resource selection.

    Raises:
        NoHarvestPositions: no selected resource has a harvest position in the world.
        RouteTooLong: covering the selection needs more than ``MAX_ROUTE_MAPS`` maps.
        UnreachableMaps: the target maps are disconnected in the world's graph.
    """
    selected = set(item_ids)
    # 1. Resolve harvest positions to maps: lowest map id at duplicate coordinates.
    world_maps = store.world_maps(world)
    lowest: dict[tuple[int, int], int] = {}
    for m in sorted(world_maps, key=lambda m: int(m["map_id"])):
        lowest.setdefault((int(m["pos_x"]), int(m["pos_y"])), int(m["map_id"]))
    items_on: dict[int, set[int]] = {}
    for p in maps.harvest(world):
        if int(p["itemId"]) not in selected:
            continue
        map_id = lowest.get((int(p["x"]), int(p["y"])))
        if map_id is None:
            continue  # position resolves to no map in this world — skipped
        items_on.setdefault(map_id, set()).add(int(p["itemId"]))
    if not items_on:
        raise NoHarvestPositions(
            f"none of the selected resources has a harvest position in world {world}"
        )

    # 2. Hard lower bound: every distinct target map needs at least one entry.
    targets = sorted(items_on)
    if len(targets) > MAX_ROUTE_MAPS:
        raise RouteTooLong(
            f"covering the selection needs {len(targets)} maps, "
            f"max {MAX_ROUTE_MAPS} — narrow your resources or zone"
        )

    # 3. One BFS per target: distances + parent trees for the walk. Connectivity
    #    is checked first so a disconnected selection fails before the full sweep.
    coords, adj = _build_graph(world_maps, store.scroll_actions())
    distances: dict[int, dict[int, int]] = {}
    parents: dict[int, dict[int, int]] = {}
    first = targets[0]
    distances[first], parents[first] = _bfs(adj, first)
    if any(t not in distances[first] for t in targets):
        raise UnreachableMaps(
            f"some target maps are unreachable from each other in world {world}"
        )
    for t in targets[1:]:
        distances[t], parents[t] = _bfs(adj, t)

    # 4. Deterministic heuristic: graph-median start, nearest-neighbour order,
    #    2-opt improvement, then the walk itself (revisits allowed — inherent
    #    to hop-minimizing walks; an optimal walk always starts at a target).
    start = min(targets, key=lambda t: (sum(distances[t][u] for u in targets), t))
    order = [start]
    remaining = set(targets) - {start}
    while remaining:
        current = order[-1]
        nxt = min(remaining, key=lambda u: (distances[current][u], u))
        order.append(nxt)
        remaining.remove(nxt)
    order = _two_opt(order, distances)

    route = [order[0]]
    for a, b in pairwise(order):
        path = [b]
        node = b
        while node != a:
            node = parents[a][node]
            path.append(node)
        path.reverse()
        route.extend(path[1:])
    if len(route) > MAX_ROUTE_MAPS:
        raise RouteTooLong(
            f"covering the selection needs {len(route)} maps, "
            f"max {MAX_ROUTE_MAPS} — narrow your resources or zone"
        )

    maps_out = [
        {
            "map_id": map_id,
            "world_map": world,
            "pos_x": coords[map_id][0],
            "pos_y": coords[map_id][1],
            "item_ids": sorted(items_on.get(map_id, set())),
            "direction": adj[route[i]][route[i + 1]] if i + 1 < len(route) else None,
        }
        for i, map_id in enumerate(route)
    ]
    return {"maps": maps_out, "map_count": len(maps_out)}


def _build_graph(
    world_maps: list[dict[str, Any]], scroll_actions: list[dict[str, Any]]
) -> tuple[dict[int, tuple[int, int]], dict[int, dict[int, Direction]]]:
    """(coords, adjacency) of one world, built deterministically.

    Coordinate adjacency (±1 on exactly one axis) is the backbone — it covers
    every map. Same-world scroll_action edges add transitions the grid cannot
    express (diagonal/corner junctions); when a pair exists in both sources the
    coordinate delta wins the direction: it is the geometric truth a cardinal
    hotkey follows (scroll flags agree with coordinates on ~97% of shared pairs
    in the real DB). Cross-world and self-target scroll rows are not in-world
    adjacency and are dropped.

    shortcut: diagonal (scroll-only) edges replay as a single cardinal hotkey —
    feature 016 replays the carried direction blind (one hotkey + delay, no
    map-arrival detection); still unverified against the live client.
    """
    coords = {int(m["map_id"]): (int(m["pos_x"]), int(m["pos_y"])) for m in world_maps}
    by_coord: dict[tuple[int, int], list[int]] = {}
    for map_id in sorted(coords):
        by_coord.setdefault(coords[map_id], []).append(map_id)
    adj: dict[int, dict[int, Direction]] = {map_id: {} for map_id in coords}
    for map_id in sorted(coords):
        x, y = coords[map_id]
        for dx, dy, direction in _DELTAS:
            for neighbour in by_coord.get((x + dx, y + dy), []):
                adj[map_id][neighbour] = direction
                adj[neighbour][map_id] = _OPPOSITE[direction]
    world_ids = set(coords)
    for row in sorted(scroll_actions, key=lambda r: int(r["id"])):
        source = int(row["id"])
        if source not in world_ids:
            continue
        for flag, target_column, direction in _SCROLL_FLAGS:
            if not row[flag]:
                continue
            target = int(row[target_column] or 0)
            if target not in world_ids or target == source:
                continue
            if target in adj[source]:
                continue  # a coordinate edge already carries this pair's direction
            adj[source][target] = direction
            adj[target][source] = _OPPOSITE[direction]
    return coords, adj


def _bfs(
    adj: dict[int, dict[int, Direction]], start: int
) -> tuple[dict[int, int], dict[int, int]]:
    """Deterministic BFS (id-ordered neighbours): (distances, parent pointers).

    ``start``'s parent is ``start`` itself, so path walks terminate without
    optionals.
    """
    distances: dict[int, int] = {start: 0}
    parents: dict[int, int] = {start: start}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbour in sorted(adj.get(node, {})):
            if neighbour not in distances:
                distances[neighbour] = distances[node] + 1
                parents[neighbour] = node
                queue.append(neighbour)
    return distances, parents


def _two_opt(order: list[int], distances: dict[int, dict[int, int]]) -> list[int]:
    """Reverse segments of the target order while the hop total drops.

    Distances are symmetric, so reversed inner edges keep their cost and only
    the two boundary edges change; first-improvement with a strictly decreasing
    integer cost terminates deterministically.
    """
    order = list(order)
    n = len(order)
    if n < 3:
        return order
    improved = True
    while improved:
        improved = False
        for i in range(n - 1):
            for j in range(i + 1, n):
                before = distances[order[i - 1]][order[i]] if i > 0 else 0
                before += distances[order[j]][order[j + 1]] if j < n - 1 else 0
                after = distances[order[i - 1]][order[j]] if i > 0 else 0
                after += distances[order[i]][order[j + 1]] if j < n - 1 else 0
                if after < before:
                    order[i : j + 1] = list(reversed(order[i : j + 1]))
                    improved = True
    return order
