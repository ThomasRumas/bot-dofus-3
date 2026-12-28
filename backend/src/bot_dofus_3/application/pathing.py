"""Path generation: one zone + selected resources → an ordered ≤30-step route.

Pure computation — no client, no game I/O. A STEP is a map where a selected
resource can be harvested (a waypoint); the route walks between them and
transit maps are not capped. Route entries carry ``is_waypoint`` — planned
stops vs walk pass-throughs (a dropped selected map crossed en route keeps
its ``item_ids`` as bonus harvest, unflagged). A selection fitting
``MAX_ROUTE_STEPS`` inside one connected component is covered in full; a
larger or disconnected selection keeps the ≤``MAX_ROUTE_STEPS`` maps of the
best component — most harvest nodes (Σ dofus-maps ``count`` of the selected
rows), then the shortest walk, then the lowest map ids. Everything is
deterministic (lowest-map-id tie-breaking, id-ordered scans) so responses —
and the tests pinning them — are stable.
"""

from __future__ import annotations

from collections import deque
from itertools import pairwise
from typing import Any

from bot_dofus_3.application.ports import DofusMaps, StudioStore
from bot_dofus_3.domain.errors import NoHarvestPositions
from bot_dofus_3.domain.movement import Direction

__all__ = ["MAX_ROUTE_STEPS", "generate_route"]

#: Hard cap on harvest steps (maps holding a selected resource); transit maps
#: are not capped (user-confirmed guardrail, not user-adjustable).
MAX_ROUTE_STEPS = 30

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

    Always answers while the zone holds a selected resource with a harvest
    position: a selection of ≤``MAX_ROUTE_STEPS`` maps inside one connected
    component is covered in full; a larger or disconnected selection keeps the
    best component's ≤``MAX_ROUTE_STEPS`` highest-value maps (most harvest
    nodes, then the shortest walk, then the lowest map ids).

    Raises:
        NoHarvestPositions: no selected resource has a harvest position in the world.
    """
    selected = set(item_ids)
    # 1. Resolve harvest positions to maps: lowest map id at duplicate
    #    coordinates; node_value[m] sums the counts of the selected rows on m.
    world_maps = store.world_maps(world)
    lowest: dict[tuple[int, int], int] = {}
    for m in sorted(world_maps, key=lambda m: int(m["map_id"])):
        lowest.setdefault((int(m["pos_x"]), int(m["pos_y"])), int(m["map_id"]))
    items_on: dict[int, set[int]] = {}
    node_value: dict[int, int] = {}
    for p in maps.harvest(world):
        item = int(p["itemId"])
        if item not in selected:
            continue
        map_id = lowest.get((int(p["x"]), int(p["y"])))
        if map_id is None:
            continue  # position resolves to no map in this world — skipped
        items_on.setdefault(map_id, set()).add(item)
        node_value[map_id] = node_value.get(map_id, 0) + int(p["count"])
    if not items_on:
        raise NoHarvestPositions(
            f"none of the selected resources has a harvest position in world {world}"
        )

    # 2. The world graph; targets grouped by connected component (deterministic:
    #    one BFS per unvisited target, a component keyed by its lowest target id).
    coords, adj = _build_graph(world_maps, store.scroll_actions())
    targets = sorted(items_on)
    comp_of: dict[int, int] = {}
    for t in targets:
        if t in comp_of:
            continue
        reached, _ = _bfs(adj, t)
        for node in reached:
            comp_of[node] = t
    comps: dict[int, list[int]] = {}
    for t in targets:
        comps.setdefault(comp_of[t], []).append(t)

    # 3. Choose the harvest steps: a selection fitting one component is never
    #    pruned; a larger or disconnected one keeps the best component's subset.
    if len(comps) == 1 and len(targets) <= MAX_ROUTE_STEPS:
        chosen = targets
    else:
        chosen = _best_component(comps, node_value, adj)

    # 4. Deterministic heuristic: graph-median start, nearest-neighbour order,
    #    2-opt improvement, then the walk itself (revisits allowed — inherent
    #    to hop-minimizing walks; an optimal walk always starts at a target).
    distances: dict[int, dict[int, int]] = {}
    parents: dict[int, dict[int, int]] = {}
    for t in chosen:
        distances[t], parents[t] = _bfs(adj, t)
    order = _order(chosen, distances)

    route = [order[0]]
    for a, b in pairwise(order):
        path = [b]
        node = b
        while node != a:
            node = parents[a][node]
            path.append(node)
        path.reverse()
        route.extend(path[1:])

    chosen_set = set(chosen)
    maps_out = [
        {
            "map_id": map_id,
            "world_map": world,
            "pos_x": coords[map_id][0],
            "pos_y": coords[map_id][1],
            "item_ids": sorted(items_on.get(map_id, set())),
            "is_waypoint": map_id in chosen_set,
            "direction": adj[route[i]][route[i + 1]] if i + 1 < len(route) else None,
        }
        for i, map_id in enumerate(route)
    ]
    # The counts and the waypoint flag are PLAN-scoped: the chosen waypoints
    # and their harvest nodes. A walk pass-through of a dropped selected map
    # stays visible in `maps` with its item_ids (bonus harvest) but
    # is_waypoint=False, so it never inflates the ≤MAX_ROUTE_STEPS cap, the
    # run boundary's waypoint count, or the optimizer's achieved value; a
    # revisit of a chosen map keeps the flag (same waypoint, more entries).
    return {
        "maps": maps_out,
        "step_count": len(chosen),
        "map_count": len(maps_out),
        "resource_count": sum(node_value[m] for m in chosen),
    }


def _order(targets: list[int], distances: dict[int, dict[int, int]]) -> list[int]:
    """Graph-median start, nearest-neighbour order, 2-opt improvement.

    Deterministic: median and nearest-neighbour ties break on the lowest map
    id; 2-opt is first-improvement on a strictly decreasing integer cost.
    """
    start = min(targets, key=lambda t: (sum(distances[t][u] for u in targets), t))
    order = [start]
    remaining = set(targets) - {start}
    while remaining:
        current = order[-1]
        nxt = min(remaining, key=lambda u: (distances[current][u], u))
        order.append(nxt)
        remaining.remove(nxt)
    return _two_opt(order, distances)


def _hop_total(targets: list[int], distances: dict[int, dict[int, int]]) -> int:
    """The heuristic walk's hop total over targets; route entries = 1 + this."""
    return sum(distances[a][b] for a, b in pairwise(_order(targets, distances)))


def _best_component(
    comps: dict[int, list[int]],
    node_value: dict[int, int],
    adj: dict[int, dict[int, Direction]],
) -> list[int]:
    """The harvest steps of the component maximizing harvest nodes.

    Per component the subset is the top targets by (-node value, map id),
    boundary ties refined to shorten the walk (:func:`_top_subset`). The
    component wins on (-value, walk entries, lowest map id); components are
    scanned lowest-id-first and replace the best only on a strict improvement,
    so ties keep the lowest ids.
    """
    best: list[int] = []
    best_key: tuple[int, int, int] | None = None
    for comp_id in sorted(comps):
        cand = comps[comp_id]
        dists = {t: _bfs(adj, t)[0] for t in cand}
        subset = _top_subset(cand, node_value, dists)
        value = sum(node_value[m] for m in subset)
        entries = 1 + _hop_total(subset, dists)
        key = (-value, entries, min(subset))
        if best_key is None or key < best_key:
            best_key, best = key, subset
    return best


def _top_subset(
    cand: list[int], node_value: dict[int, int], dists: dict[int, dict[int, int]]
) -> list[int]:
    """Up to ``MAX_ROUTE_STEPS`` candidates: top node value, ties refined by walk.

    Equal-value maps straddling the cut are swapped while a swap strictly
    shortens the walk (first improvement in id order, restart after each swap);
    the integer cost strictly decreases, so the loop terminates deterministically.
    """
    ranked = sorted(cand, key=lambda m: (-node_value[m], m))
    subset = ranked[:MAX_ROUTE_STEPS]
    if len(cand) <= MAX_ROUTE_STEPS:
        return subset
    boundary = node_value[subset[-1]]
    dropped = [m for m in ranked[MAX_ROUTE_STEPS:] if node_value[m] == boundary]
    chosen = [m for m in subset if node_value[m] == boundary]
    cost = _hop_total(subset, dists)
    improved = True
    while improved:
        improved = False
        for drop in dropped:
            if drop in subset or improved:
                continue
            for swap in chosen:
                if swap not in subset:
                    continue
                trial = [drop if m == swap else m for m in subset]
                trial_cost = _hop_total(trial, dists)
                if trial_cost < cost:
                    subset, cost, improved = trial, trial_cost, True
                    break
    return subset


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
